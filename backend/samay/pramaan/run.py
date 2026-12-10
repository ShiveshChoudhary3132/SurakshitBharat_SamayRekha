"""Pipeline step: run Pramaan-Check on every JPEG and PDF exhibit of the case.

One finding per exhibit, carrying the verdict (Consistent / Anomalous / Inconclusive) and
the full table of checks in basis_json. Cites the flagged byte ranges of the file, plus any
events that came from it or refer to it (e.g. the WhatsApp line that delivered it).
"""
from __future__ import annotations

import json
from pathlib import Path

from samay.db import store
from samay.model import Finding, SourceRef
from samay.pramaan import jpeg, pdf

MODULE = "pramaan"
VERSION = "0.1.0"
ANALYSERS = {"image/jpeg": jpeg.assess, "application/pdf": pdf.assess}


def _names(prof: dict) -> set[str]:
    return {r.replace("\\", "/").rsplit("/", 1)[-1]
            for r in [prof.get("relative_path", "")] + prof.get("aliases", []) if r}


def run(conn, case_id: str) -> dict:
    with conn:
        old = [r[0] for r in conn.execute("SELECT id FROM findings WHERE case_id=? AND module=?",
                                          (case_id, MODULE))]
        for fid in old:
            conn.execute("DELETE FROM finding_events WHERE finding_id=?", (fid,))
            conn.execute("DELETE FROM finding_refs WHERE finding_id=?", (fid,))
            conn.execute("DELETE FROM findings WHERE id=?", (fid,))
        conn.execute("DELETE FROM source_refs WHERE extractor='pramaan' AND id NOT IN"
                     " (SELECT source_ref_id FROM finding_refs)")

    report = {"step": "pramaan", "exhibits": {}}
    for s in conn.execute("SELECT * FROM sources ORDER BY id").fetchall():
        prof = json.loads(s["tech_profile_json"] or "{}")
        analyse = ANALYSERS.get(prof.get("mime_sniffed") or s["mime"])
        if not analyse or prof.get("case_id") != case_id:
            continue
        path = Path(prof["path"])
        try:
            a = analyse(path)
        except Exception as e:  # noqa: BLE001 (an unreadable file is itself a result)
            a = jpeg.Assessment("Inconclusive", "PRM-ERR-001", "INSUFFICIENT_DATA",
                                "File could not be parsed", f"{type(e).__name__}: {e}", [], [])

        names = _names(prof)
        ev_ids = [r[0] for r in conn.execute(
            "SELECT e.id FROM events e JOIN source_refs r ON r.id=e.source_ref_id"
            " WHERE e.case_id=? AND r.source_id=?", (case_id, s["id"]))]
        delivered = []
        for r in conn.execute("SELECT id, actor, payload_json FROM events WHERE case_id=? AND kind='MESSAGE'",
                              (case_id,)):
            att = json.loads(r["payload_json"]).get("attachment")
            if att and att in names:
                # same name; only cite if this file is the one that sits under that name in WA_media
                if any(a_.replace("\\", "/").endswith(f"WA_media/{att}") for a_ in prof.get("aliases", [])) \
                        or prof.get("relative_path", "").replace("\\", "/").endswith(f"WA_media/{att}"):
                    delivered.append(r)
        detail = a.detail
        if delivered:
            d = delivered[0]
            loc = conn.execute("SELECT s.file_name, r.locator FROM events e JOIN source_refs r ON"
                               " r.id=e.source_ref_id JOIN sources s ON s.id=r.source_id WHERE e.id=?",
                               (d["id"],)).fetchone()
            detail += f" Chat context: sent by {d['actor']} ({loc['file_name']} {loc['locator']})."

        with conn:
            ref_ids = [store.insert_source_ref(conn, SourceRef(s["id"], loc, "pramaan", VERSION))
                       for loc in dict.fromkeys(a.locators)]
            if not ref_ids:
                ref_ids = [store.insert_source_ref(
                    conn, SourceRef(s["id"], f"bytes:0-{max(0, s['size_bytes'] - 1)}", "pramaan", VERSION))]
        event_ids = tuple(dict.fromkeys(ev_ids + [d["id"] for d in delivered]))
        ref_ids += [r[0] for r in conn.execute(
            f"SELECT source_ref_id FROM events WHERE id IN ({','.join('?' * len(event_ids))})",
            event_ids)] if event_ids else []
        store.store_finding(conn, Finding(
            case_id=case_id, rule_id=a.rule_id, module=MODULE, title=f"{prof.get('relative_path', s['file_name'])}: {a.title}",
            status=a.status, severity={"Anomalous": "high", "Inconclusive": "medium"}.get(a.verdict, "info"),
            detail=detail, confidence=None, source_ref_ids=tuple(dict.fromkeys(ref_ids)),
            event_ids=event_ids,
            basis={"verdict": a.verdict, "file": prof.get("relative_path"), "sha256": s["sha256"],
                   "checks": [c.__dict__ for c in a.checks], "analyser_version": VERSION,
                   "exiftool": bool(jpeg.exiftool_path())}))
        report["exhibits"][prof.get("relative_path", s["file_name"])] = a.verdict
    return report
