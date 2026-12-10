"""Follow the money forward in time: where could money leaving an account have gone?

Investigators number the accounts a victim's money passes through as layers (layer 1 receives it
directly, layer 2 receives from layer 1, ...). This builds that table from the statements, with
two limits that keep it honest:

* Time order. Money can only move on after it has arrived: an outgoing transfer can carry traced
  money only if a traced credit into that account could have come first (credit's earliest
  reading <= debit's latest reading). Transfers are taken in order of their earliest reading.
* Bounds, not an attribution (Möser, Böhme & Breuker 2014: every taint rule is a convention).
  The upper bound of a debit is everything traced that could have arrived before it, less what
  surely left already; it holds whatever the account's own money did. So the table says how
  much traced money *at most* can have reached an account; whatever it never reaches, it
  certainly did not reach through these statements. Per-hop upper bounds can overlap (the same
  rupee could be in either of two payments), so they are not summed into a split.

A lower bound comes from the lowest-intermediate-balance rule (LIBR), the rule courts use to trace
misappropriated funds through a mixed account: traced money held in an account can never exceed
its running balance, and later deposits do not top it back up. Where an account's statement
reconciles, every debit that takes the printed balance below the traced amount held must have
carried at least the difference. Accounts without a reliable statement give no lower bound (0).
So each hop gets [at least, at most]; the truth lies between, under either tracing convention.

Accounts with no statement show only what was paid into them; their onward movement is unknown,
and the table says so instead of treating them as the end of the trail.
"""
from __future__ import annotations

from collections import defaultdict

from samay.dhanjaal.run import Transfer, Txn


def trace(trs: list[Transfer], entities: dict, source: str, dst: str | None = None,
          since: int | None = None) -> dict:
    trs = sorted(trs, key=lambda t: (t.lower, t.upper, t.src, t.dst))
    statement = {k for k, v in entities.items() if v.get("statement")}
    seeds = [t for t in trs if t.src == source and (dst is None or t.dst == dst)
             and (since is None or t.upper >= since)]
    seed_ids = {id(t) for t in seeds}

    inflows: dict[str, list[tuple]] = defaultdict(list)  # account -> [(transfer, max, min, layer)]
    hops, layer_of, first_at = [], {}, {}
    received, lo_received, sent, lo_sent = defaultdict(int), defaultdict(int), defaultdict(int), defaultdict(int)
    lo_held = defaultdict(int)  # LIBR: traced money surely still in the account
    reliable_stmt = {k for k in statement if all(x.reliable for t in trs for x in t.sightings if x.owner == k)}
    total = sum(t.amount for t in seeds)

    def libr(t: Transfer) -> int:
        """Traced money that must have left on debit t; updates what is surely still held."""
        if t.src not in reliable_stmt:
            return 0
        row = next((x for x in t.sightings if x.owner == t.src and x.dir == "DR"), None)
        if row is None or row.balance is None:
            return 0
        out = min(t.amount, max(0, lo_held[t.src] - row.balance))
        lo_held[t.src] -= out
        return out

    def arrive(t: Transfer, hi: int, lo: int, layer: int):
        inflows[t.dst].append((t, hi, lo, layer))
        received[t.dst] += hi
        lo_received[t.dst] += lo
        lo_held[t.dst] += lo
        if t.dst not in layer_of or layer < layer_of[t.dst]:
            layer_of[t.dst] = layer
        first_at[t.dst] = min(first_at.get(t.dst, t.lower), t.lower)

    for t in trs:
        if id(t) in seed_ids:
            hops.append(_hop(t, t.amount, t.amount, 1, []))
            sent[t.src] += t.amount
            lo_sent[t.src] += t.amount
            arrive(t, t.amount, t.amount, 1)
            continue
        if t.src == source or t.src not in inflows:
            continue
        lo = libr(t)
        # traced credits that could have arrived before this debit; whatever surely left already is gone
        before = [f for f in inflows[t.src] if f[0].lower <= t.upper and f[0] is not t]
        hi = min(t.amount, total, max(0, sum(f[1] for f in before) - lo_sent[t.src]))
        if hi <= 0:
            continue
        lo = min(lo, hi)
        layer = min(f[3] for f in before) + 1
        hops.append(_hop(t, hi, lo, layer, before))
        sent[t.src] += hi
        lo_sent[t.src] += lo
        if t.dst != source:
            arrive(t, hi, lo, layer)
        else:
            received[source] += hi

    accounts = []
    acct_first = lambda k: entities.get(k, {}).get("kind") != "account"  # noqa: E731
    for k in sorted(layer_of, key=lambda k: (layer_of[k], acct_first(k), first_at[k], k)):
        has = k in statement
        accounts.append({
            "key": k, "name": entities.get(k, {}).get("name", k), "kind": entities.get(k, {}).get("kind"),
            "layer": layer_of[k], "first_reached_utc": first_at[k], "received_max_paise": received[k], "received_min_paise": lo_received[k],
            "sent_on_paise": sent[k], "has_statement": has,
            "held_max_paise": received[k] - lo_sent[k] if has else None,
            "note": None if has else (
                "leaves the banking trail here" if entities.get(k, {}).get("kind") != "account"
                else "no statement: only payments that other statements show" if sent[k]
                else "no statement: onward movement unknown"),
        })
    return {"source": source, "dst": dst, "since": since,
            "seeded_paise": sum(t.amount for t in seeds), "seeds": len(seeds),
            "returned_to_source_paise": received.get(source, 0),
            "max_layer": max(layer_of.values(), default=0), "hops": hops, "accounts": accounts,
            "method": "time-ordered; upper bound taint-first, lower bound LIBR on reconciling statements"}


def _cite(x: Txn) -> dict:
    return {"source_ref_id": x.ref_id, "event_id": x.event_id, "file": x.file, "locator": x.locator,
            "reliable": x.reliable}


def _hop(t: Transfer, hi: int, lo: int, layer: int, before: list) -> dict:
    return {"layer": layer, "src": t.src, "dst": t.dst, "amount_paise": t.amount, "carried_max_paise": hi,
            "carried_min_paise": lo, "utc_lower": t.lower, "utc_upper": t.upper, "ref": t.ref,
            "reliable": t.reliable, "rows": [_cite(x) for x in t.sightings],
            "funded_by": [{"src": f[0].src, "utc_lower": f[0].lower, "max_paise": f[1]} for f in before]}
