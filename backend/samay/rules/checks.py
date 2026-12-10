"""Check primitives for the rule bank. Plain, deterministic Python; no ML, no fuzzy matching.

Each check takes (conn, case_id, params) and returns either a list of Hits, or a string
explaining why it could not run (e.g. the evidence it needs was not supplied). Time
comparisons use the stored intervals and fire only when they hold at the conservative end
of the error bars (intervals.strictly_before).
"""
from __future__ import annotations

import json
from collections import defaultdict

from samay.adapters.base import parse_row_locator
from samay.clock.anchors import _all_source_names
from samay.db import store
from samay.intervals import MINUTE, Interval, strictly_before
from samay.model import SourceRef
from samay.rules.engine import Hit


def _events(conn, case_id: str, *, extractors=None, kinds=None, device=None) -> list[dict]:
    rows = conn.execute(
        """SELECT e.id, e.kind, e.actor, e.counterparty, e.raw_timestamp, e.utc_lower, e.utc_upper, e.tz_declaration,
                  e.payload_json, d.label AS device, r.extractor, r.locator, r.source_id,
                  s.file_name, s.sha256 AS source_sha
           FROM events e JOIN source_refs r ON r.id = e.source_ref_id
           JOIN sources s ON s.id = r.source_id LEFT JOIN devices d ON d.id = e.device_id
           WHERE e.case_id = ?""", (case_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["payload"] = json.loads(d.pop("payload_json") or "{}")
        if (d["payload"].get("review") or {}).get("state") == "REJECTED":
            continue  # rejected by a reviewer: no rule reasons from it
        d["iv"] = Interval(d["utc_lower"], d["utc_upper"])
        span = parse_row_locator(d["locator"])
        d["line"] = span[0] if span else None
        if extractors and d["extractor"] not in extractors:
            continue
        if kinds and d["kind"] not in kinds:
            continue
        if device and d["device"] != device:
            continue
        out.append(d)
    return out


def _loc(e) -> str:
    return f"{e['file_name']} {e['locator']}"


def _gap_s(earlier: Interval, later: Interval) -> float:
    """Smallest possible separation, in seconds."""
    return round((later.lower - earlier.upper) / 1000, 1)


# ------------------------------------------------------------------ causality
def reply_before_message(conn, case_id, params):
    """Adjacent turns in a chat export (B follows A, different sender): B answers A.
    CONFLICT if B is entirely before A: reply.upper < message.lower."""
    hits = []
    by_src = defaultdict(list)
    for e in _events(conn, case_id, extractors=params.get("extractors"), kinds=["MESSAGE"]):
        by_src[e["source_id"]].append(e)
    for evs in by_src.values():
        evs.sort(key=lambda e: e["line"])
        for a, b in zip(evs, evs[1:]):
            if a["actor"] and b["actor"] and a["actor"] != b["actor"] \
                    and strictly_before(b["iv"], a["iv"]):
                hits.append(Hit((a["id"], b["id"]), {
                    "a_loc": _loc(a), "a_raw": a["raw_timestamp"], "a_actor": a["actor"],
                    "a_text": a["payload"].get("text", "")[:80],
                    "b_loc": _loc(b), "b_raw": b["raw_timestamp"], "b_actor": b["actor"],
                    "b_text": b["payload"].get("text", "")[:80],
                    "min_gap_s": _gap_s(b["iv"], a["iv"])}))
    return hits


# ------------------------------------------------------------------ ordering
def append_only_order(conn, case_id, params):
    """A log written top-to-bottom: a row entirely earlier than the row above it."""
    hits = []
    by_src = defaultdict(list)
    for e in _events(conn, case_id, extractors=params.get("extractors")):
        if e["line"] is not None:
            by_src[e["source_id"]].append(e)
    for evs in by_src.values():
        evs.sort(key=lambda e: e["line"])
        for a, b in zip(evs, evs[1:]):
            if strictly_before(b["iv"], a["iv"]):
                hits.append(Hit((a["id"], b["id"]), {
                    "a_loc": _loc(a), "a_raw": a["raw_timestamp"],
                    "b_loc": _loc(b), "b_raw": b["raw_timestamp"],
                    "min_gap_s": _gap_s(b["iv"], a["iv"])}))
    return hits


def copy_before_capture(conn, case_id, params):
    """A copy of a photo (file written / sent on WhatsApp) entirely before the photo was taken."""
    via = params.get("via", "mtime")
    photos = defaultdict(list)
    for p in _events(conn, case_id, kinds=["PHOTO"]):
        photos[p["source_sha"]].append(p)
    if not photos:
        return "no photo with an EXIF capture time was supplied"
    if via == "mtime":
        copies = [(e, e["payload"].get("sha256")) for e in _events(conn, case_id, kinds=["FILE_MTIME"])]
    elif via == "attachment":
        names = _all_source_names(conn, case_id)
        copies = [(e, names.get(e["payload"].get("attachment")))
                  for e in _events(conn, case_id, kinds=["MESSAGE"]) if e["payload"].get("attachment")]
    else:
        raise ValueError(f"copy_before_capture: unknown via {via!r}")
    hits = []
    for c, sha in copies:
        for p in photos.get(sha, []):
            if strictly_before(c["iv"], p["iv"]):
                hits.append(Hit((p["id"], c["id"]), {
                    "photo": p["payload"].get("file"), "p_raw": p["raw_timestamp"], "p_loc": _loc(p),
                    "c_raw": c["raw_timestamp"], "c_loc": _loc(c),
                    "min_gap_s": _gap_s(c["iv"], p["iv"])}))
    return hits


# ------------------------------------------------------------------ custody window
def seizures(conn, case_id: str) -> dict[str, dict]:
    """Latest DEVICE_SEIZED ledger entry per device label, for this case. Entries written before
    seizures named their case carry no case_id; the append-only ledger cannot say which case they
    meant, so they still apply to any case with that device, as they did when written."""
    out = {}
    for r in conn.execute("SELECT id, reason FROM reviews WHERE action='DEVICE_SEIZED' ORDER BY id"):
        d = json.loads(r["reason"])
        if d.get("case_id", case_id) == case_id:
            out[d["device"]] = {**d, "ledger_entry": r["id"]}
    return out


def after_seizure(conn, case_id, params):
    """Events recorded by a device entirely after it was seized (device used in custody?)."""
    seized = seizures(conn, case_id)
    if not seized:
        return "no seizure time recorded for any device (custody ledger has no DEVICE_SEIZED entry)"
    hits = []
    for label, s in seized.items():
        evs = [e for e in _events(conn, case_id, device=label) if e["iv"].lower > s["seized_at_ms"]]
        if evs:
            evs.sort(key=lambda e: e["utc_lower"])
            hits.append(Hit(tuple(e["id"] for e in evs), {
                "device": label, "count": len(evs), "seized_at": s["seized_at"],
                "ledger_entry": s["ledger_entry"], "first_loc": _loc(evs[0]),
                "first_raw": evs[0]["raw_timestamp"]}))
    return hits


# ------------------------------------------------------------------ silent gaps
def counterpart_missing(conn, case_id, params):
    """A reference record (e.g. telco CDR call) with no candidate partner on the device
    (e.g. handset call log) under the anchor rule: possible deletion."""
    ref_ex, loc_ex = params["reference_extractor"], params["local_extractor"]
    local = _events(conn, case_id, extractors=[loc_ex])
    if not local:
        return f"no {loc_ex} evidence supplied, so absence cannot be judged"
    partnered = {r[0] for r in conn.execute(
        "SELECT event_a FROM anchors WHERE match_rule LIKE ? UNION "
        "SELECT event_b FROM anchors WHERE match_rule LIKE ?",
        (params["anchor_rule"] + "%", params["anchor_rule"] + "%"))}
    min_dur = params.get("min_duration_s", 1)
    hits = []
    for e in _events(conn, case_id, extractors=[ref_ex]):
        if e["id"] in partnered or e["payload"].get("duration_s", 0) < min_dur:
            continue
        hits.append(Hit((e["id"],), {
            "loc": _loc(e), "raw": e["raw_timestamp"], "other": e["payload"].get("other_party"),
            "duration_s": e["payload"].get("duration_s"), "call_type": e["payload"].get("call_type")}))
    return hits


def activity_gap(conn, case_id, params):
    """Consecutive events of a recorder separated by more than max_gap_minutes (at minimum)."""
    evs = _events(conn, case_id, device=params["device"], kinds=params.get("kinds"))
    if len(evs) < 2:
        return f"fewer than 2 events from {params['device']}"
    evs.sort(key=lambda e: e["utc_lower"])
    limit = params["max_gap_minutes"] * MINUTE
    hits = []
    for a, b in zip(evs, evs[1:]):
        if b["iv"].lower - a["iv"].upper > limit:
            hits.append(Hit((a["id"], b["id"]), {
                "device": params["device"], "a_loc": _loc(a), "a_raw": a["raw_timestamp"],
                "b_loc": _loc(b), "b_raw": b["raw_timestamp"],
                "min_gap_min": round((b["iv"].lower - a["iv"].upper) / MINUTE, 1)}))
    return hits


# ------------------------------------------------------------------ metadata
def _whole_file_ref(conn, source_id: int, size: int) -> int:
    return store.insert_source_ref(conn, SourceRef(source_id, f"bytes:0-{max(0, size - 1)}",
                                                   "rule_bank", "1"))


def listing_hash_mismatch(conn, case_id, params):
    """Extraction listing says file X has hash H; the supplied file X hashes differently."""
    by_name = {}
    for s in store.case_sources(conn, case_id):  # a same-named file in another case is not this one
        prof = s["profile"]
        for rel in [prof.get("relative_path", "")] + prof.get("aliases", []):
            if rel:
                by_name.setdefault(rel.replace("\\", "/").rsplit("/", 1)[-1], dict(s))
    hits = []
    for e in _events(conn, case_id, kinds=["FILE_MTIME"]):
        name, listed = e["payload"].get("file"), e["payload"].get("sha256")
        s = by_name.get(name)
        if s and listed and s["sha256"] != listed:
            with conn:
                ref = _whole_file_ref(conn, s["id"], s["size_bytes"])
            hits.append(Hit((e["id"],), {"file": name, "loc": _loc(e), "listed": listed[:16],
                                         "actual": s["sha256"][:16]}, extra_ref_ids=(ref,)))
    return hits


def attachment_not_supplied(conn, case_id, params):
    names = _all_source_names(conn, case_id)
    hits = []
    for e in _events(conn, case_id, kinds=["MESSAGE"]):
        att = e["payload"].get("attachment")
        if att and att not in names:
            hits.append(Hit((e["id"],), {"attachment": att, "loc": _loc(e), "raw": e["raw_timestamp"],
                                         "actor": e["actor"]}))
    return hits


def dst_nonexistent(conn, case_id, params):
    """A wall-clock time that its own declared zone skipped (spring-forward gap). A clock that
    follows that zone cannot show it, so the clock or the declared zone is wrong."""
    named = conn.execute("SELECT COUNT(*) FROM events WHERE case_id=? AND provenance_class='TZ_INFERRED'"
                         " AND tz_declaration LIKE '%/%'", (case_id,)).fetchone()[0]
    if not named:
        return "no file names a time zone with daylight saving (e.g. Europe/London), so none can apply"
    evs = _events(conn, case_id)
    hits = []
    for e in evs:
        if e["payload"].get("dst") == "nonexistent":
            hits.append(Hit((e["id"],), {"loc": _loc(e), "raw": e["raw_timestamp"],
                                         "zone": e.get("tz_declaration") or "the declared zone"}))
    return hits


CHECKS = {
    "reply_before_message": reply_before_message,
    "append_only_order": append_only_order,
    "copy_before_capture": copy_before_capture,
    "after_seizure": after_seizure,
    "counterpart_missing": counterpart_missing,
    "activity_gap": activity_gap,
    "listing_hash_mismatch": listing_hash_mismatch,
    "attachment_not_supplied": attachment_not_supplied,
    "dst_nonexistent": dst_nonexistent,
}
