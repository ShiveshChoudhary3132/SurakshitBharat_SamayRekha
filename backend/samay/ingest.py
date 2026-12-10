"""Walk an evidence folder through the intake gate, then run adapters and analysis steps.

Every file is hashed and written to the custody ledger *before* any parser touches it.
Byte-identical copies (e.g. a photo and the same photo inside WA_media/) become one source
with aliases, so the same evidence is never counted twice.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from samay import custody
from samay.adapters import REGISTRY
from samay.db import store
from samay.intake import sha256_file, tech_profile  # noqa: F401  (sha256_file re-exported)


@dataclass
class IngestReport:
    case_id: str
    files: list[dict] = field(default_factory=list)
    events: int = 0
    steps: list[dict] = field(default_factory=list)
    integrity: dict = field(default_factory=dict)


def first_intake(conn, case_id: str) -> dict[str, dict]:
    """Path -> the hash this case's evidence folder had the FIRST time that path was registered,
    read back from the custody ledger (every earlier ingest of the case is in it)."""
    out: dict[str, dict] = {}
    case = None
    for r in conn.execute("SELECT id, action, reason, ts, target_id FROM reviews ORDER BY id"):
        if r["action"] == "INGEST_RUN_START":
            case = json.loads(r["reason"] or "{}").get("case_id")
        elif case == case_id and r["action"] in ("INTAKE_REGISTERED", "INTAKE_REHASH_MATCH"):
            d = json.loads(r["reason"] or "{}")
            if d.get("path") and d["path"] not in out:
                out[d["path"]] = {"sha256": d["sha256"], "ledger_id": r["id"], "ts": r["ts"],
                                  "first_source_id": r["target_id"]}
    return out


def past_changes(conn, case_id: str) -> dict[str, dict]:
    """Path -> the last INTAKE_HASH_CHANGED the ledger holds for this case. A file that was changed
    and later put back still has that change on record; it is reported, not forgotten."""
    out: dict[str, dict] = {}
    case = None
    for r in conn.execute("SELECT id, action, reason, ts, target_id FROM reviews ORDER BY id"):
        if r["action"] == "INGEST_RUN_START":
            case = json.loads(r["reason"] or "{}").get("case_id")
        elif case == case_id and r["action"] == "INTAKE_HASH_CHANGED":
            d = json.loads(r["reason"] or "{}")
            out[d["path"]] = {**d, "ledger_id_now": r["id"], "ts_now": r["ts"], "source_id": r["target_id"]}
    return out


def _store_intake_findings(conn, case_id: str, changed: list[dict], missing: list[dict],
                           restored: list[dict] = ()) -> dict:
    """CUST-002 / CUST-003: an evidence file differs from, or is gone since, its first registration."""
    from samay.model import Finding, SourceRef

    def ref(sid: int, size: int | None) -> int:
        with conn:
            return store.insert_source_ref(conn, SourceRef(sid, f"bytes:0-{max(0, (size or 1) - 1)}", "intake", "0.1.0"))

    for c in changed:
        store.store_finding(conn, Finding(
            case_id=case_id, rule_id="CUST-002", module="intake", status="CONFLICT", severity="high",
            title=f"{c['path']} has changed since it was first registered",
            detail=(f"First registered at ledger entry #{c['ledger_id']} ({c['ts']}) with SHA-256 {c['sha256']}. "
                    f"This intake (ledger entry #{c['ledger_id_now']}) found SHA-256 {c['now_sha256']}. The events "
                    "on the timeline come from the file as it is now, not as it was registered. Compare both with "
                    "the copy made at seizure before relying on any row from it. The Section 63 export is held "
                    "until a reviewer records a decision on this finding."),
            confidence=None, source_ref_ids=(ref(c["source_id"], c["size_bytes"]),), event_ids=(),
            basis={"path": c["path"], "first_sha256": c["sha256"], "now_sha256": c["now_sha256"],
                   "first_ledger_id": c["ledger_id"], "ledger_id_now": c["ledger_id_now"]}))
    for r in restored:
        size = conn.execute("SELECT size_bytes FROM sources WHERE id=?", (r["source_id"],)).fetchone()
        store.store_finding(conn, Finding(
            case_id=case_id, rule_id="CUST-002", module="intake", status="CONFLICT", severity="high",
            title=f"{r['path']} was changed after it was first registered, and now matches it again",
            detail=(f"First registered at ledger entry #{r['first_ledger_id']} with SHA-256 {r['first_sha256']}. "
                    f"Ledger entry #{r['ledger_id_now']} ({r['ts_now']}) recorded different contents, SHA-256 "
                    f"{r['sha256']}. The file in the folder now matches the first registration again. Record "
                    "who changed it and why before relying on it. The Section 63 export is held until a "
                    "reviewer records a decision on this finding."),
            confidence=None, source_ref_ids=(ref(r["source_id"], size[0] if size else None),), event_ids=(),
            basis={"path": r["path"], "first_sha256": r["first_sha256"], "now_sha256": r["sha256"],
                   "first_ledger_id": r["first_ledger_id"], "ledger_id_now": r["ledger_id_now"],
                   "restored": True}))
    for m in missing:
        size = conn.execute("SELECT size_bytes FROM sources WHERE id=?", (m["first_source_id"],)).fetchone()
        store.store_finding(conn, Finding(
            case_id=case_id, rule_id="CUST-003", module="intake", status="CONFLICT", severity="high",
            title=f"{m['path']} was registered before and is missing now",
            detail=(f"Registered at ledger entry #{m['ledger_id']} ({m['ts']}) with SHA-256 {m['sha256']}, but "
                    "not present in the evidence folder at this intake. Find out where it went before relying "
                    "on this analysis. The Section 63 export is held until a reviewer records a decision."),
            confidence=None, source_ref_ids=(ref(m["first_source_id"], size[0] if size else None),), event_ids=(),
            basis={"path": m["path"], "first_sha256": m["sha256"], "first_ledger_id": m["ledger_id"]}))
    return {"changed": [c["path"] for c in changed], "missing": [m["path"] for m in missing],
            "restored": [r["path"] for r in restored]}


def ingest_folder(conn, folder: Path, *, case_id: str, registered_by: str = "IO-demo",
                  run_pipeline: bool = True) -> IngestReport:
    folder = Path(folder).resolve()
    if not folder.is_dir():
        raise FileNotFoundError(folder)
    store.clear_case(conn, case_id)
    first = first_intake(conn, case_id)
    prior_changes = past_changes(conn, case_id)
    changed: list[dict] = []
    report = IngestReport(case_id)
    with conn:
        custody.append(conn, target_type="CASE", target_id=0, reviewer=registered_by,
                       action="INGEST_RUN_START",
                       reason=json.dumps({"case_id": case_id, "folder": str(folder),
                                          "adapters": {a.name: a.version for a in REGISTRY}}))

    seen: dict[str, int] = {}
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        digest = sha256_file(path)
        prof = {**tech_profile(path, folder), "case_id": case_id}
        rel = prof["relative_path"]
        if digest in seen:
            sid = seen[digest]
            row = conn.execute("SELECT tech_profile_json FROM sources WHERE id=?", (sid,)).fetchone()
            tp = json.loads(row["tech_profile_json"])
            if rel not in tp.setdefault("aliases", []):
                tp["aliases"].append(rel)
            with conn:
                conn.execute("UPDATE sources SET tech_profile_json=? WHERE id=?",
                             (json.dumps(tp, sort_keys=True), sid))
                custody.append(conn, target_type="SOURCE", target_id=sid, reviewer=registered_by,
                               action="INTAKE_DUPLICATE_COPY",
                               reason=json.dumps({"path": rel, "sha256": digest}))
            report.files.append({"file_name": path.name, "relative_path": rel, "sha256": digest,
                                 "duplicate_of_source": sid, "adapters": [], "events": 0})
            continue

        existed = conn.execute("SELECT id, tech_profile_json FROM sources WHERE sha256=?", (digest,)).fetchone()
        # The same file may be evidence in several cases: keep every case it was registered for,
        # so ingesting it for one case does not take it out of another's checklist and export.
        earlier = json.loads(existed["tech_profile_json"] or "{}") if existed else {}
        prof["case_ids"] = sorted(set(earlier.get("case_ids", [earlier["case_id"]] if "case_id" in earlier else []))
                                  | {case_id})
        with conn:
            sid = store.insert_source(conn, sha256=digest, file_name=path.name,
                                      mime=prof["mime_sniffed"], size_bytes=prof["size_bytes"],
                                      registered_by=registered_by, tech_profile=prof)
            if existed:  # refresh path (working copy may have moved) and aliases
                conn.execute("UPDATE sources SET tech_profile_json=? WHERE id=?",
                             (json.dumps(prof, sort_keys=True), sid))
            custody.append(conn, target_type="SOURCE", target_id=sid, reviewer=registered_by,
                           action="INTAKE_REHASH_MATCH" if existed else "INTAKE_REGISTERED",
                           reason=json.dumps({"path": rel, "sha256": digest,
                                              "size_bytes": prof["size_bytes"],
                                              "mime": prof["mime_sniffed"]}))
        seen[digest] = sid
        was = first.get(rel)
        if was and was["sha256"] != digest:
            with conn:
                e = custody.append(conn, target_type="SOURCE", target_id=sid, reviewer=registered_by,
                                   action="INTAKE_HASH_CHANGED",
                                   reason=json.dumps({"path": rel, "sha256": digest, "first_sha256": was["sha256"],
                                                      "first_ledger_id": was["ledger_id"]}))
            changed.append({**was, "path": rel, "now_sha256": digest, "source_id": sid,
                            "size_bytes": prof["size_bytes"], "ledger_id_now": e["id"]})

        head = path.read_bytes()[:4096].decode("utf-8", errors="replace")
        claimed_by, n, errors = [], 0, []
        for adapter in REGISTRY:
            if not adapter.sniff(path, head):
                continue
            claimed_by.append(adapter.name)
            got = 0
            try:
                with conn:  # all or nothing per file: a reader that fails part-way adds no events
                    for ev in adapter.parse(path, source_id=sid, case_id=case_id):
                        store.insert_event(conn, ev)
                        got += 1
            except Exception as e:  # noqa: BLE001 - one unreadable file must not stop the case
                msg = f"{type(e).__name__}: {e}"
                errors.append({"adapter": adapter.name, "error": msg})
                with conn:
                    custody.append(conn, target_type="SOURCE", target_id=sid, reviewer=registered_by,
                                   action="PARSE_FAILED",
                                   reason=json.dumps({"path": rel, "sha256": digest, "adapter": adapter.name,
                                                      "error": msg}))
                continue
            n += got
        report.files.append({"file_name": path.name, "relative_path": rel, "sha256": digest,
                             "source_id": sid, "adapters": claimed_by, "events": n,
                             **({"errors": errors} if errors else {})})
        report.events += n

    if run_pipeline:
        from samay.pipeline import run as run_pipeline_steps
        report.steps = run_pipeline_steps(conn, case_id)

    here = {f["relative_path"] for f in report.files}
    missing = [{**w, "path": rel} for rel, w in first.items() if rel not in here]
    now_changed = {c["path"] for c in changed} | {m["path"] for m in missing}
    restored = [e for rel, e in prior_changes.items() if rel not in now_changed and rel in here]
    report.integrity = _store_intake_findings(conn, case_id, changed, missing, restored)

    with conn:
        custody.append(conn, target_type="CASE", target_id=0, reviewer=registered_by,
                       action="INGEST_RUN_COMPLETE",
                       reason=json.dumps({"case_id": case_id, "events": report.events,
                                          "files": len(report.files)}))
    return report
