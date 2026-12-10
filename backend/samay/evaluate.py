"""`make eval`: score the whole pipeline against the generator's ground truth.

    python -m samay.evaluate [--json out.json] [--no-color]

Two synthetic cases are ingested from scratch into in-memory databases:
  * DEMO-01, with planted defects: ordering, clocks, anchors, conflicts, abstention, traceability
    and per-module precision are scored on it;
  * CONTROL-01, the same story with every planted defect removed: the false-alarm rate.

Read-only with respect to the app: nothing touches var/samay.db. Exit code 1 if traceability
coverage is below 100% (the one hard requirement), otherwise 0.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from itertools import combinations
from pathlib import Path

from samay.adapters.base import parse_row_locator, read_lines
from samay.db import store
from samay.ingest import ingest_folder, sha256_file

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "data" / "case_DEMO-01"
CONTROL = ROOT / "data" / "case_CONTROL-01"
TIE_MS = 1000  # pairs whose true times are closer than this are ties and not scored


def ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso).timestamp() * 1000)


def pct(a: int, b: int) -> float | None:
    return None if b == 0 else 100.0 * a / b


# ================================================================== loading
def load(case_dir: Path, case_id: str):
    conn = store.connect(":memory:")
    t0 = time.perf_counter()
    ingest_folder(conn, case_dir / "exhibits", case_id=case_id)
    took = time.perf_counter() - t0
    truth = json.loads((case_dir / "ground_truth.json").read_text(encoding="utf-8"))
    return conn, truth, took


def events(conn, case_id: str) -> list[dict]:
    out = []
    for r in conn.execute(
            """SELECT e.*, r.locator, s.file_name, d.label AS device FROM events e
               JOIN source_refs r ON r.id=e.source_ref_id JOIN sources s ON s.id=r.source_id
               LEFT JOIN devices d ON d.id=e.device_id WHERE e.case_id=?""", (case_id,)):
        d = dict(r)
        d["payload"] = json.loads(d.pop("payload_json") or "{}")
        span = parse_row_locator(d["locator"])
        d["row"] = span[0] if span else None
        out.append(d)
    return out


def truth_times(truth: dict) -> dict[tuple, int]:
    """(file, row | locator | 'PHOTO') -> true instant (epoch ms)."""
    t: dict[tuple, int] = {}
    for e in truth["events"]:
        t[(e["exhibit"], e["row"])] = ms(e["true_ist"])
    for p in truth["photos"]:
        if p["has_exif"]:
            t[(p["exhibit"], "PHOTO")] = ms(p["true_ist"])
    for name, st in truth["statements"].items():
        for r in st["rows"]:
            t[(name, f"page:{r['page']}/table:{r['table']}/row:{r['row']}")] = ms(r["true_ist"])
    for a in truth["anchors"]["sms_statement"]:
        t[("sms_inbox.csv", a["sms_row"])] = t[(a["statement"], a["locator"])] + a["delivery_delay_s"] * 1000
    for c in truth["calls"]:
        if c.get("call_log_row"):
            t[("call_log.csv", c["call_log_row"])] = ms(c["true_ist"])
        if c.get("cdr_row"):
            t[("cdr_operator_A.csv", c["cdr_row"])] = ms(c["true_ist"])
    return t


def key_of(e: dict) -> tuple:
    if e["kind"] == "PHOTO":
        return (e["file_name"], "PHOTO")
    if e["locator"].startswith("page:"):
        return (e["file_name"], e["locator"])
    return (e["file_name"], e["row"])


# ================================================================== metrics
def ordering(evs: list[dict], tt: dict) -> dict:
    scored = []
    for e in evs:
        true = tt.get(key_of(e))
        if true is None:
            continue
        raw = (e["payload"].get("parsed") or {}).get("reading_ms", e["payload"].get("reading_ms"))
        scored.append((true, e["utc_lower"], e["utc_upper"], raw, e))
    pairs = raw_ok = ctr_ok = decided = decided_ok = 0
    wrong = []
    for (ta, la, ua, ra, ea), (tb, lb, ub, rb, eb) in combinations(scored, 2):
        if abs(ta - tb) < TIE_MS:
            continue
        pairs += 1
        sign = 1 if tb > ta else -1
        raw_ok += (rb - ra) * sign > 0
        ctr_ok += ((lb + ub) - (la + ua)) * sign > 0
        if ua < lb or ub < la:
            decided += 1
            if (1 if ua < lb else -1) == sign:
                decided_ok += 1
            else:
                wrong.append([[ea["file_name"], ea["locator"]], [eb["file_name"], eb["locator"]]])
    inside = sum(1 for t, lo, hi, _, _ in scored if lo <= t <= hi)
    misses = [{"file": e["file_name"], "locator": e["locator"], "true_ms": t, "interval": [lo, hi]}
              for t, lo, hi, _, e in scored if not lo <= t <= hi]
    return {"events_scored": len(scored), "events_total": len(evs), "pairs": pairs,
            "raw_order_pct": pct(raw_ok, pairs), "corrected_order_pct": pct(ctr_ok, pairs),
            "decided_pairs": decided, "decided_pct": pct(decided, pairs), "decided_correct": decided_ok,
            "decided_correct_pct": pct(decided_ok, decided), "decided_wrong": wrong,
            "truth_inside_interval": inside, "truth_inside_pct": pct(inside, len(scored)), "misses": misses}


def _summarise_misses(od: dict, truth: dict) -> dict:
    """Group interval misses per file: count, largest miss (s), and whether it is a planted line."""
    planted = {(p["exhibit"], p.get(k)) for p in truth["planted_conflicts"] for k in ("reply_row", "message_row")}
    out: dict[str, list] = {}
    for m in od["misses"]:
        lo, hi = m["interval"]
        miss = (lo - m["true_ms"] if m["true_ms"] < lo else m["true_ms"] - hi) / 1000
        span = parse_row_locator(m["locator"])
        x = out.setdefault(m["file"], [0, 0.0, False])
        x[0] += 1
        x[1] = max(x[1], miss)
        x[2] = x[2] or (m["file"], span[0] if span else None) in planted
    od["miss_summary"] = out

    def is_planted(side):
        span = parse_row_locator(side[1])
        return (side[0], span[0] if span else None) in planted
    od["decided_wrong_planted"] = sum(1 for a, b in od["decided_wrong"] if is_planted(a) or is_planted(b))
    return od


def skew(conn, truth: dict, case_id: str) -> dict:
    devs = {d["label"]: dict(d) for d in conn.execute("SELECT * FROM devices WHERE case_id=?", (case_id,))}
    rows = []
    for label, t in truth["devices"].items():
        if t.get("trusted"):
            continue
        d = devs.get(label)
        if not d or d["clock_offset_ms"] is None:
            rows.append({"device": label, "true_s": t["true_offset_ms"] / 1000, "solved_s": None,
                         "abs_err_s": None, "sigma_s": None, "anchors": d["anchor_count"] if d else 0})
            continue
        err = abs(d["clock_offset_ms"] - t["true_offset_ms"]) / 1000
        sig = (d["clock_sigma_ms"] or 0) / 1000
        rows.append({"device": label, "true_s": t["true_offset_ms"] / 1000, "solved_s": d["clock_offset_ms"] / 1000,
                     "abs_err_s": err, "sigma_s": sig, "within_2sigma": err <= 2 * sig,
                     "anchors": d["anchor_count"]})
    solved = [r["abs_err_s"] for r in rows if r["abs_err_s"] is not None]
    return {"devices": rows, "mae_s": sum(solved) / len(solved) if solved else None}


def _anchor_rows(conn, case_id: str) -> list[dict]:
    q = """SELECT a.*, ea.kind AS kind_a, eb.kind AS kind_b, sa.file_name AS file_a, sb.file_name AS file_b,
                  ra.locator AS loc_a, rb.locator AS loc_b, ea.payload_json AS pa, eb.payload_json AS pb
           FROM anchors a JOIN events ea ON ea.id=a.event_a JOIN events eb ON eb.id=a.event_b
           JOIN source_refs ra ON ra.id=ea.source_ref_id JOIN source_refs rb ON rb.id=eb.source_ref_id
           JOIN sources sa ON sa.id=ra.source_id JOIN sources sb ON sb.id=rb.source_id WHERE ea.case_id=?"""
    out = []
    for r in conn.execute(q, (case_id,)):
        d = dict(r)
        d["rule"], _, d["refused"] = d["match_rule"].partition("|REFUSED:")
        sides = {}
        for s in ("a", "b"):
            span = parse_row_locator(d[f"loc_{s}"])
            sides[d[f"file_{s}"]] = {"loc": d[f"loc_{s}"], "row": span[0] if span else None,
                                     "kind": d[f"kind_{s}"], "payload": json.loads(d[f"p{s}"] or "{}")}
        d["sides"] = sides
        out.append(d)
    return out


def _genuine(a: dict, truth: dict) -> bool | None:
    """Is this anchor candidate a real same-moment pair, per ground truth? None = cannot tell."""
    s, rule = a["sides"], a["rule"]
    if rule == "calllog_cdr":
        cl, cdr = s.get("call_log.csv"), s.get("cdr_operator_A.csv")
        return bool(cl and cdr) and any(p["call_log_row"] == cl["row"] and p["cdr_row"] == cdr["row"]
                                        for p in truth["anchors"]["calllog_cdr"])
    if rule == "sms_statement":
        sms = s.get("sms_inbox.csv")
        stmt = next(((f, v) for f, v in s.items() if f.startswith("statement_")), None)
        if not sms or not stmt:
            return False  # e.g. a forwarded copy inside the chat: never a genuine receive-time anchor
        return any(p["sms_row"] == sms["row"] and p["statement"] == stmt[0] and p["locator"] == stmt[1]["loc"]
                   for p in truth["anchors"]["sms_statement"])
    photo = next(((f, v) for f, v in s.items() if v["kind"] == "PHOTO"), None)
    if not photo:
        return None
    if rule == "photo_mtime_sha":
        lst = s.get("handset_file_listing.csv")
        return bool(lst) and lst["payload"].get("file") == photo[0]
    if rule == "photo_wa_sha":
        wa = s.get("WA_chat_export.txt")
        tag = next((e["tag"] for e in truth["events"] if wa and e["exhibit"] == "WA_chat_export.txt"
                    and e["row"] == wa["row"]), None)
        return tag == f"attach_{photo[0]}"
    if rule == "dvr_photo_corr":
        dvr = s.get("DVR_events.log")
        corr = next((e.get("corr") for e in truth["events"] if dvr and e["exhibit"] == "DVR_events.log"
                     and e["row"] == dvr["row"]), None)
        want = next((p["dvr_corr"] for p in truth["photos"] if p["exhibit"] == photo[0]), None)
        return corr is not None and corr == want
    return None


def anchors(conn, case_id: str, truth: dict) -> dict:
    rows = _anchor_rows(conn, case_id)
    acc = [a for a in rows if not a["refused"]]
    by_rule: dict[str, dict] = {}
    for a in acc:
        g = _genuine(a, truth)
        r = by_rule.setdefault(a["rule"], {"accepted": 0, "genuine": 0, "unscored": 0})
        r["accepted"] += 1
        r["genuine"] += g is True
        r["unscored"] += g is None
    scored = sum(r["accepted"] - r["unscored"] for r in by_rule.values())
    genuine = sum(r["genuine"] for r in by_rule.values())
    # recall over the explicitly listed, usable truth pairs
    want_calls = [p for p in truth["anchors"]["calllog_cdr"] if not p["ambiguous"]]
    got_calls = sum(1 for p in want_calls if any(
        a["rule"] == "calllog_cdr" and a["sides"].get("call_log.csv", {}).get("row") == p["call_log_row"]
        and a["sides"].get("cdr_operator_A.csv", {}).get("row") == p["cdr_row"] for a in acc))
    want_sms = truth["anchors"]["sms_statement"]
    got_sms = sum(1 for p in want_sms if any(
        a["rule"] == "sms_statement" and a["sides"].get("sms_inbox.csv", {}).get("row") == p["sms_row"]
        and a["sides"].get(p["statement"], {}).get("loc") == p["locator"] for a in acc))
    return {"accepted": len(acc), "refused": len(rows) - len(acc), "scored": scored, "genuine": genuine,
            "precision_pct": pct(genuine, scored), "by_rule": by_rule,
            "recall_listed": {"found": got_calls + got_sms, "of": len(want_calls) + len(want_sms),
                              "pct": pct(got_calls + got_sms, len(want_calls) + len(want_sms))},
            "_rows": rows}


def _findings(conn, case_id: str) -> list[dict]:
    out = []
    for f in conn.execute("SELECT * FROM findings WHERE case_id=? ORDER BY id", (case_id,)):
        d = dict(f)
        d["basis"] = json.loads(d.pop("basis_json") or "{}")
        d["refs"] = {(r[0], r[1]) for r in conn.execute(
            """SELECT s.file_name, r.locator FROM finding_refs fr JOIN source_refs r ON r.id=fr.source_ref_id
               JOIN sources s ON s.id=r.source_id WHERE fr.finding_id=?""", (f["id"],))}
        out.append(d)
    return out


def _rows_cited(f: dict, file: str) -> set[int]:
    out = set()
    for fn, loc in f["refs"]:
        span = parse_row_locator(loc) if fn == file else None
        if span:
            out |= set(range(span[0], span[1] + 1))
    return out


def planted_defects(truth: dict) -> list[dict]:
    out = [dict(p, kind="rule") for p in truth["planted_conflicts"]]
    out += [{"kind": "pramaan", "rule_id": "PRM (Anomalous)", "exhibit": f}
            for f, v in truth["pramaan"].items() if v["expected"] == "Anomalous"]
    return out


def _matches(f: dict, p: dict) -> bool:
    if p["kind"] == "pramaan":
        return f["module"] == "pramaan" and f["basis"].get("verdict") == "Anomalous" \
            and (f["basis"].get("file") or "").replace("\\", "/") == p["exhibit"]
    if f["rule_id"] != p["rule_id"]:
        return False
    rows = _rows_cited(f, p["exhibit"])
    want = [p[k] for k in ("message_row", "reply_row", "cdr_row") if k in p]
    return all(r in rows for r in want)


def conflicts(fs: list[dict], truth: dict) -> dict:
    planted = planted_defects(truth)
    raised = [f for f in fs if f["status"] == "CONFLICT"]
    tp = [f for f in raised if any(_matches(f, p) for p in planted)]
    found = [p for p in planted if any(_matches(f, p) for f in fs if f["status"] in ("CONFLICT", "REVIEW"))]
    return {"conflicts_raised": len(raised), "true_conflicts": len(tp), "precision_pct": pct(len(tp), len(raised)),
            "planted": len(planted), "planted_found": len(found), "recall_pct": pct(len(found), len(planted)),
            "missed": [p["rule_id"] for p in planted if p not in found],
            "unmatched": [f"{f['rule_id']} {f['title']}" for f in raised if f not in tp]}


def false_alarms(conn, case_id: str, truth: dict) -> dict:
    fs = _findings(conn, case_id)
    n_ex = conn.execute("SELECT count(*) FROM sources").fetchone()[0]
    alarms = [f for f in fs if f["status"] == "CONFLICT"
              or (f["module"] == "pramaan" and f["basis"].get("verdict") == "Anomalous")]
    flagged = set()
    for f in alarms:
        flagged |= {fn for fn, _ in f["refs"]}
    leads: dict[str, int] = {}
    for f in fs:
        if f["status"] == "REVIEW":
            leads[f["rule_id"]] = leads.get(f["rule_id"], 0) + 1
    return {"exhibits": n_ex, "events": conn.execute("SELECT count(*) FROM events").fetchone()[0],
            "alarms": len(alarms), "exhibits_flagged": len(flagged), "rate_pct": pct(len(flagged), n_ex),
            "alarm_titles": [f"{f['rule_id']} {f['title']}" for f in alarms], "review_leads": leads,
            "planted_conflicts_in_truth": len(truth["planted_conflicts"])}


def abstention(conn, case_id: str, truth: dict, anchor_rows: list[dict], fs: list[dict]) -> dict:
    amb_cl = {p["call_log_row"] for p in truth["anchors"]["calllog_cdr"] if p["ambiguous"]}
    amb_cdr = {p["cdr_row"] for p in truth["anchors"]["calllog_cdr"] if p["ambiguous"]}
    fwd_rows = {e["row"] for e in truth["events"] if e["exhibit"] == "WA_chat_export.txt"
                and (e.get("tag") or "").startswith("sms_txn")}
    items = []
    for a in anchor_rows:
        if not a["refused"]:
            continue
        s = a["sides"]
        if a["rule"] == "calllog_cdr":
            genuine = s.get("call_log.csv", {}).get("row") in amb_cl and s.get("cdr_operator_A.csv", {}).get("row") in amb_cdr
            items.append(("anchor: two calls same number, near-equal duration", genuine))
        elif a["rule"] == "sms_statement":
            genuine = s.get("WA_chat_export.txt", {}).get("row") in fwd_rows
            items.append(("anchor: forwarded SMS (forward time, not receive time)", genuine))
        else:
            items.append((f"anchor: {a['rule']}", None))
    for f in fs:
        if f["status"] != "INSUFFICIENT_DATA":
            continue
        if f["module"] == "pramaan":
            exp = truth["pramaan"].get((f["basis"].get("file") or "").replace("\\", "/"), {}).get("expected")
            items.append(("integrity: nothing to test against", exp == "INSUFFICIENT_DATA"))
        else:
            items.append((f"{f['module']}: {f['rule_id']}", None))
    for d in conn.execute("SELECT label FROM devices WHERE case_id=? AND clock_offset_ms IS NULL", (case_id,)):
        items.append((f"clock: {d[0]} not solved", None))
    scored = [g for _, g in items if g is not None]
    groups: dict[str, list[int]] = {}
    for what, g in items:
        x = groups.setdefault(what, [0, 0, 0])
        x[0] += 1
        x[1] += g is True
        x[2] += g is None
    # how many genuinely unresolvable items (per truth) were refused
    should = len(fwd_rows) + sum(1 for v in truth["pramaan"].values() if v["expected"] == "INSUFFICIENT_DATA")
    refused_fwd = sum(1 for w, g in items if w.startswith("anchor: forwarded") and g)
    refused_ins = sum(1 for w, g in items if w.startswith("integrity:") and g)
    amb_rows_refused = {a["sides"].get("call_log.csv", {}).get("row") for a in anchor_rows
                        if a["refused"] and a["rule"] == "calllog_cdr"}
    should += len(amb_cl)
    caught = refused_fwd + refused_ins + len(amb_cl & amb_rows_refused)
    accepted_amb = sum(1 for a in anchor_rows if not a["refused"] and a["rule"] == "calllog_cdr"
                       and a["sides"].get("call_log.csv", {}).get("row") in amb_cl)
    return {"refused": len(items), "scored": len(scored), "genuine": sum(scored),
            "precision_pct": pct(sum(scored), len(scored)), "groups": groups,
            "unresolvable_in_truth": should, "refused_of_those": caught, "recall_pct": pct(caught, should),
            "ambiguous_accepted": accepted_amb}


def traceability(conn, case_id: str) -> dict:
    from samay.dhanjaal.statement import locate

    files: dict[int, Path] = {}
    ok_files = 0
    for s in conn.execute("SELECT id, sha256, tech_profile_json FROM sources"):
        p = Path(json.loads(s["tech_profile_json"])["path"])
        files[s["id"]] = p
        ok_files += p.is_file() and sha256_file(p) == s["sha256"]

    def resolves(source_id: int, locator: str, raw: str | None) -> bool:
        path = files[source_id]
        try:
            span = parse_row_locator(locator)
            if span:
                lines = read_lines(path)
                if not 1 <= span[0] <= span[1] <= len(lines):
                    return False
                return raw is None or raw in lines[span[0] - 1]
            if locator.startswith("page:"):
                lines, i = locate(path, locator)
                return raw is None or all(part in lines[i] for part in raw.split())
            if locator.startswith("ocr:"):
                from samay.seizure import ocr
                lines, i, _ln = ocr.locate(path, locator)
                return raw is None or raw in lines[i]
            if locator.startswith("bytes:"):
                a, b = (int(x) for x in locator[6:].split("-"))
                data = path.read_bytes()
                if not 0 <= a <= b < len(data):
                    return False
                return raw is None or data[a:b + 1].decode("ascii", "replace") == raw
        except Exception:  # noqa: BLE001 (an unresolvable locator is exactly what we count)
            return False
        return False

    ev = conn.execute("""SELECT e.raw_timestamp, r.locator, r.source_id FROM events e
                         JOIN source_refs r ON r.id=e.source_ref_id WHERE e.case_id=?""", (case_id,)).fetchall()
    ev_ok = sum(resolves(r["source_id"], r["locator"], r["raw_timestamp"]) for r in ev)
    fs = conn.execute("SELECT id FROM findings WHERE case_id=?", (case_id,)).fetchall()
    f_ok = refs = refs_ok = 0
    for f in fs:
        rr = conn.execute("""SELECT r.locator, r.source_id FROM finding_refs fr
                             JOIN source_refs r ON r.id=fr.source_ref_id WHERE fr.finding_id=?""", (f["id"],)).fetchall()
        good = [resolves(r["source_id"], r["locator"], None) for r in rr]
        refs += len(good)
        refs_ok += sum(good)
        f_ok += bool(good) and all(good)
    edges = conn.execute("SELECT count(*) FROM edges").fetchone()[0]
    total = len(ev) + len(fs)
    return {"events": len(ev), "events_ok": ev_ok, "findings": len(fs), "findings_ok": f_ok,
            "finding_refs": refs, "finding_refs_ok": refs_ok, "money_edges": edges,
            "files": len(files), "files_hash_ok": ok_files,
            "coverage_pct": pct(ev_ok + f_ok, total)}


def module_precision(fs: list[dict], truth: dict) -> dict:
    planted = planted_defects(truth)
    dj = truth["dhanjaal"]

    def judge(f) -> bool | None:
        m, rid, b = f["module"], f["rule_id"], f["basis"]
        if m == "rules":
            return any(_matches(f, p) for p in planted if p["kind"] == "rule")
        if m == "pramaan":
            exp = truth["pramaan"].get((b.get("file") or "").replace("\\", "/"), {}).get("expected")
            if exp is None:
                return None
            got = b.get("verdict") if exp in ("Anomalous", "Consistent") else f["status"]
            return got == exp
        if m == "seizure":
            planted_imeis = {p["written"] for p in truth.get("seizure", {}).get("imei_transposed", [])}
            return rid == "SEZ-IMEI-001" and b.get("written") in planted_imeis
        if m == "dhanjaal":
            ent = b.get("entity")
            cited = {(r["file"], r["locator"]) for r in b.get("rows", [])}
            if rid == "DJ-001":
                return any({(p["statement"], p["in"]), (p["statement"], p["out"])} <= cited for p in dj["pass_through"])
            if rid == "DJ-002":
                return ent in dj["fan_in"]
            if rid == "DJ-003":
                return ent in dj["fan_out"]
            if rid == "DJ-004":
                return ent in dj["structuring"]
            if rid == "DJ-005":
                return any(set(b.get("cycle", [])) == set(c) for c in dj["cycles"])
            if rid == "DJ-006":
                return [ent, b.get("target")] in dj.get("scatter_gather", [])
            if rid == "DJ-007":
                return ent in dj.get("gather_scatter", [])
            if rid.startswith("DJ-REC"):
                return any(fn in dj["unreliable_statements"] for fn, _ in f["refs"])
            return None
        return None

    out: dict[str, dict] = {}
    for f in fs:
        r = out.setdefault(f["module"], {"findings": 0, "CONFLICT": 0, "REVIEW": 0, "INSUFFICIENT_DATA": 0,
                                         "HIGH": 0, "scored": 0, "correct": 0, "wrong": []})
        r["findings"] += 1
        r[f["status"]] += 1
        j = judge(f)
        if j is not None:
            r["scored"] += 1
            r["correct"] += j
            if not j:
                r["wrong"].append(f"{f['rule_id']} {f['title']}")
    for r in out.values():
        r["precision_pct"] = pct(r["correct"], r["scored"])
    return out


def peak_rss_mb() -> float | None:
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            pmc = PMC()
            pmc.cb = ctypes.sizeof(PMC)
            k32 = ctypes.WinDLL("kernel32")
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi = ctypes.WinDLL("psapi")
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
            if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
                return pmc.PeakWorkingSetSize / 2**20
            return None
        import resource
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return r / 2**20 if sys.platform == "darwin" else r / 1024
    except Exception:  # noqa: BLE001
        return None


# ================================================================== run + report
def run(demo: Path = DEMO, control: Path = CONTROL) -> dict:
    t0 = time.perf_counter()
    conn, truth, took = load(demo, "DEMO")
    evs = events(conn, "DEMO")
    fs = _findings(conn, "DEMO")
    anc = anchors(conn, "DEMO", truth)
    res = {
        "case": truth["case_id"], "ingest_s": took,
        "ordering": _summarise_misses(ordering(evs, truth_times(truth)), truth),
        "skew": skew(conn, truth, "DEMO"),
        "anchors": {k: v for k, v in anc.items() if k != "_rows"},
        "conflicts": conflicts(fs, truth),
        "abstention": abstention(conn, "DEMO", truth, anc["_rows"], fs),
        "traceability": traceability(conn, "DEMO"),
        "modules": module_precision(fs, truth),
        "by_status": {s: sum(1 for f in fs if f["status"] == s)
                      for s in ("CONFLICT", "REVIEW", "INSUFFICIENT_DATA", "HIGH")},
    }
    if (control / "exhibits").is_dir():
        cconn, ctruth, _ = load(control, "CONTROL")
        res["false_alarm"] = dict(false_alarms(cconn, "CONTROL", ctruth), case=ctruth["case_id"])
        res["control_traceability"] = traceability(cconn, "CONTROL")
    else:
        res["false_alarm"] = None
    from samay.clock import scenarios
    res["clock_scenarios"] = scenarios.run()
    res["seconds"] = time.perf_counter() - t0
    res["peak_rss_mb"] = peak_rss_mb()
    return res


class _Out:
    def __init__(self, color: bool):
        self.c = color
        self.lines: list[str] = []

    def col(self, s: str, code: str) -> str:
        return f"\033[{code}m{s}\033[0m" if self.c else s

    def good(self, s):
        return self.col(s, "1;32")

    def bad(self, s):
        return self.col(s, "1;31")

    def warn(self, s):
        return self.col(s, "1;33")

    def head(self, s):
        self.lines += ["", self.col(s, "1"), "-" * len(s)]

    def p(self, s=""):
        self.lines.append(s)


def f1(x: float | None, unit: str = "%") -> str:
    """One decimal, but never round a shortfall up to a clean 100.0%."""
    if x is None:
        return "n/a"
    if unit == "%" and 99.95 <= x < 100:
        return f"{x:.2f}{unit}"
    return f"{x:.1f}{unit}"


def report(r: dict, color: bool = True) -> str:
    o = _Out(color)
    o.p(o.col(f"Samay-Rekha evaluation - {r['case']} against ground truth (synthetic, offline)", "1"))

    od = r["ordering"]
    o.head("1. Event ordering")
    o.p(f"{od['events_scored']} of {od['events_total']} events have a true time; {od['pairs']} pairs at least 1 s apart.")
    o.p(f"  order by time as printed in the files (IST assumed, no correction): {f1(od['raw_order_pct'])}")
    o.p(f"  order by corrected time (interval centre):                         {o.good(f1(od['corrected_order_pct']))}")
    o.p(f"  order the tool commits to (intervals do not overlap): {od['decided_pairs']} pairs "
        f"({f1(od['decided_pct'])}), correct {f1(od['decided_correct_pct'])}")
    nw, npl = len(od["decided_wrong"]), od.get("decided_wrong_planted", 0)
    if nw:
        why = "all involve the planted reordered line, which CAUS-001 flags" if nw == npl else             f"{npl} involve a planted line; {nw - npl} do not"
        o.p("    " + (o.warn if nw == npl else o.bad)(f"{nw} committed pair(s) in the wrong order: {why}"))
    o.p(f"  true time inside the event's interval: {od['truth_inside_interval']}/{od['events_scored']} "
        f"({f1(od['truth_inside_pct'])})")
    for file, (n, worst, planted) in sorted(od.get("miss_summary", {}).items()):
        note = " - the planted reordered line: its printed time is wrong by design" if planted else ""
        o.p("    " + o.warn(f"outside: {file} x{n}, by up to {worst:.1f} s") + note)

    sk = r["skew"]
    o.head("2. Clock-skew recovery (absolute error, seconds)")
    o.p(f"  {'device':<10}{'planted':>12}{'recovered':>12}{'error':>9}{'sigma':>8}{'anchors':>9}  within 2 sigma")
    for d in sk["devices"]:
        if d["solved_s"] is None:
            o.p(f"  {d['device']:<10}{d['true_s']:>+12.1f}{'not solved':>12}")
            continue
        w = o.good("yes") if d["within_2sigma"] else o.warn("no")
        o.p(f"  {d['device']:<10}{d['true_s']:>+12.1f}{d['solved_s']:>+12.1f}{d['abs_err_s']:>9.1f}"
            f"{d['sigma_s']:>8.1f}{d['anchors']:>9}  {w}")
    o.p(f"  mean absolute error: {o.good(f1(sk['mae_s'], ' s'))}")

    an = r["anchors"]
    o.head("3. Anchor pairs")
    o.p(f"  accepted {an['accepted']}, refused {an['refused']}. Precision (genuine / accepted): "
        f"{o.good(f1(an['precision_pct'])) if an['precision_pct'] == 100 else o.bad(f1(an['precision_pct']))} "
        f"({an['genuine']}/{an['scored']})")
    for rule, x in sorted(an["by_rule"].items()):
        o.p(f"    {rule:<18}{x['genuine']}/{x['accepted'] - x['unscored']} genuine")
    rl = an["recall_listed"]
    o.p(f"  listed call/SMS pairs found: {rl['found']}/{rl['of']} ({f1(rl['pct'])})")

    cf = r["conflicts"]
    o.head("4. Conflicts")
    o.p(f"  precision: {f1(cf['precision_pct'])}  ({cf['true_conflicts']} of {cf['conflicts_raised']} CONFLICT findings "
        f"match a planted defect)")
    o.p(f"  recall:    {f1(cf['recall_pct'])}  ({cf['planted_found']} of {cf['planted']} planted defects found)")
    for m in cf["missed"]:
        o.p("    " + o.bad(f"missed: {m}"))
    for u in cf["unmatched"]:
        o.p("    " + o.bad(f"not planted: {u}"))

    fa = r["false_alarm"]
    o.head("5. False alarms on the clean control set")
    if fa is None:
        o.p("  " + o.warn("control case not generated: python data/gen/generate_case.py --control"))
    else:
        rate = f1(fa["rate_pct"])
        o.p(f"  {fa['case']}: {fa['exhibits']} exhibits, {fa['events']} events, no planted defects.")
        o.p(f"  exhibits falsely flagged (CONFLICT or tampering verdict): {fa['exhibits_flagged']}/{fa['exhibits']} "
            f"= {o.good(rate) if fa['alarms'] == 0 else o.bad(rate)}")
        for t in fa["alarm_titles"]:
            o.p("    " + o.bad(t))
        leads = ", ".join(f"{k} x{v}" for k, v in sorted(fa["review_leads"].items()))
        o.p(f"  REVIEW leads, not alarms (a person verifies): {leads or 'none'}")

    ab = r["abstention"]
    o.head("6. Abstention quality")
    o.p(f"  items the tool refused to decide: {ab['refused']}; genuinely unresolvable per ground truth: "
        f"{ab['genuine']}/{ab['scored']} ({f1(ab['precision_pct'])})")
    for what, (n, g, u) in ab["groups"].items():
        o.p(f"    {what:<58}{n:>3}" + ("" if u else f"   genuine {g}/{n}"))
    o.p(f"  of the {ab['unresolvable_in_truth']} unresolvable items in the ground truth, refused: "
        f"{ab['refused_of_those']} ({f1(ab['recall_pct'])}); ambiguous calls wrongly accepted: {ab['ambiguous_accepted']}")

    tr = r["traceability"]
    o.head("7. Traceability coverage (must be 100%)")
    cov = f1(tr["coverage_pct"])
    o.p(f"  events whose locator opens the exact source line with the raw string: {tr['events_ok']}/{tr['events']}")
    o.p(f"  findings whose every cited row resolves: {tr['findings_ok']}/{tr['findings']} "
        f"({tr['finding_refs_ok']}/{tr['finding_refs']} citations)")
    o.p(f"  evidence files matching their registered SHA-256: {tr['files_hash_ok']}/{tr['files']}")
    o.p(f"  coverage: {o.good(cov) if tr['coverage_pct'] == 100 else o.bad(cov)}")
    ct = r.get("control_traceability")
    if ct:
        o.p(f"  control case coverage: {f1(ct['coverage_pct'])}")

    o.head("8. Findings per module")
    o.p(f"  {'module':<10}{'findings':>9}{'CONFLICT':>10}{'REVIEW':>8}{'INSUFF.':>9}{'HIGH':>6}   precision")
    for m, x in sorted(r["modules"].items()):
        o.p(f"  {m:<10}{x['findings']:>9}{x['CONFLICT']:>10}{x['REVIEW']:>8}{x['INSUFFICIENT_DATA']:>9}{x['HIGH']:>6}"
            f"   {f1(x['precision_pct'])} ({x['correct']}/{x['scored']})")
        for w in x["wrong"]:
            o.p("      " + o.bad(f"wrong: {w}"))
    bs = r["by_status"]
    o.p(f"  CONFLICT {bs['CONFLICT']} and INSUFFICIENT_DATA {bs['INSUFFICIENT_DATA']} are counted apart: "
        "an abstention is an outcome, not an error.")

    cs = r.get("clock_scenarios")
    if cs:
        o.head("9. Clock-fault scenarios (seeded, synthetic anchors)")
        o.p(f"  {cs['per_kind']} scenarios per fault, seed {cs['seed']}. A fault counts as detectable only if it is "
            "larger than 4x the median anchor sigma.")
        k = cs["kinds"]
        c = k["constant"]
        o.p(f"  {'constant offset (healthy clock)':<34} flagged {c['false_alarms']}/{c['scenarios']} = "
            + (o.good if c["false_alarm_pct"] <= 2 else o.bad)(f1(c["false_alarm_pct"])) + " false alarms")
        names = {"drift": "drifting clock", "step": "clock reset (step)", "zone": "clock set to another zone",
                 "bad_anchor": "one wrong anchor (named correctly)"}
        for kind in ("drift", "step", "zone", "bad_anchor"):
            x = k[kind]
            o.p(f"  {names[kind]:<34} found {x['found']}/{x['detectable']} detectable = "
                + (o.good if (x["recall_pct"] or 0) >= 90 else o.warn)(f1(x["recall_pct"]))
                + (f"; {x['also_flagged_other']} explained as another fault" if x["also_flagged_other"] else ""))

    o.head("Run")
    rss = r["peak_rss_mb"]
    o.p(f"  {r['seconds']:.1f} s total (demo ingest + analysis {r['ingest_s']:.1f} s); peak RSS "
        f"{'n/a' if rss is None else f'{rss:.0f} MB'} (budget 2048 MB, LLM off); no network.")
    return "\n".join(o.lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Score Samay-Rekha against the synthetic ground truth.")
    ap.add_argument("--json", help="also write the full results as JSON to this path")
    ap.add_argument("--no-color", action="store_true")
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    if os.name == "nt":
        os.system("")  # ANSI colours in the Windows console
    r = run()
    print(report(r, color=not a.no_color and sys.stdout.isatty()))
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(json.dumps(r, indent=1, default=str), encoding="utf-8")
    return 0 if r["traceability"]["coverage_pct"] == 100 else 1


if __name__ == "__main__":
    sys.exit(main())
