"""Pipeline step: money graph + detections (Dhan-Jaal).

1. Resolve accounts across statements: a counterparty "NGCB ..7310" in one statement is the owner
   of another statement when bank code and last-4 agree AND the names agree (truncation allowed).
   Same key, different name -> kept apart and reported (DJ-RES-001). No fuzzy guessing beyond that.
2. Write one `edges` row per statement row (a sighting): src -> dst, weight = amount (INR).
   The same transfer seen in two statements (same reference + amount) is one *transfer* with two
   sightings; it is drawn dashed only if every sighting comes from an unreliable statement.
3. Detections (thresholds in thresholds.yaml), each a REVIEW finding citing every row involved:
   DJ-001 rapid pass-through, DJ-002 fan-in, DJ-003 fan-out, DJ-004 structuring, DJ-005 circularity,
   DJ-006 scatter-gather, DJ-007 gather-scatter,
   DJ-REC-001 statement balances do not reconcile.
"""
from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from samay.db import store
from samay.model import Finding

MODULE = "dhanjaal"
VERSION = "0.1.0"
HOUR = 3_600_000


@lru_cache(maxsize=1)
def thresholds() -> dict:
    return yaml.safe_load(Path(__file__).with_name("thresholds.yaml").read_text(encoding="utf-8"))


def inr(paise: int) -> str:
    rupees, p = divmod(int(paise), 100)
    s = str(rupees)
    if len(s) > 3:
        head, tail, groups = s[:-3], s[-3:], []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        s = ",".join(([head] if head else []) + groups) + "," + tail
    return f"₹{s}.{p:02d}"


def dur(ms: int) -> str:
    s = round(ms / 1000)
    if s >= 3600:
        return f"{s // 3600} h {s % 3600 // 60:02d} m"
    return f"{s // 60} m {s % 60:02d} s" if s >= 60 else f"{s} s"


@dataclass
class Txn:
    """One statement row."""
    event_id: int
    ref_id: int
    file: str
    locator: str
    owner: str
    owner_name: str
    dir: str
    amount: int
    ref: str | None
    cp: dict
    cp_key: str
    lower: int
    upper: int
    reliable: bool
    src: str = ""
    dst: str = ""
    balance: int | None = None  # running balance printed on the row, after it


@dataclass
class Transfer:
    src: str
    dst: str
    amount: int
    ref: str | None
    sightings: list[Txn] = field(default_factory=list)

    @property
    def lower(self):
        return min(t.lower for t in self.sightings)

    @property
    def upper(self):
        return max(t.upper for t in self.sightings)

    @property
    def reliable(self):
        return any(t.reliable for t in self.sightings)

    @property
    def best(self) -> "Txn":
        """The sighting to quote: one from a statement that reconciles, if there is one."""
        return next((t for t in self.sightings if t.reliable), self.sightings[0])


def _names_agree(a: str, b: str, min_overlap: float) -> bool:
    a, b = a.upper().strip(), b.upper().strip()
    if a.startswith(b) or b.startswith(a):
        return True
    ta, tb = set(a.split()), set(b.split())
    return bool(ta | tb) and len(ta & tb) / len(ta | tb) >= min_overlap


def load(conn, case_id: str) -> tuple[list[Txn], dict, list[dict]]:
    rows = conn.execute(
        """SELECT e.id, e.source_ref_id, e.utc_lower, e.utc_upper, e.payload_json, r.locator, s.file_name
           FROM events e JOIN source_refs r ON r.id=e.source_ref_id JOIN sources s ON s.id=r.source_id
           WHERE e.case_id=? AND e.kind='TXN' ORDER BY e.utc_lower, e.id""", (case_id,)).fetchall()
    txns = []
    for r in rows:
        p = json.loads(r["payload_json"])
        if (p.get("review") or {}).get("state") == "REJECTED":
            continue  # rejected statement row: not part of the money trail
        cp = p["counterparty"]
        key = f"{cp['bank']}:{cp['last4']}" if cp.get("kind") == "account" else f"{cp.get('kind')}:{cp.get('name')}"
        txns.append(Txn(r["id"], r["source_ref_id"], r["file_name"], r["locator"], p["owner_key"],
                        p["owner_name"], p["dir"], p["amount_paise"], p.get("ref"), cp, key,
                        r["utc_lower"], r["utc_upper"], bool(p.get("statement_reliable", True)),
                        balance=p.get("balance_paise")))

    # entities: statement owners first, then counterparties
    min_ov = thresholds()["name_match"]["min_token_overlap"]
    entities: dict[str, dict] = {}
    for t in txns:
        entities.setdefault(t.owner, {"key": t.owner, "name": t.owner_name, "statement": t.file,
                                      "kind": "account", "names_seen": {t.owner_name}})
    resolutions, conflicts = [], []
    for t in txns:
        key = t.cp_key
        if key in entities and entities[key].get("statement"):
            ent = entities[key]
            if t.cp.get("kind") == "account" and not _names_agree(t.cp["name"], ent["name"], min_ov):
                key = f"{t.cp_key}?{t.cp['name']}"  # same bank + last-4, different holder: keep apart
                conflicts.append({"txn": t, "owner": ent})
            else:
                resolutions.append({"key": key, "seen_as": t.cp.get("name"), "in": t.file,
                                    "locator": t.locator, "resolved_to": ent["name"], "via": ent["statement"]})
        ent = entities.setdefault(key, {"key": key, "name": t.cp.get("name", key), "statement": None,
                                        "kind": t.cp.get("kind", "external"), "names_seen": set()})
        ent["names_seen"].add(t.cp.get("name", key))
        t.cp_key = key
        t.src, t.dst = (t.owner, key) if t.dir == "DR" else (key, t.owner)
    for e in entities.values():
        e["names_seen"] = sorted(e["names_seen"])
    return txns, entities, [{"resolutions": resolutions, "conflicts": conflicts}]


def prune_entities(conn) -> None:
    """Drop account entities no edge uses any more (aliases first: they point at canonicals)."""
    used = "SELECT src_entity FROM edges UNION SELECT dst_entity FROM edges"
    conn.execute(f"DELETE FROM entities WHERE kind='ACCOUNT' AND canonical_id IS NOT NULL"
                 f" AND canonical_id NOT IN ({used})")
    conn.execute(f"DELETE FROM entities WHERE kind='ACCOUNT' AND canonical_id IS NULL AND id NOT IN ({used})"
                 " AND id NOT IN (SELECT canonical_id FROM entities WHERE canonical_id IS NOT NULL)")


def write_entities(conn, entities: dict, resolutions: list[dict]) -> dict[str, int]:
    """One canonical ACCOUNT entity per key; each differently-written name that was resolved to a
    statement owner is stored as an alias entity whose canonical_id points at it."""
    ids = {}
    for key in entities:
        row = conn.execute("SELECT id FROM entities WHERE kind='ACCOUNT' AND value=? AND canonical_id IS NULL",
                           (key,)).fetchone()
        ids[key] = row[0] if row else conn.execute(
            "INSERT INTO entities(kind, value) VALUES ('ACCOUNT', ?)", (key,)).lastrowid
    for r in resolutions:
        alias = f"{r['key']} as '{r['seen_as']}'"
        if not conn.execute("SELECT 1 FROM entities WHERE value=? AND canonical_id=?", (alias, ids[r["key"]])).fetchone():
            conn.execute("INSERT INTO entities(kind, value, canonical_id) VALUES ('ACCOUNT', ?, ?)",
                         (alias, ids[r["key"]]))
    return ids


def transfers(txns: list[Txn]) -> list[Transfer]:
    by_key: dict[tuple, Transfer] = {}
    out = []
    for t in txns:
        k = (t.src, t.dst, t.amount, t.ref) if t.ref else None
        if k and k in by_key:
            by_key[k].sightings.append(t)
            continue
        tr = Transfer(t.src, t.dst, t.amount, t.ref, [t])
        out.append(tr)
        if k:
            by_key[k] = tr
    return out


# ------------------------------------------------------------------ detections

def pass_through(txns: list[Txn]) -> list[dict]:
    cfg = thresholds()["pass_through"]
    win = cfg["window_s"] * 1000
    hits = []
    by_owner = defaultdict(list)
    for t in txns:
        by_owner[(t.owner, t.file)].append(t)
    for (owner, _f), ts in by_owner.items():
        for out in (t for t in ts if t.dir == "DR"):
            ins = [i for i in ts if i.dir == "CR" and i.lower <= out.lower
                   and out.upper - i.lower < win and out.amount / i.amount > cfg["min_ratio"]]
            if ins:
                i = max(ins, key=lambda x: x.lower)
                hits.append({"owner": owner, "in": i, "out": out, "ratio": out.amount / i.amount,
                             "max_gap": out.upper - i.lower, "min_gap": max(0, out.lower - i.upper)})
    return hits


def _windowed(items, window_ms, key):
    """Largest set of items whose whole span (last.upper - first.lower) fits in window_ms."""
    items = sorted(items, key=lambda x: x.lower)
    best = []
    for i, a in enumerate(items):
        group = [b for b in items[i:] if b.upper - a.lower <= window_ms]
        if len({key(b) for b in group}) > len({key(b) for b in best}):
            best = group
    return best


def fan(trs: list[Transfer], entities: dict, direction: str) -> list[dict]:
    cfg = thresholds()["fan_in" if direction == "in" else "fan_out"]
    hits = []
    for e in entities:
        if entities[e]["kind"] != "account":
            continue
        mine = [t for t in trs if (t.dst if direction == "in" else t.src) == e
                and entities.get(t.src if direction == "in" else t.dst, {}).get("kind") == "account"]
        other = (lambda t: t.src) if direction == "in" else (lambda t: t.dst)
        group = _windowed(mine, cfg["window_h"] * HOUR, other)
        n = len({other(t) for t in group})
        if n >= cfg["min_counterparties"]:
            hits.append({"entity": e, "transfers": group, "n": n, "total": sum(t.amount for t in group)})
    return hits


def structuring(trs: list[Transfer], entities: dict) -> list[dict]:
    cfg = thresholds()["structuring"]
    hi = cfg["threshold_inr"] * 100
    lo = hi * cfg["band"]
    hits = []
    for e in entities:
        for side in ("out", "in"):
            mine = [t for t in trs if (t.src if side == "out" else t.dst) == e and lo <= t.amount < hi]
            group = _windowed(mine, cfg["window_h"] * HOUR, lambda t: id(t))
            if len(group) >= cfg["min_count"]:
                hits.append({"entity": e, "side": side, "transfers": group})
    return hits


def cycles(trs: list[Transfer], entities: dict) -> list[dict]:
    cfg = thresholds()["circularity"]
    win = cfg["window_h"] * HOUR
    acct = {k for k, v in entities.items() if v["kind"] == "account"}
    out_of = defaultdict(list)
    for t in trs:
        if t.src in acct and t.dst in acct and t.src != t.dst:
            out_of[t.src].append(t)
    found: dict[frozenset, list[Transfer]] = {}

    def dfs(start, path):
        last = path[-1]
        for nxt in out_of[last.dst]:
            # time-respecting: next hop cannot be strictly before the previous one
            if nxt.upper < last.lower or nxt.upper - path[0].lower > win:
                continue
            if nxt.dst == start:
                cyc = path + [nxt]
                key = frozenset(t.src for t in cyc)
                prev = found.get(key)
                # keep the tightest (shortest-span) instance of each cycle
                if prev is None or (cyc[-1].upper - cyc[0].lower) < (prev[-1].upper - prev[0].lower):
                    found[key] = cyc
            elif len(path) < cfg["max_hops"] and nxt.dst not in {t.src for t in path}:
                dfs(start, path + [nxt])

    for s in sorted(acct):
        for t in out_of[s]:
            dfs(s, [t])
    return [{"path": c} for c in found.values()]


def scatter_gather(trs: list[Transfer], entities: dict) -> list[dict]:
    """S pays several intermediaries, and each of them then pays the same T (T != S): money split
    up and brought back together. Time-respecting at the conservative end: each forward must come
    after its receipt under every reading (fwd.lower >= recv.upper), and all within window_h of
    the first payment out of S."""
    cfg = thresholds()["scatter_gather"]
    win = cfg["window_h"] * HOUR
    acct = {k for k, v in entities.items() if v["kind"] == "account"}
    out_of = defaultdict(list)
    for t in trs:
        if t.src in acct and t.dst in acct and t.src != t.dst:
            out_of[t.src].append(t)
    hits = []
    for s in sorted(acct):
        legs: dict[str, list[tuple[Transfer, Transfer]]] = defaultdict(list)  # T -> [(S->M, M->T)]
        for a in out_of[s]:
            m = a.dst
            for b in out_of[m]:
                if b.dst in (s, m) or b.lower < a.upper or b.upper - a.lower > win:
                    continue
                if b.amount < cfg["min_forward_ratio"] * a.amount:
                    continue
                legs[b.dst].append((a, b))
        for tgt, pairs in sorted(legs.items()):
            best: dict[str, tuple[Transfer, Transfer]] = {}
            for a, b in pairs:  # one leg per intermediary: the tightest
                if a.dst not in best or (b.upper - a.lower) < (best[a.dst][1].upper - best[a.dst][0].lower):
                    best[a.dst] = (a, b)
            chosen = sorted(best.values(), key=lambda ab: ab[0].lower)
            while chosen and max(b.upper for _a, b in chosen) - chosen[0][0].lower > win:
                chosen = chosen[1:]
            if len(chosen) >= cfg["min_intermediaries"]:
                hits.append({"entity": s, "target": tgt, "legs": chosen,
                             "out": sum(a.amount for a, _ in chosen), "back": sum(b.amount for _, b in chosen)})
    return hits


def gather_scatter(trs: list[Transfer], entities: dict) -> list[dict]:
    """Money from at least min_in distinct accounts collected in one account, then sent on to at
    least min_out distinct accounts: every payment out after the first payment in under every
    reading (out.lower >= first_in.upper), all within window_h, and the outflow at least
    min_ratio of the inflow. AMLworld's gather-scatter pattern (Altman et al., NeurIPS 2023)."""
    cfg = thresholds()["gather_scatter"]
    win = cfg["window_h"] * HOUR
    acct = {k for k, v in entities.items() if v["kind"] == "account"}
    hits = []
    for e in sorted(acct):
        ins = sorted((t for t in trs if t.dst == e and t.src in acct and t.src != e), key=lambda t: t.lower)
        outs = sorted((t for t in trs if t.src == e and t.dst in acct and t.dst != e), key=lambda t: t.lower)
        best = None
        for i, first in enumerate(ins):
            gin = [t for t in ins[i:] if t.upper - first.lower <= win]
            gout = [t for t in outs if t.lower >= first.upper and t.upper - first.lower <= win]
            nin, nout = len({t.src for t in gin}), len({t.dst for t in gout})
            tin, tout = sum(t.amount for t in gin), sum(t.amount for t in gout)
            if nin >= cfg["min_in"] and nout >= cfg["min_out"] and tout >= cfg["min_ratio"] * tin:
                if best is None or nin + nout > best["n_in"] + best["n_out"]:
                    best = {"entity": e, "in": gin, "out": gout, "n_in": nin, "n_out": nout, "total_in": tin,
                            "total_out": tout}
        if best:
            hits.append(best)
    return hits


# ------------------------------------------------------------------ findings
def _store(conn, case_id, rule_id, title, detail, txns: list[Txn], basis: dict):
    txns = list({t.event_id: t for t in txns}.values())
    store.store_finding(conn, Finding(
        case_id=case_id, rule_id=rule_id, module=MODULE, title=title, status="REVIEW",
        severity="medium", detail=detail, confidence=None,
        source_ref_ids=tuple(t.ref_id for t in txns), event_ids=tuple(t.event_id for t in txns),
        basis={**basis, "analyser_version": VERSION, "thresholds": thresholds(),
               "rows": [{"file": t.file, "locator": t.locator, "reliable": t.reliable} for t in txns]}))


def _row(t: Txn) -> str:
    return f"{t.file} {t.locator}" + ("" if t.reliable else " [unreliable statement]")


def run(conn, case_id: str) -> dict:
    with conn:
        old = [r[0] for r in conn.execute("SELECT id FROM findings WHERE case_id=? AND module=?",
                                          (case_id, MODULE))]
        for fid in old:
            conn.execute("DELETE FROM finding_events WHERE finding_id=?", (fid,))
            conn.execute("DELETE FROM finding_refs WHERE finding_id=?", (fid,))
            conn.execute("DELETE FROM findings WHERE id=?", (fid,))
        conn.execute("DELETE FROM edges WHERE event_id IN (SELECT id FROM events WHERE case_id=?)", (case_id,))
        prune_entities(conn)

    txns, entities, (res,) = load(conn, case_id)
    report = {"step": "dhanjaal", "statements": len({t.file for t in txns}), "rows": len(txns),
              "entities": len(entities), "resolved": len(res["resolutions"]), "detections": {}}
    if not txns:
        return report
    with conn:
        ids = write_entities(conn, entities, res["resolutions"])
        for t in txns:
            conn.execute("INSERT INTO edges(kind, src_entity, dst_entity, event_id, weight) VALUES (?,?,?,?,?)",
                         ("TXN", ids[t.src], ids[t.dst], t.event_id, t.amount / 100))
    trs = transfers(txns)
    name = lambda k: entities[k]["name"] + f" ({k})"  # noqa: E731

    # DJ-REC-001: statements that do not reconcile
    seen = set()
    for t in txns:
        if t.reliable or t.file in seen:
            continue
        seen.add(t.file)
        brk = json.loads(conn.execute("SELECT payload_json FROM events WHERE id=?", (t.event_id,))
                         .fetchone()[0]).get("reconcile_break") or {}
        at = next((x for x in txns if x.file == t.file and x.locator == brk.get("locator")), t)
        ocr = [x for x in txns if x.file == t.file and json.loads(conn.execute(
            "SELECT payload_json FROM events WHERE id=?", (x.event_id,)).fetchone()[0]).get("ocr_fixups")]
        _store(conn, case_id, "DJ-REC-001",
               f"{t.file}: running balance does not reconcile: parse unreliable, verify manually",
               f"At {brk.get('locator')} the stated balance is {inr(brk.get('stated_paise', 0))}, but opening "
               f"balance plus credits minus debits gives {inr(brk.get('expected_paise', 0))}. "
               + ("Rows may be missing from what was read, for example a narration that wrapped onto a "
                  "second line ends the table early. " if brk.get("locator") == "closing balance" else "")
               + (f"{len(ocr)} row(s) on this statement needed O/0 or l/1 OCR fix-ups. " if ocr else "")
               + "Every money edge from this statement is drawn dashed unless another statement confirms it. "
                 "Check the amounts against the bank's original.",
               [at] + ocr, {"statement": t.file, "break": brk})
    report["detections"]["DJ-REC-001"] = len(seen)

    hits = pass_through(txns)
    for h in hits:
        i, o = h["in"], h["out"]
        _store(conn, case_id, "DJ-001", f"Rapid pass-through on {name(h['owner'])}: mule-account candidate",
               f"{inr(i.amount)} in from {i.cp.get('name')} ({_row(i)}), then {inr(o.amount)} out to "
               f"{o.cp.get('name')} ({_row(o)}): {h['ratio']:.1%} of the amount, at most {dur(h['max_gap'])} "
               f"later even at the widest reading of both timestamps (threshold "
               f"{thresholds()['pass_through']['window_s'] // 60} min, ratio > "
               f"{thresholds()['pass_through']['min_ratio']:.0%}). A pattern to verify, not proof.",
               [i, o], {"entity": h["owner"], "ratio": round(h["ratio"], 4), "max_gap_ms": h["max_gap"], "min_gap_ms": h["min_gap"]})
    report["detections"]["DJ-001"] = len(hits)

    for direction, rid in (("in", "DJ-002"), ("out", "DJ-003")):
        fh = fan(trs, entities, direction)
        for h in fh:
            parties = sorted({entities[t.src if direction == "in" else t.dst]["name"] for t in h["transfers"]})
            span = max(t.upper for t in h["transfers"]) - min(t.lower for t in h["transfers"])
            _store(conn, case_id, rid,
                   f"Fan-{direction} at {name(h['entity'])}: {h['n']} accounts within {dur(span)}",
                   f"{'Received from' if direction == 'in' else 'Paid out to'} {h['n']} distinct accounts "
                   f"({', '.join(parties)}), {inr(h['total'])} in total, all within "
                   f"{thresholds()['fan_' + direction]['window_h']} h. Rows: "
                   + "; ".join(_row(t.best) for t in h["transfers"]) + ".",
                   [s for t in h["transfers"] for s in t.sightings], {"entity": h["entity"], "n": h["n"]})
        report["detections"][rid] = len(fh)

    sh = structuring(trs, entities)
    cfg = thresholds()["structuring"]
    for h in sh:
        amts = ", ".join(inr(t.amount) for t in h["transfers"])
        _store(conn, case_id, "DJ-004",
               f"Structuring below {inr(cfg['threshold_inr'] * 100)} at {name(h['entity'])}",
               f"{len(h['transfers'])} {'outgoing' if h['side'] == 'out' else 'incoming'} transfers of {amts}: "
               f"each within {1 - cfg['band']:.0%} under {inr(cfg['threshold_inr'] * 100)}, inside "
               f"{cfg['window_h']} h. Splitting amounts just under a reporting threshold is a known "
               f"layering pattern; it can also be innocent.",
               [s for t in h["transfers"] for s in t.sightings], {"entity": h["entity"], "side": h["side"]})
    report["detections"]["DJ-004"] = len(sh)

    cy = cycles(trs, entities)
    for c in cy:
        path = c["path"]
        hops = " → ".join([entities[path[0].src]["name"]] + [entities[t.dst]["name"] for t in path])
        _store(conn, case_id, "DJ-005", f"Circular flow: {hops}",
               "Money left an account and came back to it through "
               f"{len(path) - 1} intermediar{'y' if len(path) == 2 else 'ies'}, in time order, within "
               f"{dur(path[-1].upper - path[0].lower)}: "
               + "; ".join(f"{inr(t.amount)} {entities[t.src]['name']} → {entities[t.dst]['name']} "
                           f"({_row(t.best)})" for t in path) + ".",
               [s for t in path for s in t.sightings], {"cycle": [t.src for t in path]})
    report["detections"]["DJ-005"] = len(cy)

    sg = scatter_gather(trs, entities)
    for h in sg:
        mids = [entities[a.dst]["name"] for a, _ in h["legs"]]
        span = max(b.upper for _a, b in h["legs"]) - h["legs"][0][0].lower
        _store(conn, case_id, "DJ-006",
               f"Scatter-gather: {name(h['entity'])} → {len(mids)} accounts → {name(h['target'])}",
               f"{inr(h['out'])} paid out to {len(mids)} accounts ({', '.join(mids)}), and each of them then paid "
               f"{entities[h['target']]['name']}: {inr(h['back'])} in all, within {dur(span)}. Each onward payment "
               f"comes after the payment in under every reading of the timestamps. Legs: "
               + "; ".join(f"{inr(a.amount)} ({_row(a.best)}) then {inr(b.amount)} ({_row(b.best)})"
                           for a, b in h["legs"])
               + ". Splitting money and gathering it again is a layering pattern; it can also be a shared "
                 "supplier or a family paying one bill.",
               [s for a, b in h["legs"] for t in (a, b) for s in t.sightings],
               {"entity": h["entity"], "target": h["target"], "via": [a.dst for a, _ in h["legs"]]})
    report["detections"]["DJ-006"] = len(sg)

    gs = gather_scatter(trs, entities)
    for h in gs:
        span = max(t.upper for t in h["in"] + h["out"]) - h["in"][0].lower
        _store(conn, case_id, "DJ-007",
               f"Gather-scatter at {name(h['entity'])}: {h['n_in']} accounts in, {h['n_out']} out",
               f"{inr(h['total_in'])} came in from {h['n_in']} accounts and {inr(h['total_out'])} went out to "
               f"{h['n_out']} accounts within {dur(span)}, every payment out after the first payment in. In: "
               + "; ".join(f"{inr(t.amount)} from {entities[t.src]['name']} ({_row(t.best)})" for t in h["in"])
               + ". Out: " + "; ".join(f"{inr(t.amount)} to {entities[t.dst]['name']} ({_row(t.best)})" for t in h["out"])
               + ". Collecting from many and paying many is a layering pattern; a business account does it too.",
               [s for t in h["in"] + h["out"] for s in t.sightings], {"entity": h["entity"]})
    report["detections"]["DJ-007"] = len(gs)

    for cf in res["conflicts"]:
        t, ent = cf["txn"], cf["owner"]
        _store(conn, case_id, "DJ-RES-001",
               f"Account {t.cp['bank']} ..{t.cp['last4']} not merged: names disagree",
               f"{_row(t)} names the counterparty '{t.cp['name']}', but the statement for "
               f"{t.cp['bank']} ..{t.cp['last4']} belongs to '{ent['name']}'. Kept as separate accounts; "
               "confirm the full account number with the bank.", [t], {"owner": ent["key"]})
    report["detections"]["DJ-RES-001"] = len(res["conflicts"])
    return report
