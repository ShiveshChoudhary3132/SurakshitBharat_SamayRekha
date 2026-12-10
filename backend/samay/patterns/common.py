"""Shared base for the pattern rules: events, duplicates collapsed, identities linked, findings.

Duplicates: two records of one moment (an anchor pair, e.g. the phone's call log row and the
operator's record of the same call) are one occurrence. The narrower-timed one is kept and the
other's source row is cited with it.

Identities: one person shows up as a phone number, a chat name, a bank account and "handset owner".
They are linked only on stated, checkable grounds, each kept as a reason:
  * an anchor pair of two communications sharing one party: the other two parties are one;
  * an SMS matched to a bank statement row: the phone's owner holds that account;
  * a chat name equal (letters only, case ignored) to an account holder's printed name;
  * "<device> owner" written by a reader is the owner of that device.
Nothing else is merged: no fuzzy names, no guesses.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import yaml

from samay.db import store
from samay.model import Finding

MODULE = "patterns"
VERSION = "0.1.0"
MIN = 60_000
HOUR = 3_600_000
DAY = 86_400_000
# Anchor rules whose two records are one act seen twice (a call in the phone's log and the operator's
# records; a payment in the bank's SMS and its statement). The other anchor rules link two different
# acts (taking a photo, then sending it) and both stay.
COLLAPSE = ("calllog_cdr", "sms_statement")


@lru_cache(maxsize=1)
def thresholds() -> dict:
    return yaml.safe_load(Path(__file__).with_name("thresholds.yaml").read_text(encoding="utf-8"))


def tz() -> timezone:
    return timezone(timedelta(minutes=thresholds()["local_utc_offset_min"]))


def tz_name() -> str:
    m = thresholds()["local_utc_offset_min"]
    return f"UTC{'+' if m >= 0 else '-'}{abs(m) // 60:02d}:{abs(m) % 60:02d}"


def local(ms: float) -> datetime:
    return datetime.fromtimestamp(ms / 1000, tz())


def hhmm(ms: float) -> str:
    return local(ms).strftime("%H:%M")


def when(ms: float) -> str:
    return local(ms).strftime("%d %b %H:%M")


def day_of(ms: float) -> str:
    return local(ms).strftime("%Y-%m-%d")


def minute_of_day(ms: float) -> float:
    d = local(ms)
    return d.hour * 60 + d.minute + d.second / 60


@dataclass
class PEvent:
    id: int
    ref: int
    kind: str
    lower: int
    upper: int
    device: str | None
    file: str
    locator: str
    actor: str | None          # identity ids (after linking), not the raw labels
    other: str | None
    raw_actor: str | None
    raw_other: str | None
    text: str
    payload: dict
    also: list[int] = field(default_factory=list)  # source rows of collapsed duplicates
    twins: set[int] = field(default_factory=set)   # events an anchor ties to this one (one act's two sides)

    @property
    def mid(self) -> float:
        return (self.lower + self.upper) / 2

    @property
    def width(self) -> int:
        return self.upper - self.lower

    @property
    def refs(self) -> list[int]:
        return [self.ref, *self.also]

    def where(self) -> str:
        return f"{self.file} {self.locator}"


class Identities:
    """Union-find over party labels, with the reason for every link."""

    def __init__(self):
        self.parent: dict[str, str] = {}
        self.links: list[dict] = []
        self.names: dict[str, str] = {}   # label -> a readable name for it, if known

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def link(self, a: str | None, b: str | None, why: str) -> None:
        if not a or not b:
            return
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)
            self.links.append({"a": a, "b": b, "reason": why})

    def members(self, x: str) -> list[str]:
        r = self.find(x)
        return sorted(k for k in self.parent if self.find(k) == r)

    def label(self, x: str | None) -> str:
        """A readable label for an identity: a person's name if one is known, plus its other ids."""
        if x is None:
            return "unknown"
        ms = [m for m in self.members(x) if not m.startswith("owner:")]
        named = [self.names[m] for m in ms if m in self.names] + [m for m in ms if re.search(r"[a-z]", m)
                                                                   and " owner" not in m and ":" not in m]
        head = named[0] if named else (ms[0] if ms else x)
        rest = [m for m in ms if m != head and m.lower() != head.lower()]
        return head + (f" ({', '.join(rest)})" if rest else "")

    def why(self, ids) -> list[dict]:
        roots = {self.find(i) for i in ids if i}
        return [l for l in self.links if self.find(l["a"]) in roots]


def _norm_name(s: str | None) -> str:
    return re.sub(r"[^a-z]", "", (s or "").lower())


def load(conn, case_id: str) -> tuple[list[PEvent], Identities]:
    rows = conn.execute(
        """SELECT e.id, e.kind, e.utc_lower, e.utc_upper, e.actor, e.counterparty, e.payload_json,
                  e.source_ref_id, d.label AS device, r.locator, s.file_name
           FROM events e LEFT JOIN devices d ON d.id = e.device_id
           JOIN source_refs r ON r.id = e.source_ref_id JOIN sources s ON s.id = r.source_id
           WHERE e.case_id = ? ORDER BY e.utc_lower, e.id""", (case_id,)).fetchall()
    ids = Identities()
    by_id = {}
    for r in rows:
        p = json.loads(r["payload_json"] or "{}")
        if (p.get("review") or {}).get("state") == "REJECTED":
            continue  # a reviewer rejected this record: it takes no part in patterns
        text = p.get("text") or ""
        if isinstance(text, list):
            text = "\n".join(text)
        ev = PEvent(r["id"], r["source_ref_id"], r["kind"], r["utc_lower"], r["utc_upper"], r["device"],
                    r["file_name"], r["locator"], r["actor"], r["counterparty"], r["actor"], r["counterparty"],
                    text, p)
        by_id[ev.id] = ev
        for lab in (ev.raw_actor, ev.raw_other):
            if lab:
                ids.find(lab)
        m = re.fullmatch(r"(\w+) owner", r["actor"] or "")
        if m and r["device"] == m.group(1):
            ids.link(r["actor"], f"owner:{r['device']}", f"'{r['actor']}' is how the reader names the {r['device']}'s owner")
        if r["kind"] == "TXN":
            ok, on = p.get("owner_key"), p.get("owner_name")
            if ok and on:
                ids.names.setdefault(ok, on.title())
            cp = p.get("counterparty") or {}
            if r["counterparty"] and cp.get("name"):
                ids.names.setdefault(r["counterparty"], cp["name"].title())

    # duplicates and identity links from anchor pairs
    for a in conn.execute("""SELECT a.event_a, a.event_b, a.match_rule FROM anchors a JOIN events e ON e.id = a.event_a
                             WHERE e.case_id = ? AND a.match_rule NOT LIKE '%REFUSED%'""", (case_id,)):
        ea, eb = by_id.get(a["event_a"]), by_id.get(a["event_b"])
        if not ea or not eb:
            continue
        rule = a["match_rule"]
        pa, pb = {ea.raw_actor, ea.raw_other} - {None}, {eb.raw_actor, eb.raw_other} - {None}
        if ea.kind == eb.kind == "CALL" and len(pa) == 2 and len(pb) == 2 and len(pa & pb) == 1:
            ids.link(next(iter(pa - pb)), next(iter(pb - pa)),
                     f"the same call in {ea.file} {ea.locator} and {eb.file} {eb.locator} ({rule})")
        sms, txn = (ea, eb) if ea.kind == "SMS" else (eb, ea)
        if sms.kind == "SMS" and txn.kind == "TXN" and sms.device and txn.payload.get("owner_key"):
            ids.link(f"owner:{sms.device}", txn.payload["owner_key"],
                     f"bank SMS {sms.file} {sms.locator} on the {sms.device} matches statement row "
                     f"{txn.file} {txn.locator} of account {txn.payload['owner_key']}")
        ea.twins.add(eb.id)
        eb.twins.add(ea.id)
        if rule in COLLAPSE:  # one act, recorded twice: keep one
            keep, drop = sorted((ea, eb), key=lambda e: (e.kind != "TXN", e.width, e.id))
            if drop.id in by_id and keep.id in by_id:
                keep.also += drop.refs
                del by_id[drop.id]

    # a chat name equal to an account holder's printed name
    holders = {}
    for e in by_id.values():
        if e.kind == "TXN" and e.payload.get("owner_name"):
            holders.setdefault(_norm_name(e.payload["owner_name"]), (e.payload["owner_key"], e))
    for e in by_id.values():
        if e.kind == "MESSAGE":
            for lab in (e.raw_actor, e.raw_other):
                h = holders.get(_norm_name(lab))
                if lab and h:
                    ids.link(lab, h[0], f"chat name '{lab}' is the printed holder name of {h[0]} ({h[1].file})")

    evs = sorted(by_id.values(), key=lambda e: (e.lower, e.id))
    for e in evs:
        e.actor = ids.find(e.raw_actor) if e.raw_actor else None
        e.other = ids.find(e.raw_other) if e.raw_other else None
    return evs, ids


RULES: list = []  # every pattern rule, in the order they run


def register_rule(fn):
    RULES.append((fn.__name__, fn))
    return fn


def store_pattern(conn, case_id: str, rule_id: str, title: str, detail: str, events: list[PEvent],
                  basis: dict, ids: Identities | None = None, severity: str = "medium") -> int:
    refs = tuple(dict.fromkeys(r for e in events for r in e.refs))
    b = {**basis, "rows": [{"file": e.file, "locator": e.locator} for e in events]}
    if ids is not None:
        links = ids.why([x for e in events for x in (e.actor, e.other)])
        if links:
            b["identity_links"] = links
    return store.store_finding(conn, Finding(
        case_id=case_id, rule_id=rule_id, module=MODULE, title=title, status="REVIEW", severity=severity,
        detail=detail, source_ref_ids=refs, event_ids=tuple(dict.fromkeys(e.id for e in events)), basis=b))


def comms(e: PEvent) -> bool:
    return e.kind in ("CALL", "MESSAGE", "SMS")


def party_key(e: PEvent) -> tuple:
    """Who the record is between, as linked identities; order does not matter."""
    return tuple(sorted(x for x in (e.actor, e.other) if x))


def timed(e: PEvent) -> bool:
    return e.width <= thresholds()["max_event_width_min"] * MIN
