"""The contact network: who is in touch with whom, through calls, messages and payments.

Nodes are linked identities (see common.py); an edge is any record between two of them.
*Record owners* are the people whose own records are in the case: a phone's owner, an account's
holder, a subscriber in the operator's records.

PAT-SHORT-LIVED     a party (not a record owner) whose every record falls within `max_lifetime_h`,
                    with at least `min_contacts` records, in a case covering at least
                    `min_case_span_h`: active briefly and heavily, the way a throwaway number is.
PAT-SHARED-CONTACT  a party in touch with at least `min_parties` different record owners other
                    than itself: a link between people whose records were seized separately.
"""
from __future__ import annotations

from collections import defaultdict

from samay.patterns.common import (HOUR, comms, register_rule, store_pattern, thresholds, tz_name, when)


def graph(events):
    edges = defaultdict(list)  # party -> [(other party, event)]
    for e in events:
        if (comms(e) or e.kind == "TXN") and e.actor and e.other and e.actor != e.other:
            edges[e.actor].append((e.other, e))
            edges[e.other].append((e.actor, e))
    return edges


def record_owners(events, ids) -> set[str]:
    out = set()
    for e in events:
        if e.kind == "TXN" and e.payload.get("owner_key"):
            out.add(ids.find(e.payload["owner_key"]))
        if e.kind == "CALL" and e.payload.get("subscriber"):
            out.add(ids.find(e.payload["subscriber"]))
        if e.device and comms(e) and not e.device.startswith(("telco", "bank")):
            out.add(ids.find(f"owner:{e.device}"))
    return out


@register_rule
def short_lived(conn, case_id, events, ids) -> int:
    t = thresholds()["short_lived"]
    if not events:
        return 0
    span = max(e.upper for e in events) - min(e.lower for e in events)
    if span < t["min_case_span_h"] * HOUR:
        return 0
    owners = record_owners(events, ids)
    n = 0
    for party, links in graph(events).items():
        if party in owners:
            continue
        evs = sorted({id(e): e for _, e in links}.values(), key=lambda e: e.lower)
        life = evs[-1].upper - evs[0].lower
        if len(evs) < t["min_contacts"] or life > t["max_lifetime_h"] * HOUR:
            continue
        name = ids.label(party)
        store_pattern(
            conn, case_id, "PAT-SHORT-LIVED",
            f"Short-lived contact: {name}, {len(evs)} records within {life / HOUR:.1f} h, then nothing",
            (f"Every record involving {name} falls between {when(evs[0].lower)} and {when(evs[-1].upper)} "
             f"({tz_name()}), while the case's records cover {span / HOUR / 24:.1f} days. A party that is busy "
             f"for a short time and then vanishes is how throwaway numbers and accounts behave; it can also be "
             f"an ordinary one-off. Identify the subscriber or holder."),
            evs, {"party": party, "records": len(evs), "lifetime_ms": life, "case_span_ms": span}, ids)
        n += 1
    return n


@register_rule
def shared_contacts(conn, case_id, events, ids) -> int:
    t = thresholds()["shared_contact"]
    owners = record_owners(events, ids)
    n = 0
    for party, links in graph(events).items():
        reached = defaultdict(list)
        for other, e in links:
            if other in owners and other != party:
                reached[other].append(e)
        if len(reached) < t["min_parties"]:
            continue
        names = [ids.label(o) for o in sorted(reached)]
        evs = sorted({id(e): e for es in reached.values() for e in es}.values(), key=lambda e: e.lower)
        store_pattern(
            conn, case_id, "PAT-SHARED-CONTACT",
            f"Shared contact: {ids.label(party)} is in touch with {len(reached)} people whose records are in this case",
            (f"{ids.label(party)} has records with each of: " + "; ".join(
                f"{nm} ({len(reached[o])} records)" for nm, o in zip(names, sorted(reached)))
             + ". These people's records came from separate sources (their own phones, statements or numbers), so "
               "this party connects them."),
            evs, {"party": party, "reaches": {o: len(es) for o, es in reached.items()}}, ids)
        n += 1
    return n
