"""Section 63 BSA admissibility checklist: PASS / FAIL / CANNOT-DETERMINE per exhibit and item.

The tool only states what it can show from the evidence folder and the custody ledger. Anything
that is a fact about the device or its use (who controlled it, was it working, how the file
was extracted) is CANNOT-DETERMINE and is left for the signatory. A reviewer's dismissal of a
flag explains the flag; it never turns an item into PASS.
"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

from samay import custody, review

HERE = Path(__file__).resolve().parent
PASS, FAIL, CD = "PASS", "FAIL", "CANNOT-DETERMINE"
RESULTS = (PASS, FAIL, CD)
DISCLAIMER = ("Draft for a qualified signatory. This is not a legal opinion and does not decide "
              "admissibility. Clause references are this tool's mapping; check them against the "
              "official text of the Bharatiya Sakshya Adhiniyam, 2023. A certificate must accompany the "
              "record each time it is submitted.")
EXPLICIT = {"UTC_EXPLICIT", "OFFSET_EXPLICIT"}
SCOPE_NOTE = ("Structural checks only; Pramaan-Check does not detect AI-generated or AI-manipulated media.")


def load_items() -> dict:
    return yaml.safe_load((HERE / "checklist.yaml").read_text(encoding="utf-8"))


def _fmt_offset(ms: float) -> str:
    sign = "-" if ms < 0 else "+"
    a = abs(ms) / 1000
    m, s = int(a // 60), a - int(a // 60) * 60
    return f"{sign}{m} m {s:04.1f} s" if m else f"{sign}{s:.1f} s"


class _Ctx:
    """Everything the evaluators need, read once."""

    def __init__(self, conn, case_id: str):
        self.conn, self.case_id = conn, case_id
        self.verify = custody.verify(conn, rehash_files=True)
        self.file_ok = {f["source_id"]: f for f in self.verify.files}
        self.intake = {}
        for r in conn.execute("SELECT id, reason, ts FROM reviews WHERE action='INTAKE_REGISTERED' ORDER BY id"):
            sha = json.loads(r["reason"] or "{}").get("sha256")
            self.intake.setdefault(sha, (r["id"], r["ts"]))
        self.devices = {d["id"]: dict(d) for d in conn.execute("SELECT * FROM devices")}
        self.decided = review.states(conn)["findings"]
        self.tz = review.states(conn)["tz"]

    def events(self, source_id: int) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            """SELECT e.* FROM events e JOIN source_refs r ON r.id=e.source_ref_id
               WHERE e.case_id=? AND r.source_id=? ORDER BY e.id""", (self.case_id, source_id))]

    def decision(self, finding_id: int) -> dict | None:
        return self.decided.get(review.finding_fingerprint(self.conn, finding_id)["fingerprint"])


# ------------------------------------------------------------------ evaluators
def hash_matches(ctx: _Ctx, s: dict) -> tuple[str, str]:
    f = ctx.file_ok.get(s["id"])
    if f is None or not f["ok"]:
        why = f["problem"] if f else "file not found"
        return FAIL, f"SHA-256 {s['sha256']} registered at intake; re-computed now: {why}."
    if f.get("superseded"):  # verification passes because a reviewer decided, not because it matches
        return CD, (f"SHA-256 {s['sha256']} registered at intake; the working copy no longer has this hash "
                    f"({f['superseded']}). This version cannot be re-checked; a person must establish it.")
    return PASS, (f"SHA-256 {s['sha256']} registered at intake ({s['registered_at'][:19].replace('T', ' ')} UTC) and re-computed "
                  f"now from the working copy: matches.")


def ledger_registered(ctx: _Ctx, s: dict) -> tuple[str, str]:
    v = ctx.verify
    if v.first_bad_id is not None:
        return FAIL, f"Custody ledger broken at entry #{v.first_bad_id}: {v.problem}."
    entry = ctx.intake.get(s["sha256"])
    if not entry:
        return FAIL, "No INTAKE_REGISTERED entry for this hash in the custody ledger."
    return PASS, (f"Ledger entry #{entry[0]} INTAKE_REGISTERED at {entry[1][:19].replace('T', ' ')} UTC, before any parser read "
                  f"the file; chain of {v.entries} entries verifies.")


def device_particulars(ctx: _Ctx, s: dict) -> tuple[str, str]:
    evs = ctx.events(s["id"])
    labels = sorted({ctx.devices[e["device_id"]]["label"] for e in evs if e["device_id"]})
    parts = []
    if labels:
        parts.append(f"The tool groups this file under {', '.join(repr(x) for x in labels)}; "
                     "that is a grouping label, not a device particular.")
    claims = set()
    for e in evs:
        p = json.loads(e["payload_json"] or "{}")
        if e["kind"] == "PHOTO" and (p.get("make") or p.get("model")):
            claims.add(f"{p.get('make') or '?'} {p.get('model') or '?'}".strip())
    if claims:
        parts.append(f"EXIF in the file claims camera {', '.join(sorted(claims))}: a claim in the file, not verified.")
    parts.append("Make, model, serial and IMEI must come from the seizure memo or extraction report.")
    return CD, " ".join(parts)


def manner_of_production(ctx: _Ctx, s: dict) -> tuple[str, str]:
    ex = sorted({f"{r['extractor']} v{r['extractor_version']}" for r in ctx.conn.execute(
        "SELECT DISTINCT extractor, extractor_version FROM source_refs WHERE source_id=? AND extractor!='pramaan'",
        (s["id"],))})
    read = f"Read by this tool as given ({', '.join(ex)}). " if ex else "Hashed by this tool as given; no adapter reads its contents. "
    return CD, read + ("How the file was extracted from the device (tool, operator, date) is not recorded "
                       "in the evidence folder.")


def clock_traceable(ctx: _Ctx, s: dict) -> tuple[str, str]:
    evs = [e for e in ctx.events(s["id"])]
    if not evs:
        return CD, "No timestamped events were read from this file."
    if all(json.loads(e["payload_json"] or "{}").get("parsed", {}).get("provenance_class", e["provenance_class"])
           in EXPLICIT for e in evs):
        return PASS, f"All {len(evs)} timestamps state their own UTC offset in the file."
    notes, unsolved = [], []
    for dev_id in sorted({e["device_id"] for e in evs}, key=lambda x: (x is None, x)):
        d = ctx.devices.get(dev_id)
        if d is None:
            unsolved.append("events with no device")
            continue
        manual = (d["method"] or "").startswith("MANUAL")
        if d["clock_offset_ms"] is None or (d["anchor_count"] < 2 and not manual
                                            and not (d["method"] or "").startswith("REFERENCE")):
            unsolved.append(f"{d['label']} clock not solved ({d['anchor_count']} anchors; INSUFFICIENT_DATA)")
            continue
        if (d["method"] or "").startswith("REFERENCE"):
            notes.append(f"{d['label']} is a reference clock")
        elif manual:  # a reviewer's entry, not a measurement: the draft says so
            notes.append(f"{d['label']} clock {_fmt_offset(d['clock_offset_ms'])} +/- "
                         f"{(d['clock_sigma_ms'] or 0) / 1000:.1f} s, entered by a reviewer ("
                         f"{(d['method'] or '')[len('MANUAL: '):]}), checked against {d['anchor_count']} anchors")
        else:
            notes.append(f"{d['label']} clock {_fmt_offset(d['clock_offset_ms'])} +/- "
                         f"{(d['clock_sigma_ms'] or 0) / 1000:.1f} s, measured from {d['anchor_count']} anchors "
                         "against reference clocks and corrected on the timeline")
    tz = ctx.tz.get(s["sha256"])
    if tz and tz.get("offset"):
        notes.append(f"time zone declared by reviewer {tz['reviewer']} as UTC{tz['offset']} (ledger #{tz['ledger_id']})")
    if unsolved:
        return CD, "; ".join(unsolved + notes) + "."
    return PASS, ("; ".join(notes) + ". The file states no zone; the measured offset absorbs the assumed zone.")


def integrity(ctx: _Ctx, s: dict) -> tuple[str, str]:
    rows = []
    for f in ctx.conn.execute("SELECT * FROM findings WHERE case_id=? AND module='pramaan' ORDER BY id", (ctx.case_id,)):
        if json.loads(f["basis_json"] or "{}").get("sha256") == s["sha256"]:
            rows.append(dict(f))
    for f in ctx.conn.execute(
            """SELECT DISTINCT f.* FROM findings f JOIN finding_refs fr ON fr.finding_id=f.id
               JOIN source_refs r ON r.id=fr.source_ref_id
               WHERE f.case_id=? AND f.rule_id LIKE 'DJ-REC-%' AND r.source_id=?""", (ctx.case_id, s["id"])):
        rows.append(dict(f))
    if not rows:
        return CD, "No structural integrity check exists for this file type."
    fails, dismissed, unclear, consistent = [], [], [], []
    for f in rows:
        verdict = json.loads(f["basis_json"] or "{}").get("verdict")
        dec = ctx.decision(f["id"])
        tag = f"{f['rule_id']} {f['title']}"
        if dec and dec["action"] == "FINDING_DISMISS":
            dismissed.append(f"{tag}; dismissed by {dec['reviewer']} (ledger #{dec['ledger_id']}): "
                             f"\"{dec.get('text')}\"")
        elif f["module"] == "pramaan" and (f["status"] == "CONFLICT" or verdict == "Anomalous"):
            fails.append(tag)
        elif f["module"] == "pramaan" and verdict == "Consistent":
            consistent.append(tag)
        else:
            unclear.append(tag)
    if fails:
        return FAIL, "Unresolved integrity conflict: " + "; ".join(fails) + "."
    if dismissed or unclear:
        extra = " A dismissal explains the flag; it does not prove integrity." if dismissed else ""
        return CD, "; ".join(unclear + dismissed) + "." + extra
    return PASS, "Pramaan-Check: " + "; ".join(consistent) + ". " + SCOPE_NOTE


EVALUATORS = {f.__name__: f for f in (hash_matches, ledger_registered, device_particulars,
                                       manner_of_production, clock_traceable, integrity)}


def case_sources(conn, case_id: str) -> list[dict]:
    from samay.db.store import case_sources as _case_sources

    return _case_sources(conn, case_id)


def evaluate(conn, case_id: str) -> dict:
    spec = load_items()
    ctx = _Ctx(conn, case_id)
    exhibits, totals = [], {r: 0 for r in RESULTS}
    for s in case_sources(conn, case_id):
        results = {}
        for it in spec["items"]:
            if "fixed" in it:
                res, basis = CD, it["fixed"]
            else:
                res, basis = EVALUATORS[it["check"]](ctx, s)
            assert res in RESULTS
            results[it["id"]] = {"result": res, "basis": basis}
            totals[res] += 1
        devs = sorted({ctx.devices[e["device_id"]]["label"] for e in ctx.events(s["id"]) if e["device_id"]})
        exhibits.append({"source_id": s["id"], "file": s["relative_path"], "sha256": s["sha256"],
                         "size_bytes": s["size_bytes"], "registered_at": s["registered_at"],
                         "intake_ledger_id": (ctx.intake.get(s["sha256"]) or (None,))[0],
                         "devices": devs, "results": results})
    return {"act": spec["act"], "version": spec["version"], "disclaimer": DISCLAIMER,
            "items": [{k: it[k] for k in ("id", "clause", "label")} for it in spec["items"]],
            "exhibits": exhibits, "totals": totals,
            "ledger": {"ok": ctx.verify.ok, "entries": ctx.verify.entries,
                       "first_bad_id": ctx.verify.first_bad_id, "problem": ctx.verify.problem}}
