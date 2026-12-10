"""Seizure memo (scanned PDF): OCR, the seizure time as an event, and the IMEI check.

Deterministic part (always runs when Tesseract is present):
  * the memo is recognised by its heading ("SEIZURE MEMO" or "जब्ती ज्ञापन");
  * the date and time of seizure become one SEIZURE event. The memo states no zone, so it is
    NAIVE_ASSUMED_IST (amber) like any other naive time; it belongs to no device clock;
  * every IMEI written on it is tested against its check digit. A failure is a REVIEW finding
    citing the OCR line. The memo's IMEI is never "corrected".

The seizure time is not written to the custody ledger here: recording a DEVICE_SEIZED entry
stays a person's act (Ledger tab), which this module only pre-fills.

Optional part (SR_LLM=1): descriptive fields copied by a local model and kept only if they
occur literally in the OCR text (llm.py).
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Iterator

from samay.db import store
from samay.model import Event, Finding, SourceRef
from samay.seizure import imei as imei_mod
from samay.seizure import llm, ocr
from samay.tz.resolver import resolve

NAME = "seizure_memo_ocr"
VERSION = "0.1.0"
MODULE = "seizure"
HEADINGS = ("SEIZURE MEMO", "जब्ती ज्ञापन")
WHEN = re.compile(r"(?P<d>\d{2})[-/.](?P<m>\d{2})[-/.](?P<y>\d{4})\s+(?P<H>\d{1,2})[:.](?P<M>\d{2})")
IMEI_LINE = re.compile(r"IMEI\s*(?P<n>\d)?\s*[:\-]?\s*(?P<digits>[\d०-९ ]{15,21})")
DIGIT_WL = "0123456789IME: "


def is_memo(lines: list[ocr.Line]) -> bool:
    return any(h.casefold() in x.text.casefold() for x in lines for h in HEADINGS)


def seizure_time(lines: list[ocr.Line]) -> tuple[ocr.Line, re.Match] | None:
    for x in lines:
        if "seizure" in x.text.casefold() and ("date" in x.text.casefold() or "time" in x.text.casefold()):
            m = WHEN.search(x.text)
            if m:
                return x, m
    return None


def imeis(lines: list[ocr.Line]) -> list[tuple[ocr.Line, str, str]]:
    """(line, label, 15 digits) for every IMEI written on the memo."""
    out = []
    for x in lines:
        m = IMEI_LINE.search(x.text)
        if m:
            d = imei_mod.normalise(m.group("digits").strip())
            if d:
                out.append((x, f"IMEI {m.group('n')}" if m.group("n") else "IMEI", d))
    return out


def second_reading(path: Path, x: ocr.Line, sha: str) -> str | None:
    """IMEI digits from a digits-only re-read of the line; None if Tesseract is unavailable."""
    text = ocr.reread_line(path, x, DIGIT_WL, sha)
    if text is None:
        return None
    m = IMEI_LINE.search(text)
    return imei_mod.normalise(m.group("digits").strip()) if m else ""


def loc(x: ocr.Line) -> str:
    return f"ocr:page:{x.page}/line:{x.line}"


class SeizureMemoAdapter:
    name = NAME
    version = VERSION
    device_label = None
    trusted_clock = False

    def sniff(self, path: Path, head: str) -> bool:
        return path.suffix.lower() == ".pdf" and head.startswith("%PDF") and ocr.is_scan(path)

    def parse(self, path: Path, *, source_id: int, case_id: str) -> Iterator[Event]:
        res = ocr.read(path)
        if not res["ok"] or not is_memo(res["lines"]):
            return
        st = seizure_time(res["lines"])
        if st is None:
            return
        x, m = st
        local = datetime(int(m["y"]), int(m["m"]), int(m["d"]), int(m["H"]), int(m["M"]))
        r = resolve(local, resolution_ms=60_000)
        yield Event(
            case_id=case_id, raw_timestamp=m.group(0), tz_declaration=r.tz_declaration,
            provenance_class=r.provenance_class, utc_lower=r.interval.lower, utc_upper=r.interval.upper,
            kind="SEIZURE", device_label=None, actor=None,
            payload={"text": x.text, "ocr_conf": x.conf, "bbox": list(x.bbox), "ocr_engine": res["engine"],
                     "note": "time written on the seizure memo by the seizing officer; not a device clock",
                     **r.payload()},
            source_ref=SourceRef(source_id, loc(x), NAME, VERSION))


def _memo_sources(conn, case_id: str):
    return conn.execute("""SELECT DISTINCT s.* FROM sources s JOIN source_refs r ON r.source_id = s.id
                           JOIN events e ON e.source_ref_id = r.id
                           WHERE e.case_id = ? AND r.extractor = ?""", (case_id, NAME)).fetchall()


def _scans(conn, case_id: str):
    """Image-only PDFs of this case, memo or not (to report OCR problems)."""
    out = []
    in_case = {r[0] for r in conn.execute("SELECT DISTINCT r.source_id FROM events e JOIN source_refs r"
                                          " ON r.id = e.source_ref_id WHERE e.case_id = ?", (case_id,))}
    for s in conn.execute("SELECT * FROM sources ORDER BY id").fetchall():
        prof = json.loads(s["tech_profile_json"] or "{}")
        if not (prof.get("case_id") == case_id or s["id"] in in_case)                 or not str(prof.get("path", "")).lower().endswith(".pdf"):
            continue
        p = Path(prof["path"])
        if p.is_file() and ocr.is_scan(p):
            out.append((s, p))
    return out


def run(conn, case_id: str) -> dict:
    """Pipeline step: IMEI check-digit findings for every seizure memo of the case."""
    with conn:
        for (fid,) in conn.execute("SELECT id FROM findings WHERE case_id=? AND module=?",
                                   (case_id, MODULE)).fetchall():
            conn.execute("DELETE FROM finding_events WHERE finding_id=?", (fid,))
            conn.execute("DELETE FROM finding_refs WHERE finding_id=?", (fid,))
            conn.execute("DELETE FROM findings WHERE id=?", (fid,))
        conn.execute("DELETE FROM source_refs WHERE extractor=? AND id NOT IN"
                     " (SELECT source_ref_id FROM finding_refs) AND id NOT IN"
                     " (SELECT source_ref_id FROM events)", (f"{NAME}:finding",))
    report = {"step": "seizure", "memos": {}}
    for s, path in _scans(conn, case_id):
        res = ocr.read(path, s["sha256"])
        if not res["ok"]:
            ref = store.insert_source_ref(conn, SourceRef(s["id"], f"bytes:0-{max(0, s['size_bytes'] - 1)}",
                                                          f"{NAME}:finding", VERSION))
            store.store_finding(conn, Finding(
                case_id=case_id, rule_id="SEZ-OCR", module=MODULE, status="INSUFFICIENT_DATA",
                title=f"{s['file_name']}: scanned document not read",
                detail=res["problem"], source_ref_ids=(ref,), basis={"file": s["file_name"]}))
            report["memos"][s["file_name"]] = "not read"
            continue
        if not is_memo(res["lines"]):
            continue
        ev = {r["locator"]: r["id"] for r in conn.execute(
            "SELECT e.id, r.locator FROM events e JOIN source_refs r ON r.id=e.source_ref_id"
            " WHERE e.case_id=? AND r.source_id=?", (case_id, s["id"]))}
        checks = []
        for x, label, digits in imeis(res["lines"]):
            c = imei_mod.check(digits)
            second = second_reading(path, x, s["sha256"])
            c["second_reading"] = second
            checks.append({"label": label, **c})
            if second is not None and second != digits:
                with conn:
                    ref = store.insert_source_ref(conn, SourceRef(s["id"], loc(x), f"{NAME}:finding", VERSION))
                store.store_finding(conn, Finding(
                    case_id=case_id, rule_id="SEZ-IMEI-OCR", module=MODULE, status="REVIEW", severity="medium",
                    title=f"{label}: two OCR readings of the memo disagree",
                    detail=(f"{s['file_name']} {loc(x)}: the full reading gives {digits}, a second digits-only reading "
                            f"of the same line gives {second or '(nothing)'}. Read the number off the scanned line "
                            "(shown in the source view) before relying on either; neither is chosen."),
                    source_ref_ids=(ref,), event_ids=tuple(ev.values()),
                    basis={"file": s["file_name"], "field": label, "first": digits, "second": second}))
            if c["check_digit_ok"]:
                continue
            with conn:
                ref = store.insert_source_ref(conn, SourceRef(s["id"], loc(x), f"{NAME}:finding", VERSION))
            cands = c["swap_candidates"]
            store.store_finding(conn, Finding(
                case_id=case_id, rule_id="SEZ-IMEI-001", module=MODULE, status="REVIEW", severity="medium",
                title=f"{label} on the seizure memo fails its check digit",
                detail=(f"{s['file_name']} {loc(x)} reads \"{x.text}\". {digits} is not a valid IMEI: its last digit "
                        "does not match the Luhn check over the first 14 (3GPP TS 23.003). "
                        + ("A second, digits-only reading of the line gives the same digits, so this is how the memo "
                           "is written, most likely a copying slip. " if c.get("second_reading") == digits else
                           "The usual cause is a copying slip on the memo or an OCR misread. ")
                        + (f"Swapping one adjacent pair gives a valid IMEI: {', '.join(cands)}. " if cands else "")
                        + "Compare with the handset itself (*#06#, label, extraction report) before using this "
                          "IMEI anywhere; the tool does not choose a correction."),
                source_ref_ids=(ref,), event_ids=tuple(ev.values()),
                basis={"file": s["file_name"], "field": label, "written": digits, "ocr_text": x.text,
                       "ocr_conf": x.conf, "swap_candidates": cands, "check": "Luhn (3GPP TS 23.003)"}))
        report["memos"][s["file_name"]] = checks
    return report


def summary(conn, case_id: str) -> list[dict]:
    """What the memo says, field by field, each with its OCR line. LLM fields only if SR_LLM=1."""
    out = []
    for s, path in _scans(conn, case_id):
        res = ocr.read(path, s["sha256"])
        if not res["ok"]:
            out.append({"file": s["file_name"], "sha256": s["sha256"], "ocr": res["problem"]})
            continue
        if not is_memo(res["lines"]):
            continue
        lines = res["lines"]
        st = seizure_time(lines)
        seized = None
        if st:
            x, m = st
            seized = {"raw": m.group(0), "line": x.text, "locator": loc(x), "conf": x.conf,
                      "iso_assumed_ist": f"{m['y']}-{m['m']}-{m['d']}T{int(m['H']):02d}:{m['M']}:00+05:30",
                      "note": "no zone on the memo: IST is assumed. Check before recording it in the ledger."}
        text = "\n".join(x.text for x in lines)
        out.append({
            "file": s["file_name"], "sha256": s["sha256"], "ocr": res["engine"],
            "lines": [{"locator": loc(x), "text": x.text, "conf": x.conf} for x in lines],
            "seized_at": seized,
            "imeis": [{"label": label, "locator": loc(x), "line": x.text, **imei_mod.check(d),
                       "second_reading": second_reading(path, x, s["sha256"])}
                      for x, label, d in imeis(lines)],
            "llm": _llm_cached(s["sha256"], res["engine"], text),
        })
    return out


_LLM_CACHE: dict[tuple, dict] = {}


def _llm_cached(sha: str, engine: str, text: str) -> dict:
    key = (sha, engine, llm.enabled(), llm.model())
    if key not in _LLM_CACHE or not _LLM_CACHE[key]["used"]:
        _LLM_CACHE[key] = llm.extract(text)
    return _LLM_CACHE[key]
