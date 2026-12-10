"""PAT-ROUTINE: the same activity at the same time of day on many days.

Activities are grouped by what they are and who they are between: calls between two people,
messages between two people, payments between two accounts, motion on one CCTV channel. A group is
a routine when one window of `window_min` minutes of the day holds events on at least `min_days`
different days, and on at least `min_share` of the days the group is active at all.

Clock uncertainty: only events whose corrected time is known to within `max_event_width_min` count,
and an event counts only if its whole interval lies inside the window. So the routine holds for
every reading of the timestamps that the error bars allow.
"""
from __future__ import annotations

from collections import defaultdict

from samay.patterns.common import (MIN, PEvent, day_of, hhmm, minute_of_day, party_key, register_rule,
                                   store_pattern, thresholds, timed, tz_name)

KIND_WORDS = {"CALL": "calls", "MESSAGE": "messages", "SMS": "SMS", "TXN": "payments", "DVR_MOTION": "CCTV motion",
              "PHOTO": "photos"}


def group_key(e: PEvent):
    if e.kind == "DVR_MOTION":
        return (e.kind, (e.raw_actor or "?",))
    if e.kind in ("CALL", "MESSAGE", "SMS", "TXN"):
        k = party_key(e)
        return (e.kind, k) if k else None
    return None


def describe(key, ids) -> str:
    kind, parties = key
    if kind == "DVR_MOTION":
        return f"CCTV motion on channel {parties[0]}"
    names = [ids.label(p) for p in parties]
    return f"{KIND_WORDS.get(kind, kind.lower())} between {' and '.join(names)}" if len(names) == 2 \
        else f"{KIND_WORDS.get(kind, kind.lower())} from {names[0]}"


def _inside(e: PEvent, start: float, width: float) -> bool:
    """Whole interval [lower, upper], as minutes of the day, within [start, start + width) (wrapping)."""
    a = (minute_of_day(e.lower) - start) % 1440
    return a + e.width / MIN <= width


def best_window(events: list[PEvent], width: float):
    """The window (start minute) holding events on the most days. Each event's start is a candidate."""
    best = None
    for c in events:
        start = minute_of_day(c.lower)
        hit = [e for e in events if _inside(e, start, width)]
        # the "day" of an event is counted from the window's start, so a 23:30-00:30 routine is one night
        days = {day_of(e.mid - start * MIN) for e in hit}
        score = (len(days), len(hit))
        if best is None or score > best[0]:
            best = (score, start, hit, days)
    return best


def find(events: list[PEvent]) -> dict:
    groups = defaultdict(list)
    for e in events:
        k = group_key(e)
        if k and timed(e):
            groups[k].append(e)
    return groups


@register_rule
def routines(conn, case_id, events, ids) -> int:
    t = thresholds()["routine"]
    n = 0
    for key, evs in find(events).items():
        active_days = {day_of(e.mid) for e in evs}
        if len(active_days) < t["min_days"]:
            continue
        (ndays, _), start, hit, days = best_window(evs, t["window_min"])
        share = ndays / len(active_days)
        if ndays < t["min_days"] or share < t["min_share"]:
            continue
        hit.sort(key=lambda e: e.lower)
        first = min(hit, key=lambda e: (minute_of_day(e.lower) - start) % 1440)
        last = max(hit, key=lambda e: (minute_of_day(e.upper) - start) % 1440)
        span = f"{hhmm(first.lower)}–{hhmm(last.upper)}"
        what = describe(key, ids)
        store_pattern(
            conn, case_id, "PAT-ROUTINE",
            f"Routine: {what}, {span} on {ndays} of {len(active_days)} days",
            (f"{len(hit)} records fall between {span} ({tz_name()}) on {ndays} different days, out of the "
             f"{len(active_days)} days on which these {what.split(' ')[0]} happen at all. Each counted record's "
             f"corrected time lies wholly inside that window. A routine is a lead: it shows when this usually "
             f"happens, so a record outside it, or a day without it, may be worth a look."),
            hit, {"group": [key[0], list(key[1])], "window_start_min": round(start), "window_min": t["window_min"],
                  "days": sorted(days), "active_days": len(active_days), "share": round(share, 2),
                  "timezone": tz_name()}, ids, severity="low")
        n += 1
    return n
