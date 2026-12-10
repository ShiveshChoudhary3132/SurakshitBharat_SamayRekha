"""Breaks in a routine, each measured against the source's own usual activity.

A *source* is one stream of records with one owner: a phone, a CCTV recorder, one subscriber in the
operator's records, one bank account. Its usual activity is its hourly profile: how many records
fall in each hour of the day, per day of the period its records cover (quiet days count as zero).

PAT-SILENCE      a gap with no records where the profile expects at least `min_expected`
                 (Poisson chance of a gap that empty by luck: e^-7 < 0.1%).
PAT-BURST        an hour with at least `min_events` records and a Poisson tail probability of at
                 most `max_p` against the profile, computed without the burst's own records.
PAT-NEW-CONTACT  a party first seen at least `min_history_days` after the records start, then in
                 at least `min_contacts` records within `window_h`.
"""
from __future__ import annotations

import math
from collections import defaultdict

from samay.patterns.common import (DAY, HOUR, MIN, PEvent, comms, day_of, local, minute_of_day,
                                   register_rule, store_pattern, thresholds, timed, tz_name, when)


def source_key(e: PEvent):
    if e.kind == "TXN" and e.payload.get("owner_key"):
        return ("account", e.actor)
    if e.kind == "CALL" and e.payload.get("subscriber"):
        return ("subscriber", e.payload["subscriber"])
    if e.device and e.kind in ("CALL", "MESSAGE", "SMS", "DVR_MOTION", "PHOTO"):
        return ("device", e.device)
    return None


def source_name(key, ids) -> str:
    kind, v = key
    return {"account": f"account of {ids.label(v)}", "subscriber": f"phone number {ids.label(ids.find(v))}",
            "device": f"the {v}"}[kind]


class Profile:
    """Records per hour of the day, per covered day."""

    def __init__(self, evs: list[PEvent]):
        self.evs = evs
        self.days = (local(evs[-1].mid).date() - local(evs[0].mid).date()).days + 1
        self.hour = [0] * 24
        for e in evs:
            self.hour[local(e.mid).hour] += 1

    def expected(self, a: float, b: float, leave_out: list[PEvent] = ()) -> float:
        """Expected records in [a, b] (ms), from the hourly rate; `leave_out` records are not counted."""
        hour = list(self.hour)
        for e in leave_out:
            hour[local(e.mid).hour] -= 1
        tot, t = 0.0, a
        while t < b:
            m = minute_of_day(t)
            step = min(b - t, (60 - m % 60) * MIN)
            tot += hour[int(m // 60)] / self.days * step / HOUR
            t += step
        return tot


def poisson_tail(k: int, lam: float) -> float:
    """P(X >= k) for X ~ Poisson(lam)."""
    if lam <= 0:
        return 0.0 if k > 0 else 1.0
    term = math.exp(-lam)
    cdf = 0.0
    for i in range(k):
        cdf += term
        term *= lam / (i + 1)
    return max(0.0, 1.0 - cdf)


def _sources(events):
    out = defaultdict(list)
    for e in events:
        k = source_key(e)
        if k and timed(e):
            out[k].append(e)
    for v in out.values():
        v.sort(key=lambda e: e.mid)
    return out


@register_rule
def silences(conn, case_id, events, ids) -> int:
    t = thresholds()["silence"]
    n = 0
    for key, evs in _sources(events).items():
        if len(evs) < 2:
            continue
        prof = Profile(evs)
        if prof.days < t["min_observed_days"]:
            continue
        for a, b in zip(evs, evs[1:]):
            gap = b.lower - a.upper
            if gap < t["min_gap_h"] * HOUR:
                continue
            exp = prof.expected(a.upper, b.lower)
            if exp < t["min_expected"]:
                continue
            who = source_name(key, ids)
            store_pattern(
                conn, case_id, "PAT-SILENCE",
                f"Silence: no records from {who} for {gap / HOUR:.1f} h, {when(a.upper)} to {when(b.lower)}",
                (f"Over the {prof.days} days its records cover, {who} usually has about {exp:.0f} records in those "
                 f"hours of the day; this time it has none. The chance of a gap this empty by luck is about "
                 f"{math.exp(-exp):.1e}. A device switched off, put away, or records deleted are all possible: "
                 f"the cited rows are the last record before and the first after ({tz_name()})."),
                [a, b], {"source": list(key), "gap_ms": gap, "expected": round(exp, 1), "observed_days": prof.days,
                         "from": a.upper, "to": b.lower}, ids)
            n += 1
    return n


@register_rule
def bursts(conn, case_id, events, ids) -> int:
    t = thresholds()["burst"]
    w = t["window_min"] * MIN
    n = 0
    for key, evs in _sources(events).items():
        if len(evs) < t["min_events"]:
            continue
        prof = Profile(evs)
        if prof.days < t["min_observed_days"]:
            continue
        cands = []
        for i, s in enumerate(evs):
            inside = [e for e in evs[i:] if e.mid < s.mid + w]
            if len(inside) < t["min_events"]:
                continue
            exp = prof.expected(s.mid, s.mid + w, leave_out=inside)
            p = poisson_tail(len(inside), exp)
            if p <= t["max_p"]:
                cands.append((len(inside), -p, s.mid, inside, exp, p))
        taken: list[tuple[float, float]] = []
        for cnt, _, start, inside, exp, p in sorted(cands, key=lambda c: (-c[0], c[1])):
            if any(start < b and start + w > a for a, b in taken):
                continue
            taken.append((start, start + w))
            who = source_name(key, ids)
            store_pattern(
                conn, case_id, "PAT-BURST",
                f"Burst: {cnt} records from {who} within {t['window_min']} min from {when(start)}",
                (f"{who} usually has about {exp:.1f} records in that hour of the day (over the {prof.days} days its "
                 f"records cover, not counting these). {cnt} in one window has a probability of about {p:.1e} by "
                 f"chance ({tz_name()})."),
                inside, {"source": list(key), "count": cnt, "expected": round(exp, 2), "p": p, "start": start,
                         "observed_days": prof.days}, ids)
            n += 1
    return n


@register_rule
def new_contacts(conn, case_id, events, ids) -> int:
    t = thresholds()["new_contact"]
    if not events:
        return 0
    start = min(e.lower for e in events)
    by_party = defaultdict(list)
    for e in events:
        if comms(e) or e.kind == "TXN":
            for p in {e.actor, e.other} - {None}:
                by_party[p].append(e)
    # the people whose records these are (phone owners, account holders) are not "new contacts"
    owners = {e.actor for e in events if e.kind == "TXN"} | {ids.find(f"owner:{e.device}") for e in events if e.device}
    n = 0
    for party, evs in by_party.items():
        if party in owners:
            continue
        evs.sort(key=lambda e: e.lower)
        first = evs[0]
        if first.lower - start < t["min_history_days"] * DAY:
            continue
        soon = [e for e in evs if e.lower <= first.lower + t["window_h"] * HOUR]
        if len(soon) < t["min_contacts"]:
            continue
        days_in = (first.lower - start) / DAY
        name = ids.label(party)
        kinds = sorted({e.kind.lower() for e in soon})
        store_pattern(
            conn, case_id, "PAT-NEW-CONTACT",
            f"New contact: {name} first appears {days_in:.0f} days into the records, then {len(soon)} contacts "
            f"in {t['window_h']} h",
            (f"The records start {when(start)}; {name} is first seen {when(first.lower)} ({first.where()}) and then "
             f"appears in {len(soon)} records ({', '.join(kinds)}) within {t['window_h']} h ({tz_name()}). A party "
             f"who arrives late and is suddenly central is worth identifying."),
            soon, {"party": party, "first_seen": first.lower, "records_start": start, "contacts": len(soon),
                   "window_h": t["window_h"]}, ids)
        n += 1
    return n
