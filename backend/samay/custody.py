"""Hash-chained custody ledger (stored in the `reviews` table).

    entry_hash = SHA-256( prev_hash || canonical_json(row) )

`row` includes the entry's own id, so deleting, reordering or editing any entry breaks the
chain from that point on. The first entry chains from GENESIS (64 zeros). The ledger is
append-only: nothing in the codebase updates or deletes a reviews row (except the explicit
demo-tamper switch in the API, which exists only to show verification failing).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from samay.db.store import utcnow_iso

GENESIS = "0" * 64
FIELDS = ("id", "target_type", "target_id", "reviewer", "action", "reason", "ts")


def _canonical(row: dict) -> str:
    return json.dumps({k: row[k] for k in FIELDS}, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"))


def entry_hash(prev_hash: str, row: dict) -> str:
    return hashlib.sha256((prev_hash + _canonical(row)).encode("utf-8")).hexdigest()


def append(conn, *, target_type: str, target_id: int, reviewer: str, action: str,
           reason: str | None = None) -> dict:
    """Append one entry. Caller may already be inside a transaction."""
    last = conn.execute("SELECT id, entry_hash FROM reviews ORDER BY id DESC LIMIT 1").fetchone()
    prev = last["entry_hash"] if last else GENESIS
    row = {"id": (last["id"] + 1) if last else 1, "target_type": target_type,
           "target_id": int(target_id), "reviewer": reviewer, "action": action,
           "reason": reason, "ts": utcnow_iso()}
    h = entry_hash(prev, row)
    conn.execute(
        "INSERT INTO reviews(id, target_type, target_id, reviewer, action, reason, ts,"
        " prev_hash, entry_hash) VALUES (?,?,?,?,?,?,?,?,?)",
        (row["id"], target_type, row["target_id"], reviewer, action, reason, row["ts"], prev, h))
    return {**row, "prev_hash": prev, "entry_hash": h}


@dataclass
class VerifyResult:
    ok: bool
    entries: int
    first_bad_id: int | None
    problem: str | None
    files: list[dict]
    head_id: int | None = None
    head_hash: str | None = None
    checkpoint: str | None = None  # result of comparing with a recorded checkpoint, if one was given

    def as_dict(self) -> dict:
        return self.__dict__


def parse_checkpoint(text: str) -> tuple[int, str]:
    """'N:HASH' (HASH = the full entry_hash or at least its first 16 hex digits)."""
    n, _, h = text.strip().partition(":")
    h = h.strip().lower()
    if not n.strip().isdigit() or len(h) < 16 or any(c not in "0123456789abcdef" for c in h):
        raise ValueError("checkpoint must look like 123:3fa9c0d1e2b4a5f6 (entry number : its hash, >= 16 hex digits)")
    return int(n), h


def check_checkpoint(rows: list[dict], cp: tuple[int, str]) -> str | None:
    """None if entry N exists with that hash; else what is wrong. Catches a ledger that was cut
    short or rebuilt from scratch, which the chain alone cannot show (Schneier & Kelsey 1999)."""
    n, h = cp
    r = next((x for x in rows if x["id"] == n), None)
    if r is None:
        return f"checkpoint entry #{n} is not in the ledger (it has {len(rows)} entries): truncated or replaced"
    if not r["entry_hash"].startswith(h):
        return f"entry #{n} has hash {r['entry_hash'][:16]}…, not the recorded {h[:16]}…: ledger rewritten"
    return None


def superseded(conn) -> dict[str, str]:
    """Registered hashes whose later change (CUST-002) or disappearance (CUST-003) a reviewer has
    decided on, with who decided and where in the ledger. Only those stop failing verification."""
    from samay import review  # local import: review imports custody

    decided = review.states(conn)["findings"]
    out = {}
    for f in conn.execute("SELECT id, basis_json FROM findings WHERE module='intake'"):
        d = decided.get(review.finding_fingerprint(conn, f["id"])["fingerprint"])
        if d:
            verb = "dismissed" if d["action"] == "FINDING_DISMISS" else "accepted"
            b = json.loads(f["basis_json"])
            # both the first registration and the changed copy: either can stop matching the file
            # on disk (the file may later be restored to its original bytes)
            for h in (b.get("first_sha256"), b.get("now_sha256")):
                if h:
                    out[h] = f"change {verb} by {d['reviewer']} (ledger #{d['ledger_id']})"
    return out


def verify(conn, *, rehash_files: bool = True, checkpoint: str | None = None) -> VerifyResult:
    from samay.ingest import sha256_file  # local import keeps custody free of ingest at load

    rows = [dict(r) for r in conn.execute("SELECT * FROM reviews ORDER BY id")]
    prev, expected_id = GENESIS, 1
    bad_id, problem = None, None
    for r in rows:
        if r["id"] != expected_id:
            bad_id, problem = r["id"], f"entry id {expected_id} missing (sequence gap)"
            break
        if r["prev_hash"] != prev:
            bad_id, problem = r["id"], "prev_hash does not match the previous entry"
            break
        if entry_hash(prev, r) != r["entry_hash"]:
            bad_id, problem = r["id"], "entry contents changed after it was written"
            break
        prev, expected_id = r["entry_hash"], expected_id + 1

    files = []
    if rehash_files:
        settled = superseded(conn)
        for s in conn.execute("SELECT id, file_name, sha256, tech_profile_json FROM sources"):
            path = Path(json.loads(s["tech_profile_json"] or "{}").get("path", ""))
            now = sha256_file(path) if path.is_file() else None
            if now == s["sha256"]:
                files.append({"source_id": s["id"], "file_name": s["file_name"], "ok": True, "problem": None})
                continue
            why = "file missing" if now is None else f"hash now {now[:16]}…"
            if s["sha256"] in settled:  # a reviewer recorded a decision on this change: reported, not failing
                files.append({"source_id": s["id"], "file_name": s["file_name"], "ok": True, "problem": None,
                              "superseded": f"{why}; {settled[s['sha256']]}"})
                continue
            files.append({"source_id": s["id"], "file_name": s["file_name"], "ok": False, "problem": why})
    ok = bad_id is None and all(f["ok"] for f in files)
    if bad_id is None and not ok:
        problem = "an evidence file no longer matches its registered SHA-256"
    cp_msg = None
    if checkpoint:
        cp_problem = check_checkpoint(rows, parse_checkpoint(checkpoint))
        cp_msg = cp_problem or f"matches recorded checkpoint {checkpoint.strip()}"
        if cp_problem:
            ok, problem = False, problem or cp_problem
    head = rows[-1] if rows else None
    return VerifyResult(ok, len(rows), bad_id, problem, files, head["id"] if head else None,
                        head["entry_hash"] if head else None, cp_msg)


def record_seizure(conn, *, case_id: str, device: str, seized_at: str, reviewer: str, basis: str) -> dict:
    """Record when a device was seized (from the seizure memo / panchnama) as a ledger entry.

    seized_at must carry an explicit offset, e.g. '2026-11-08T11:30:00+05:30': custody times
    are never accepted naive.
    """
    from datetime import datetime

    # A custody entry names who made it and a device the case knows: an unattributed entry, or a
    # seizure of a misspelt device, would sit in the append-only ledger and match no events.
    if not (reviewer or "").strip():
        raise ValueError("reviewer name is required")
    if not conn.execute("SELECT 1 FROM devices WHERE case_id=? AND label=?", (case_id, device)).fetchone():
        known = ", ".join(r[0] for r in conn.execute(
            "SELECT label FROM devices WHERE case_id=? ORDER BY label", (case_id,))) or "none yet"
        raise ValueError(f"no device {device!r} in case {case_id} (known: {known})")
    from samay.adapters import trusted_device_labels
    if device in trusted_device_labels(conn, case_id):  # the form offers only seizable devices, too
        raise ValueError(f"{device} is a server clock (telco or bank records), not a device that was seized")
    dt = datetime.fromisoformat(seized_at)
    if dt.tzinfo is None:
        raise ValueError("seized_at must include a UTC offset, e.g. +05:30")
    with conn:
        return append(conn, target_type="DEVICE", target_id=0, reviewer=reviewer.strip(),
                      action="DEVICE_SEIZED",
                      reason=json.dumps({"case_id": case_id, "device": device, "seized_at": dt.isoformat(),
                                         "seized_at_ms": int(dt.timestamp() * 1000),
                                         "basis": basis}, sort_keys=True))
