"""PAT-CROSS-CASE: identifiers in this case that also appear in another case of the same database.

Compared: phone numbers (8+ digits) on calls and messages, bank accounts (bank code + last 4) on
statement rows, IMEIs read from the seizure memo, and exhibit files by SHA-256. One finding per
other case, citing this case's rows that carry the shared identifiers; the other case is named, not
quoted. Each uploaded case lives in its own database, so uploads are never compared with each
other: this only links cases kept in one installation (switch off with cross_case.enabled).

A case read before the other existed does not know about it until it is read again.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict

from samay.patterns.common import register_rule, store_pattern, thresholds

PHONE = re.compile(r"^\+?\d{8,15}$")
IMEI = re.compile(r"IMEI\s*\d?\s*[:\-]?\s*([\d०-९ ]{15,21})")
DEVANAGARI = str.maketrans("०१२३४५६७८९", "0123456789")


def _imeis(text: str) -> list[str]:
    out = []
    for m in IMEI.finditer(text or ""):
        d = re.sub(r"\D", "", m.group(1).translate(DEVANAGARI))
        if len(d) >= 15:
            out.append(d[:15])
    return out


def identifiers(kind, actor, other, payload, sha) -> set[tuple[str, str]]:
    out = {("file", sha)}
    if kind in ("CALL", "MESSAGE", "SMS"):
        out |= {("phone number", x.lstrip("+")) for x in (actor, other) if x and PHONE.match(x)}
    if kind == "TXN":
        out |= {("account", x) for x in (actor, other) if x and re.fullmatch(r"[A-Z]{3,5}:\d{4}", x)}
    if kind == "SEIZURE":
        out |= {("IMEI", d) for d in _imeis(payload.get("text", ""))}
    return out


def _rows(conn, where: str, arg):
    return conn.execute(
        f"""SELECT e.id, e.case_id, e.kind, e.actor, e.counterparty, e.payload_json, s.sha256
            FROM events e JOIN source_refs r ON r.id = e.source_ref_id JOIN sources s ON s.id = r.source_id
            WHERE {where}""", (arg,)).fetchall()


@register_rule
def cross_case(conn, case_id, events, ids) -> int:
    if not thresholds()["cross_case"].get("enabled"):
        return 0
    mine = defaultdict(set)  # identifier -> event ids in this case
    for r in _rows(conn, "e.case_id = ?", case_id):
        for ident in identifiers(r["kind"], r["actor"], r["counterparty"], json.loads(r["payload_json"] or "{}"), r["sha256"]):
            mine[ident].add(r["id"])
    if not mine:
        return 0
    elsewhere = defaultdict(set)  # other case -> shared identifiers
    for r in _rows(conn, "e.case_id != ?", case_id):
        for ident in identifiers(r["kind"], r["actor"], r["counterparty"], json.loads(r["payload_json"] or "{}"), r["sha256"]):
            if ident in mine:
                elsewhere[r["case_id"]].add(ident)
    by_id = {e.id: e for e in events}
    for e in events:  # a collapsed duplicate's row is cited through the record kept for it
        for t in e.twins:
            by_id.setdefault(t, e)
    n = 0
    for other, shared in sorted(elsewhere.items()):
        cited = {by_id[i].id: by_id[i] for ident in shared for i in mine[ident] if i in by_id}
        if not cited:
            continue
        kinds = defaultdict(list)
        for k, v in sorted(shared):
            kinds[k].append(v)
        summary = "; ".join(f"{len(v)} {k}{'s' if len(v) > 1 else ''}" for k, v in kinds.items())
        listed = "; ".join(f"{k}: " + ", ".join((x[:12] + "…") if k == "file" else x for x in v[:6])
                           + (" …" if len(v) > 6 else "") for k, v in kinds.items())
        store_pattern(
            conn, case_id, "PAT-CROSS-CASE",
            f"Also in case {other}: {summary}",
            (f"These identifiers in this case also appear in case {other}, kept in the same database: {listed}. "
             f"The same number, account, phone or file in two cases can mean one suspect, one mule account or one "
             f"device behind both; it can also be a shared bank, a common contact, or the same exhibit filed twice."),
            sorted(cited.values(), key=lambda e: e.lower),
            {"other_case": other, "shared": {k: v for k, v in kinds.items()}}, ids, severity="high")
        n += 1
    return n
