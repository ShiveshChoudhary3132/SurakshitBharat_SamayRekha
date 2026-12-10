"""Human review: Accept / Reject / Correct, recorded in the custody ledger, then re-propagated.

The ledger is the only record of a decision. Each entry names its target by a key that survives
re-ingest and re-analysis (row ids do not):
  event    -> source file SHA-256 + locator
  finding  -> fingerprint = SHA-256(module | rule id | sorted cited "sha:locator")
  source   -> file SHA-256 (time-zone corrections apply to every naive timestamp in that file)

`apply_decisions` is the first pipeline step: it re-reads the ledger and applies time-zone
corrections and rejections to freshly parsed events. `repropagate` resets every event to its
parse-time interval, re-runs the whole pipeline and returns a diff: which events moved and by
how much, how each clock offset changed, which findings appeared or went away.

A reviewer-declared zone becomes TZ_INFERRED (±1 h): still amber. A human decision does not turn
a guess into an explicit offset, and nothing here ever renders green.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta

from samay import custody
from samay.db import store
from samay.tz.resolver import AMBER_CLASSES, HALF_WIDTH_MS, IST, resolve, zone_from

MIN_REASON = 10
EVENT_ACTIONS = {"ACCEPT", "REJECT", "REOPEN"}
FINDING_ACTIONS = {"ACCEPT", "DISMISS", "REOPEN"}
REASON_REQUIRED = {"EVENT_REJECT", "FINDING_DISMISS", "SOURCE_TZ_CORRECT", "CLOCK_OFFSET_SET"}
# A manually entered clock offset: at most a year either way, uncertainty 1 ms to 1 day.
MAX_MANUAL_OFFSET_MS = 366 * 24 * 3600 * 1000
MAX_MANUAL_SIGMA_MS = 24 * 3600 * 1000
MOVE_THRESHOLD_MS = 1000
CORRECTABLE = {"NAIVE_ASSUMED_IST", "UNKNOWN", "TZ_INFERRED"}


class ReviewError(ValueError):
    pass


# ------------------------------------------------------------------ identities
def event_key(conn, event_id: int) -> dict:
    r = conn.execute("""SELECT e.id, e.raw_timestamp, r.locator, s.sha256, s.file_name FROM events e
                        JOIN source_refs r ON r.id=e.source_ref_id JOIN sources s ON s.id=r.source_id
                        WHERE e.id=?""", (event_id,)).fetchone()
    if not r:
        raise ReviewError(f"no event {event_id}")
    return {"source_sha256": r["sha256"], "locator": r["locator"], "file": r["file_name"],
            "raw": r["raw_timestamp"]}


def finding_fingerprint(conn, finding_id: int) -> dict:
    f = conn.execute("SELECT module, rule_id, title FROM findings WHERE id=?", (finding_id,)).fetchone()
    if not f:
        raise ReviewError(f"no finding {finding_id}")
    cites = sorted(f"{r['sha256']}:{r['locator']}" for r in conn.execute(
        """SELECT s.sha256, r.locator FROM finding_refs fr JOIN source_refs r ON r.id=fr.source_ref_id
           JOIN sources s ON s.id=r.source_id WHERE fr.finding_id=?""", (finding_id,)))
    fp = hashlib.sha256("|".join([f["module"], f["rule_id"], *cites]).encode()).hexdigest()
    return {"fingerprint": fp, "rule_id": f["rule_id"], "title": f["title"]}


def _ledger(conn):
    for r in conn.execute("SELECT id, reviewer, action, reason, ts FROM reviews ORDER BY id"):
        if not r["action"].startswith(("EVENT_", "FINDING_", "SOURCE_TZ_", "CLOCK_OFFSET_")):
            continue
        try:
            body = json.loads(r["reason"] or "{}")
        except json.JSONDecodeError:
            continue
        yield {**body, "ledger_id": r["id"], "reviewer": r["reviewer"], "action": r["action"], "ts": r["ts"]}


def states(conn) -> dict:
    """Latest decision per target, replayed from the ledger in order."""
    ev, fi, tz, clk = {}, {}, {}, {}
    for e in _ledger(conn):
        if e["action"].startswith("EVENT_"):
            k = (e.get("source_sha256"), e.get("locator"))
            ev.pop(k, None) if e["action"] == "EVENT_REOPEN" else ev.__setitem__(k, e)
        elif e["action"].startswith("FINDING_"):
            k = e.get("fingerprint")
            fi.pop(k, None) if e["action"] == "FINDING_REOPEN" else fi.__setitem__(k, e)
        elif e["action"] == "SOURCE_TZ_CORRECT":
            tz[e.get("source_sha256")] = e
        elif e["action"] == "SOURCE_TZ_REVERT":
            tz.pop(e.get("source_sha256"), None)
        elif e["action"] == "CLOCK_OFFSET_SET":
            clk[(e.get("case_id"), e.get("device"))] = e
        elif e["action"] == "CLOCK_OFFSET_REVERT":
            clk.pop((e.get("case_id"), e.get("device")), None)
    return {"events": ev, "findings": fi, "tz": tz, "clock": clk}


def manual_offsets(conn, case_id: str) -> dict[str, dict]:
    """device label -> the reviewer-entered offset in force for it (the latest SET not reverted)."""
    return {dev: e for (cid, dev), e in states(conn)["clock"].items() if cid == case_id}


def is_rejected(payload: dict) -> bool:
    return (payload.get("review") or {}).get("state") == "REJECTED"


# ------------------------------------------------------------------ recording decisions
def _check(reviewer: str, action: str, text: str | None):
    if not (reviewer or "").strip():
        raise ReviewError("reviewer name is required")
    if action in REASON_REQUIRED and len((text or "").strip()) < MIN_REASON:
        raise ReviewError(f"{action} needs a typed reason of at least {MIN_REASON} characters")


def record_event(conn, event_id: int, action: str, reviewer: str, text: str | None = None) -> dict:
    if action not in EVENT_ACTIONS:
        raise ReviewError(f"unknown event action {action!r}")
    act = f"EVENT_{action}"
    _check(reviewer, act, text)
    key = event_key(conn, event_id)
    # The ledger is permanent: a reopen with no decision behind it would record an undo of nothing.
    if action == "REOPEN" and (key["source_sha256"], key["locator"]) not in states(conn)["events"]:
        raise ReviewError(f"event {event_id} has no review decision to reopen")
    with conn:
        return custody.append(conn, target_type="EVENT", target_id=event_id, reviewer=reviewer.strip(),
                              action=act, reason=json.dumps({**key, "text": (text or "").strip()},
                                                            ensure_ascii=False, sort_keys=True))


def record_finding(conn, finding_id: int, action: str, reviewer: str, text: str | None = None) -> dict:
    if action not in FINDING_ACTIONS:
        raise ReviewError(f"unknown finding action {action!r}")
    act = f"FINDING_{action}"
    _check(reviewer, act, text)
    key = finding_fingerprint(conn, finding_id)
    if action == "REOPEN" and key["fingerprint"] not in states(conn)["findings"]:
        raise ReviewError(f"finding {finding_id} has no review decision to reopen")
    with conn:
        return custody.append(conn, target_type="FINDING", target_id=finding_id, reviewer=reviewer.strip(),
                              action=act, reason=json.dumps({**key, "text": (text or "").strip()},
                                                            ensure_ascii=False, sort_keys=True))


def record_clock(conn, case_id: str, device: str, offset_ms: int | None, sigma_ms: int | None,
                 reviewer: str, text: str | None = None) -> dict:
    """Set a device's clock offset by hand (e.g. the DVR's displayed time noted against a trusted
    clock at seizure), or with offset_ms=None go back to the solved value. Offset = device reading
    minus true time. The entry goes in the custody ledger; nothing else stores it."""
    from samay.adapters import trusted_device_labels
    d = conn.execute("SELECT id FROM devices WHERE case_id=? AND label=?", (case_id, device)).fetchone()
    if not d:
        raise ReviewError(f"no device {device!r} in this case")
    if device in trusted_device_labels(conn, case_id):
        raise ReviewError(f"{device} is a reference clock (offset fixed at 0) and cannot be set by hand")
    act = "CLOCK_OFFSET_SET" if offset_ms is not None else "CLOCK_OFFSET_REVERT"
    _check(reviewer, act, text)
    body = {"case_id": case_id, "device": device, "text": (text or "").strip()}
    if offset_ms is None:
        if device not in manual_offsets(conn, case_id):
            raise ReviewError(f"{device} has no manual offset to remove")
    else:
        if not isinstance(offset_ms, int) or abs(offset_ms) > MAX_MANUAL_OFFSET_MS:
            raise ReviewError("the offset must be a whole number of milliseconds, at most a year either way")
        if not isinstance(sigma_ms, int) or not 1 <= sigma_ms <= MAX_MANUAL_SIGMA_MS:
            raise ReviewError("give the uncertainty of the offset: between 1 ms and 24 h")
        body.update(offset_ms=offset_ms, sigma_ms=sigma_ms)
    with conn:
        return custody.append(conn, target_type="DEVICE", target_id=d["id"], reviewer=reviewer.strip(),
                              action=act, reason=json.dumps(body, ensure_ascii=False, sort_keys=True))


def correctable_classes(conn, source_id: int) -> set[str]:
    return {json.loads(r[0]).get("parsed", {}).get("provenance_class") for r in conn.execute(
        "SELECT e.payload_json FROM events e JOIN source_refs r ON r.id=e.source_ref_id WHERE r.source_id=?",
        (source_id,))}


def record_tz(conn, source_id: int, offset: str | None, reviewer: str, text: str | None = None) -> dict:
    """offset like '+04:00' declares the zone the file's naive times were written in; None reverts."""
    s = conn.execute("SELECT sha256, file_name FROM sources WHERE id=?", (source_id,)).fetchone()
    if not s:
        raise ReviewError(f"no source {source_id}")
    act = "SOURCE_TZ_CORRECT" if offset else "SOURCE_TZ_REVERT"
    _check(reviewer, act, text)
    body = {"source_sha256": s["sha256"], "file": s["file_name"], "text": (text or "").strip()}
    if not offset and s["sha256"] not in states(conn)["tz"]:
        raise ReviewError(f"{s['file_name']} has no time-zone correction to revert")
    if offset:
        classes = correctable_classes(conn, source_id)
        if not classes & CORRECTABLE:
            raise ReviewError(f"{s['file_name']} states its own offset ({', '.join(sorted(c for c in classes if c))});"
                              " a stated offset is not overridden here")
        try:
            tz = zone_from(offset)
        except Exception as e:  # noqa: BLE001
            raise ReviewError(f"not a valid offset: {offset!r}") from e
        off = tz.utcoffset(None) if hasattr(tz, "utcoffset") else None
        if off is None:
            raise ReviewError("give a fixed offset such as +04:00")
        sign = "+" if off >= timedelta(0) else "-"
        m = int(abs(off.total_seconds()) // 60)
        body["offset"] = f"{sign}{m // 60:02d}:{m % 60:02d}"
    with conn:
        return custody.append(conn, target_type="SOURCE", target_id=source_id, reviewer=reviewer.strip(),
                              action=act, reason=json.dumps(body, ensure_ascii=False, sort_keys=True))


# ------------------------------------------------------------------ pipeline step
def _wall_ms(parsed: dict, res: int) -> int | None:
    """The wall-clock reading as written in the file (ms since 1970 as if it were UTC)."""
    reading = parsed.get("reading_ms")
    if reading is None:
        return None
    base = reading - (res // 2 if res > 1000 else 0)
    cls = parsed.get("provenance_class")
    if cls == "NAIVE_ASSUMED_IST":
        return base + 5 * 3_600_000 + 30 * 60_000
    if cls == "UNKNOWN":
        return base
    if cls == "TZ_INFERRED":
        z = zone_from(parsed.get("tz_declaration") or "IST")
        off = z.utcoffset(datetime(2000, 1, 1)) if z is not IST else timedelta(hours=5, minutes=30)
        return base + int(off.total_seconds() * 1000)
    return None


def apply_decisions(conn, case_id: str) -> dict:
    st = states(conn)
    corrected = rejected = 0
    ts = store.utcnow_iso()
    rows = conn.execute("""SELECT e.id, e.utc_lower, e.utc_upper, e.provenance_class, e.payload_json,
                                  r.locator, s.sha256 FROM events e
                           JOIN source_refs r ON r.id=e.source_ref_id JOIN sources s ON s.id=r.source_id
                           WHERE e.case_id=?""", (case_id,)).fetchall()
    with conn:
        for e in rows:
            p = json.loads(e["payload_json"])
            parsed = p.get("parsed") or {}
            changed = False
            corr = st["tz"].get(e["sha256"])
            if corr and parsed.get("provenance_class") in CORRECTABLE:
                res = p.get("resolution_ms", 1000)
                wall = _wall_ms(parsed, res)
                if wall is not None:
                    local = datetime(1970, 1, 1) + timedelta(milliseconds=wall)
                    r = resolve(local, resolution_ms=res, declared_zone=corr["offset"])
                    decl = (f"reviewer {corr['reviewer']}: UTC{corr['offset']} (ledger #{corr['ledger_id']}:"
                            f" {corr['text']})")
                    before = {"utc_lower": e["utc_lower"], "utc_upper": e["utc_upper"],
                              "provenance_class": e["provenance_class"]}
                    after = {"utc_lower": r.interval.lower, "utc_upper": r.interval.upper,
                             "provenance_class": r.provenance_class}
                    p.update(reading_ms=r.reading_ms, tz_correction=decl,
                             transform=f"reviewer declared UTC{corr['offset']} for this file → applied, ±1 h"
                                       f" (was: {p.get('transform', '')})")
                    conn.execute("UPDATE events SET utc_lower=?, utc_upper=?, provenance_class=?, tz_declaration=?"
                                 " WHERE id=?", (r.interval.lower, r.interval.upper, r.provenance_class, decl, e["id"]))
                    conn.execute("INSERT INTO transforms(event_id, op, before, after, reason, ts, actor)"
                                 " VALUES (?,?,?,?,?,?,?)", (e["id"], "TZ_CORRECT", json.dumps(before),
                                                             json.dumps(after), decl, ts, f"reviewer:{corr['reviewer']}"))
                    corrected += 1
                    changed = True
            dec = st["events"].get((e["sha256"], e["locator"]))
            if dec:
                p["review"] = {"state": "REJECTED" if dec["action"] == "EVENT_REJECT" else "ACCEPTED",
                               "reviewer": dec["reviewer"], "reason": dec.get("text"),
                               "ledger_id": dec["ledger_id"], "ts": dec["ts"]}
                rejected += dec["action"] == "EVENT_REJECT"
                changed = True
            if changed:
                conn.execute("UPDATE events SET payload_json=? WHERE id=?",
                             (json.dumps(p, ensure_ascii=False, sort_keys=True), e["id"]))
    return {"step": "review", "tz_corrected_events": corrected, "rejected_events": rejected,
            "tz_corrections": sorted(v["file"] for v in st["tz"].values())}


# ------------------------------------------------------------------ re-propagation
def reset_derived(conn, case_id: str) -> None:
    """Back to parse time: drop everything derived, restore each event's parsed interval."""
    case_events = "(SELECT id FROM events WHERE case_id = ?)"
    with conn:
        # intake findings (a file changed or missing since first registration) are about the evidence
        # itself, not derived from the analysis: a re-run must not drop them
        derived = "(SELECT id FROM findings WHERE case_id=? AND module != 'intake')"
        for t in ("finding_events", "finding_refs"):
            conn.execute(f"DELETE FROM {t} WHERE finding_id IN {derived}", (case_id,))
        conn.execute("DELETE FROM findings WHERE case_id=? AND module != 'intake'", (case_id,))
        conn.execute(f"DELETE FROM anchors WHERE event_a IN {case_events} OR event_b IN {case_events}",
                     (case_id, case_id))
        conn.execute(f"DELETE FROM transforms WHERE event_id IN {case_events}", (case_id,))
        conn.execute(f"DELETE FROM edges WHERE event_id IN {case_events}", (case_id,))
        for e in conn.execute("SELECT id, payload_json FROM events WHERE case_id=?", (case_id,)).fetchall():
            p = json.loads(e["payload_json"])
            parsed = p.get("parsed")
            if not parsed:
                continue
            for k in ("clock_correction", "review", "tz_correction"):
                p.pop(k, None)
            if parsed.get("reading_ms") is not None:
                p["reading_ms"] = parsed["reading_ms"]
            if "(was: " in p.get("transform", ""):
                p["transform"] = p["transform"].rsplit("(was: ", 1)[1][:-1]
            conn.execute("UPDATE events SET utc_lower=?, utc_upper=?, provenance_class=?, tz_declaration=?,"
                         " payload_json=? WHERE id=?",
                         (parsed["utc_lower"], parsed["utc_upper"], parsed["provenance_class"],
                          parsed["tz_declaration"], json.dumps(p, ensure_ascii=False, sort_keys=True), e["id"]))
        conn.execute("UPDATE devices SET clock_offset_ms=NULL, clock_sigma_ms=NULL, anchor_count=0, method=NULL"
                     " WHERE case_id=?", (case_id,))


def snapshot(conn, case_id: str) -> dict:
    ev = {}
    for r in conn.execute("""SELECT e.id, e.raw_timestamp, e.utc_lower, e.utc_upper, e.provenance_class,
                                    e.kind, d.label AS device, r.locator, s.sha256, s.file_name
                             FROM events e JOIN source_refs r ON r.id=e.source_ref_id
                             JOIN sources s ON s.id=r.source_id LEFT JOIN devices d ON d.id=e.device_id
                             WHERE e.case_id=?""", (case_id,)):
        ev[(r["sha256"], r["locator"])] = dict(r)
    dev = {r["label"]: {"offset_ms": r["clock_offset_ms"], "sigma_ms": r["clock_sigma_ms"],
                        "anchors": r["anchor_count"]} for r in conn.execute("SELECT * FROM devices WHERE case_id=?", (case_id,))}
    fi = {}
    for r in conn.execute("SELECT id, module, rule_id, title, status FROM findings WHERE case_id=?", (case_id,)):
        fi[finding_fingerprint(conn, r["id"])["fingerprint"]] = dict(r)
    return {"events": ev, "devices": dev, "findings": fi}


def _clock_changed(b: dict | None, a: dict) -> bool:
    """A clock counts as changed at the precision the reviewer sees: 1 ms offset, 0.1 s sigma, anchor count."""
    if b is None:
        return True
    def key(c):
        return (None if c["offset_ms"] is None else round(c["offset_ms"]),
                None if c["sigma_ms"] is None else round(c["sigma_ms"] / 100), c["anchors"])
    return key(b) != key(a)


def diff(before: dict, after: dict) -> dict:
    moved, reclassified = [], 0
    for k, a in after["events"].items():
        b = before["events"].get(k)
        if not b:
            continue
        dc = (a["utc_lower"] + a["utc_upper"]) // 2 - (b["utc_lower"] + b["utc_upper"]) // 2
        dw = (a["utc_upper"] - a["utc_lower"]) - (b["utc_upper"] - b["utc_lower"])
        reclassified += a["provenance_class"] != b["provenance_class"]
        if abs(dc) >= MOVE_THRESHOLD_MS or abs(dw) >= MOVE_THRESHOLD_MS:
            moved.append({"event_id": a["id"], "file": a["file_name"], "locator": a["locator"],
                          "raw": a["raw_timestamp"], "kind": a["kind"], "device": a["device"],
                          "before": [b["utc_lower"], b["utc_upper"]], "after": [a["utc_lower"], a["utc_upper"]],
                          "class_before": b["provenance_class"], "class_after": a["provenance_class"],
                          "delta_ms": dc, "width_delta_ms": dw})
    moved.sort(key=lambda m: (-abs(m["delta_ms"]), m["file"], m["locator"]))
    groups = {}
    for m in moved:
        g = groups.setdefault((m["file"], round(m["delta_ms"] / 1000), round(m["width_delta_ms"] / 1000)),
                              {"file": m["file"], "delta_ms": m["delta_ms"], "width_delta_ms": m["width_delta_ms"],
                               "count": 0})
        g["count"] += 1
    devices = [{"label": k, "before": before["devices"].get(k), "after": v}
               for k, v in after["devices"].items() if _clock_changed(before["devices"].get(k), v)]
    fb, fa = before["findings"], after["findings"]
    return {
        "events_total": len(after["events"]), "moved": moved, "moved_groups": list(groups.values()),
        "reclassified": reclassified, "devices": devices,
        "findings_added": [fa[k] for k in fa.keys() - fb.keys()],
        "findings_removed": [fb[k] for k in fb.keys() - fa.keys()],
    }


def repropagate(conn, case_id: str) -> dict:
    from samay.pipeline import run as run_pipeline

    before = snapshot(conn, case_id)
    reset_derived(conn, case_id)
    steps = run_pipeline(conn, case_id)
    out = diff(before, snapshot(conn, case_id))
    out["steps"] = steps
    return out
