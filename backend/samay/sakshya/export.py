"""Sakshya-Setu export: one zip with the reviewed timeline, the Section 63 draft, the checklist,
the custody ledger and a standalone verifier.

Order matters. The documents are built first and their SHA-256 values are written into the
ledger as an EXPORT_CREATED entry; then the whole ledger (including that entry) is dumped,
and manifest.json lists the hash of every file in the bundle. So the ledger commits to the
documents, and the manifest commits to the ledger.

Export is refused while the ledger chain or any evidence file fails verification, or while a
file that changed or went missing since its first registration (CUST-002/003) has no reviewer
decision: a draft certificate must not be produced on top of a broken custody record.
"""
from __future__ import annotations

import hashlib
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from samay import custody, review
from samay.sakshya import checklist as ck
from samay.sakshya import pdf
from samay.sakshya import verify_ledger as vl

HERE = Path(__file__).resolve().parent


class ExportRefused(Exception):
    pass


README = """Samay-Rekha export bundle - case {case_id}
Generated {generated}. Synthetic data. Built offline.

{disclaimer}

Files
  timeline.pdf              the reviewed timeline: events, device clocks, findings, reviewer decisions
  section63_draft.pdf       Section 63 BSA checklist, draft Part A / Part B certificates, hash report
  section63_checklist.json  the same checklist, machine-readable
  ledger.jsonl              the hash-chained custody ledger, one entry per line
  evidence_tree.json        Merkle tree over the evidence file hashes, one inclusion proof per file
  verify_ledger.py          standalone verifier (Python 3 standard library only)
  manifest.json             SHA-256 of every file above

Verify
  python verify_ledger.py
It re-computes the ledger chain, checks every file against manifest.json, and checks that the
documents are the ones ledger entry #{entry_id} (EXPORT_CREATED) recorded. Editing any ledger line,
or any document, makes it fail and name the first problem.

A chain can still be cut short, or rebuilt from scratch, without breaking. To catch that, write
the head (entry number and hash, printed by the verifier) in the case diary or custody form, and
later run
  python verify_ledger.py --expect-head N:HASH
HASH may be the first 16 hex digits.

To show that one copy of an exhibit is among those this export certified, without handing over
the others:
  python verify_ledger.py --exhibit path/to/IMG_0401.jpg
It hashes the file and follows its audit path (a few hashes) to the root recorded in the ledger.
"""


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def evidence_tree(conn, case_id: str) -> dict:
    """Merkle tree (RFC 9162) over this case's evidence files, sorted by name then hash. The root
    goes into the EXPORT_CREATED ledger entry; each leaf carries its audit path, so one exhibit can
    be shown to be part of the certified set without disclosing the others. Files registered for
    another case are neither certified nor named here (the same set as the Section 63 checklist)."""
    srcs = sorted(({k: s[k] for k in ("file_name", "sha256", "size_bytes")} for s in ck.case_sources(conn, case_id)),
                  key=lambda r: (r["file_name"], r["sha256"]))
    leaves = [vl.leaf_hash(vl.leaf_data(r["file_name"], r["sha256"], r["size_bytes"])) for r in srcs]
    return {"tree": "RFC 9162 s.2.1 (leaf = SHA-256(0x00 || leaf_data), node = SHA-256(0x01 || left || right))",
            "leaf_data": 'compact JSON {"bytes":N,"file":NAME,"sha256":HEX} with sorted keys',
            "size": len(leaves), "root": vl.tree_root(leaves).hex(),
            "leaves": [{"index": i, "file": r["file_name"], "sha256": r["sha256"], "bytes": r["size_bytes"],
                        "proof": [h.hex() for h in vl.audit_path(i, leaves)]} for i, r in enumerate(srcs)]}


def build(conn, case_id: str, out_dir: Path, reviewer: str, now: datetime | None = None) -> dict:
    if not (reviewer or "").strip():
        raise ExportRefused("reviewer name is required")
    if not ck.case_sources(conn, case_id):  # a certificate over no exhibits would certify nothing
        raise ExportRefused(f"no evidence is registered for case {case_id}; ingest its evidence folder first")
    decided = review.states(conn)["findings"]
    held = [f["title"] for f in conn.execute(
        "SELECT id, title FROM findings WHERE case_id=? AND module='intake'", (case_id,))
        if not decided.get(review.finding_fingerprint(conn, f["id"])["fingerprint"])]
    if held:
        raise ExportRefused("evidence changed since it was first registered, and no reviewer has recorded a "
                            "decision yet: " + "; ".join(held))
    v = custody.verify(conn, rehash_files=True)
    if not v.ok:
        raise ExportRefused(f"custody check fails ({v.problem}); export refused until it verifies")

    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
    generated = now.strftime("%Y-%m-%d %H:%M:%S UTC")
    # The case id is caller-supplied: keep only filename-safe characters, so it can never name a
    # folder ('\' and '..' on Windows) and the download route's pattern always accepts it.
    safe = re.sub(r"[^A-Za-z0-9_.-]", "-", case_id).lstrip(".") or "case"  # no hidden dot-file names
    name = f"{safe}_export_{now:%Y%m%dT%H%M%SZ}.zip"
    path = out_dir / name
    if path.exists():  # checked before the ledger records an export that would overwrite another
        raise ExportRefused(f"an export named {name} already exists (one is made per second); build again")
    cl = ck.evaluate(conn, case_id)
    cl["generated"] = generated
    open_findings = sum(
        1 for f in conn.execute("SELECT id FROM findings WHERE case_id=?", (case_id,))
        if (decided.get(review.finding_fingerprint(conn, f["id"])["fingerprint"]) or {}).get("action")
        != "FINDING_DISMISS")

    docs = {
        "timeline.pdf": pdf.timeline_pdf(conn, case_id, generated),
        "section63_draft.pdf": pdf.section63_pdf(cl, case_id, generated, open_findings),
        "section63_checklist.json": json.dumps(cl, indent=1, ensure_ascii=False, sort_keys=True).encode("utf-8"),
    }
    tree = evidence_tree(conn, case_id)
    with conn:
        entry = custody.append(conn, target_type="CASE", target_id=0, reviewer=reviewer.strip(),
                               action="EXPORT_CREATED",
                               reason=json.dumps({"case_id": case_id, "generated": generated,
                                                  "files": {k: _sha(b) for k, b in docs.items()},
                                                  "evidence_root": tree["root"],
                                                  "checklist_totals": cl["totals"]}, sort_keys=True))
    ledger = "".join(json.dumps(dict(r), ensure_ascii=False, sort_keys=True) + "\n"
                     for r in conn.execute("SELECT * FROM reviews ORDER BY id")).encode("utf-8")
    files = dict(docs)
    files["ledger.jsonl"] = ledger
    files["evidence_tree.json"] = json.dumps(tree, indent=1, sort_keys=True).encode("utf-8")
    files["verify_ledger.py"] = (HERE / "verify_ledger.py").read_bytes()
    files["README.txt"] = README.format(case_id=case_id, generated=generated, disclaimer=ck.DISCLAIMER,
                                        entry_id=entry["id"]).encode("utf-8")
    manifest = {"case_id": case_id, "generated": generated, "export_ledger_id": entry["id"],
                "export_entry_hash": entry["entry_hash"],
                "files": {k: {"sha256": _sha(b), "bytes": len(b)} for k, b in sorted(files.items())}}
    files["manifest.json"] = json.dumps(manifest, indent=1, sort_keys=True).encode("utf-8")

    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = now.timetuple()[:6]
    with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED) as z:
        for k in sorted(files):
            info = zipfile.ZipInfo(k, date_time=stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, files[k])
    return {"name": name, "path": str(path), "bytes": path.stat().st_size, "sha256": _sha(path.read_bytes()),
            "manifest": manifest, "ledger_entry": {k: entry[k] for k in ("id", "action", "entry_hash")},
            "totals": cl["totals"]}
