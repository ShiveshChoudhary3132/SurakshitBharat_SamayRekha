"""PAT-SEQUENCE: the same chain of steps, across kinds of record, happening again and again.

Each record becomes a step: what it is and who it is from and to (linked identities), e.g.
"message Arjun -> Neha", "payment CUBK:4821 -> NGCB:7310", "call 555... -> 555...", "CCTV motion CH03".
A chain is 2 or 3 steps, each starting no earlier than the previous one and within
`max_step_gap_min` after it ends. A chain counts only if it crosses at least `min_kinds` kinds of
record (chat back-and-forth alone is not a pattern), no two consecutive steps are the same, and no
two of its records are one act seen twice (an anchor pair). It is reported when it happens at least
`min_occurrences` times with no record shared between occurrences, and more often than chance:
if each step happened at random within the hours the case is active, a chain of these steps would
turn up about λ = n1 · Π min(1, n_i · gap / active time) times; the chain is kept only if
P(Poisson(λ) ≥ occurrences) ≤ `max_p`. Busy streams (a chatty chat, a CCTV channel firing all day)
therefore need many more repeats than rare steps (a payment, a call to a new number). A 2-step chain that only ever
happens inside a reported 3-step chain (as any two of its steps) is not reported separately.
"""
from __future__ import annotations

from collections import defaultdict

from samay.patterns.breaks import poisson_tail
from samay.patterns.common import (HOUR, MIN, PEvent, local, register_rule, store_pattern, thresholds, timed,
                                   tz_name, when)

MAX_NEXT = 12  # successors looked at per step: keeps dense chats from exploding the search


def step(e: PEvent):
    if e.kind == "TXN":
        own, cp = e.actor, e.other
        src, dst = (own, cp) if e.payload.get("dir") == "DR" else (cp, own)
        return ("TXN", src, dst)
    if e.kind in ("CALL", "MESSAGE", "SMS"):
        return (e.kind, e.actor, e.other)
    if e.kind == "DVR_MOTION":
        return ("DVR_MOTION", e.raw_actor, None)
    if e.kind == "PHOTO":
        return ("PHOTO", e.device, None)
    return None


def say(st, ids) -> str:
    kind, a, b = st
    if kind == "DVR_MOTION":
        return f"CCTV motion on {a}"
    if kind == "PHOTO":
        return f"photo taken on the {a}"
    word = {"TXN": "payment", "CALL": "call", "MESSAGE": "message", "SMS": "SMS"}[kind]
    return f"{word} {ids.label(a)} → {ids.label(b)}" if b else f"{word} from {ids.label(a)}"


def chains(events: list[PEvent], gap_ms: int, max_len: int):
    evs = [e for e in events if timed(e) and step(e)]
    evs.sort(key=lambda e: (e.lower, e.id))
    nxt = {}
    for i, e in enumerate(evs):
        out = []
        for f in evs[i + 1:]:
            if f.lower - e.upper > gap_ms:
                break
            if f.lower >= e.lower and f.id not in e.twins and step(f) != step(e):
                out.append(f)
            if len(out) >= MAX_NEXT:
                break
        nxt[e.id] = out
    found = defaultdict(list)

    def grow(path):
        if len(path) >= 2:
            found[tuple(step(e) for e in path)].append(tuple(path))
        if len(path) < max_len:
            for f in nxt[path[-1].id]:
                if all(f.id not in p.twins for p in path):
                    grow(path + [f])

    for e in evs:
        grow([e])
    return found


def disjoint(instances):
    used, keep = set(), []
    for inst in sorted(instances, key=lambda p: (p[0].lower, p[-1].upper)):
        ids_ = {e.id for e in inst}
        if not ids_ & used:
            keep.append(inst)
            used |= ids_
    return keep


@register_rule
def sequences(conn, case_id, events, ids) -> int:
    t = thresholds()["sequence"]
    gap = t["max_step_gap_min"] * MIN
    found = chains(events, gap, t["max_len"])
    usable = [e for e in events if timed(e) and step(e)]
    count = defaultdict(int)
    for e in usable:
        count[step(e)] += 1
    # active time: the hours of the day, on each day, in which the case has any record at all
    active = max(1, len({local(e.mid).strftime("%Y-%m-%d %H") for e in usable})) * HOUR
    good, chance = {}, {}
    for pat, inst in found.items():
        if len({s[0] for s in pat}) < t["min_kinds"]:
            continue
        occ = disjoint(inst)
        if len(occ) < t["min_occurrences"]:
            continue
        lam = count[pat[0]]
        for st in pat[1:]:
            lam *= min(1.0, count[st] * gap / active)
        p = poisson_tail(len(occ), lam)
        if p <= t["max_p"]:
            good[pat], chance[pat] = occ, (lam, p)
    # a shorter chain whose every occurrence sits inside a longer reported one adds nothing
    longer = [p for p in good if len(p) == 3]
    for pat in [p for p in good if len(p) == 2]:
        inner = {e.id for p in longer if pat in (p[:2], p[1:], (p[0], p[2])) for o in good[p] for e in o}
        if all({e.id for e in o} <= inner for o in good[pat]):
            del good[pat]
    n = 0
    # most repeats first; a chain whose every occurrence shares records with one already reported is the
    # same episodes seen through a different choice of steps, and is left out
    ranked = sorted(good.items(), key=lambda kv: (-len(kv[1]), chance[kv[0]][1], -len(kv[0])))
    shown: list[set[int]] = []
    for pat, occ in ranked:
        if n >= t["max_reported"]:
            break
        sets = [{e.id for e in o} for o in occ]
        if shown and all(any(s & d for d in shown) for s in sets):
            continue
        shown += sets
        lam, p = chance[pat]
        steps = ", then ".join(say(s, ids) for s in pat)
        lines = "; ".join(f"{when(o[0].lower)}–{when(o[-1].upper)[-5:]}" for o in occ)
        store_pattern(
            conn, case_id, "PAT-SEQUENCE",
            f"Repeated sequence ×{len(occ)}: {steps}",
            (f"The same {len(pat)} steps happen {len(occ)} times, each step within {t['max_step_gap_min']} min of "
             f"the one before: {lines} ({tz_name()}). By chance alone, given how often each step happens, about "
             f"{lam:.2f} would be expected (probability of {len(occ)} or more: {p:.1e}). A chain that repeats "
             f"across chat, calls and payments can be a method; check each occurrence's rows."),
            [e for o in occ for e in o],
            {"steps": [list(s) for s in pat], "occurrences": [[e.id for e in o] for o in occ],
             "max_step_gap_min": t["max_step_gap_min"], "expected_by_chance": round(lam, 3), "p": p}, ids)
        n += 1
    return n
