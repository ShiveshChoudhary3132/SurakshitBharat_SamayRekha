"""Anchor-pair matching. Exact, deterministic rules only: no fuzzy or semantic matching.

An anchor is two events, on two different clocks, that record the same physical moment
(or one a known-direction delay after the other: see AnchorRule).
    measured_ms = reading(a) - reading(b) - expected delay  ≈  offset(device_a) - offset(device_b)

Every candidate is persisted (with whether it may be used), so the UI can show its working.

| rule             | links                         | matched on                              |
|------------------|-------------------------------|-----------------------------------------|
| calllog_cdr      | handset ↔ telco (trusted)     | counterparty number + duration ±2 s     |
| photo_wa_sha     | camera ↔ messaging app        | attachment SHA-256 == photo SHA-256     |
| photo_mtime_sha  | camera ↔ device filesystem    | listing SHA-256 == photo SHA-256        |
| dvr_photo_corr   | DVR ↔ camera                  | planted correlation id (synthetic set)  |
| sms_statement    | handset ↔ bank (trusted)      | amount + account last-4 + reference no. |

A pair is refused (kept, used_in_solve=0) if either side matches more than one partner.
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from dataclasses import dataclass

@dataclass(frozen=True)
class AnchorRule:
    """What one anchor of this rule measures, and how well.

    base_sigma_ms: symmetric reading error (resolution, truncation), centred.
    later_kind / lag_range_ms: when one side is *always recorded after* the shared moment
    (an SMS is delivered after the bank posts; a file is written after the shutter), its delay
    is one-sided. It is assumed uniform on lag_range_ms; the solver subtracts the midpoint, and
    the spread enters twice: per anchor (each message's delay varies) and shared across the rule
    (the typical delay on this network is itself unknown within the range). Both are stated,
    adjustable assumptions, not measurements.
    """
    base_sigma_ms: int
    basis: str
    later_kind: str | None = None
    lag_range_ms: tuple[int, int] = (0, 0)

    @property
    def lag_mean_ms(self) -> float:
        return (self.lag_range_ms[0] + self.lag_range_ms[1]) / 2

    @property
    def lag_sigma_ms(self) -> float:
        return (self.lag_range_ms[1] - self.lag_range_ms[0]) / math.sqrt(12)

    @property
    def sigma_ms(self) -> int:
        """Per-anchor (independent) σ: reading error + this message's own delay spread."""
        return round(math.hypot(self.base_sigma_ms, self.lag_sigma_ms))

    def lag_sign(self, kind_a: str, kind_b: str) -> int:
        """+1 if event a is the delayed side, -1 if b is, 0 if the rule has no one-sided delay."""
        if not self.later_kind:
            return 0
        return 1 if kind_a == self.later_kind else -1 if kind_b == self.later_kind else 0


SECOND_PAIR_MS = 408  # two stamps printed to the second: two uniform 1 s errors -> σ ≈ 0.41 s
RULES = {
    "calllog_cdr": AnchorRule(17_400, "CDR start truncated to the minute (reading centred): uniform 60 s, "
                                      "σ ≈ 17 s; both logs mark the call start"),
    "photo_wa_sha": AnchorRule(17_400, "WA prints minutes (σ 17 s); the photo is sent after it is taken: "
                                       "send delay assumed 0-120 s", "MESSAGE", (0, 120_000)),
    "photo_mtime_sha": AnchorRule(SECOND_PAIR_MS, "both stamps to the second; the file is written after "
                                                  "the shutter: write delay assumed 0-2 s", "FILE_MTIME", (0, 2_000)),
    "dvr_photo_corr": AnchorRule(2_000, "same scene; motion trigger within ~2 s of the shutter, either side"),
    "sms_statement": AnchorRule(SECOND_PAIR_MS, "both stamps to the second; the bank SMS arrives after the "
                                                "posting: delivery delay assumed 0-5 s", "SMS", (0, 5_000)),
}
DURATION_TOLERANCE_S = 2


@dataclass
class Candidate:
    rule: str
    a: dict
    b: dict
    refused: str | None = None


def _events(conn, case_id: str) -> list[dict]:
    rows = conn.execute(
        """SELECT e.id, e.kind, e.counterparty, e.payload_json, d.label AS device, r.extractor,
                  s.sha256 AS source_sha, s.file_name, s.tech_profile_json
           FROM events e JOIN source_refs r ON r.id = e.source_ref_id
           JOIN sources s ON s.id = r.source_id LEFT JOIN devices d ON d.id = e.device_id
           WHERE e.case_id = ?""", (case_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["payload"] = json.loads(d.pop("payload_json") or "{}")
        if (d["payload"].get("review") or {}).get("state") == "REJECTED":
            continue  # a reviewer rejected this event: it no longer anchors any clock
        out.append(d)
    return out


def _unique(cands: list[Candidate]) -> list[Candidate]:
    """Refuse any candidate whose a-side or b-side has more than one partner under the rule."""
    na, nb = defaultdict(int), defaultdict(int)
    for c in cands:
        na[c.a["id"]] += 1
        nb[c.b["id"]] += 1
    for c in cands:
        if na[c.a["id"]] > 1 or nb[c.b["id"]] > 1:
            c.refused = "ambiguous: more than one possible partner"
    return cands


def match_calllog_cdr(evs: list[dict]) -> list[Candidate]:
    log = [e for e in evs if e["extractor"] == "handset_calllog_csv"
           and e["payload"].get("duration_s", 0) > 0]
    cdr = [e for e in evs if e["extractor"] == "telco_cdr_csv"]
    cands = [Candidate("calllog_cdr", a, b) for a in log for b in cdr
             if a["counterparty"] and a["counterparty"] == b["payload"].get("other_party")
             and abs(a["payload"]["duration_s"] - b["payload"]["duration_s"]) <= DURATION_TOLERANCE_S]
    return _unique(cands)


def _sha_by_name(evs: list[dict]) -> dict[str, str]:
    """file name (incl. WA_media aliases) -> sha256 of the registered source."""
    m = {}
    for e in evs:
        prof = json.loads(e["tech_profile_json"] or "{}")
        for rel in [prof.get("relative_path", "")] + prof.get("aliases", []):
            if rel:
                m[rel.replace("\\", "/").rsplit("/", 1)[-1]] = e["source_sha"]
    return m


def _all_source_names(conn, case_id: str) -> dict[str, str]:
    """File name -> SHA-256 for this case's sources (another case's files are not supplied here)."""
    from samay.db.store import case_sources

    m = {}
    for s in case_sources(conn, case_id):
        prof = s["profile"]
        for rel in [prof.get("relative_path", "")] + prof.get("aliases", []):
            if rel:
                m.setdefault(rel.replace("\\", "/").rsplit("/", 1)[-1], s["sha256"])
    return m


def match_photo_wa(evs: list[dict], names: dict[str, str]) -> list[Candidate]:
    photos = defaultdict(list)
    for e in evs:
        if e["kind"] == "PHOTO":
            photos[e["source_sha"]].append(e)
    cands = []
    for m in evs:
        att = m["payload"].get("attachment") if m["extractor"] == "whatsapp_txt" else None
        sha = names.get(att) if att else None
        for p in photos.get(sha, []):
            cands.append(Candidate("photo_wa_sha", m, p))
    return _unique(cands)


def match_photo_mtime(evs: list[dict]) -> list[Candidate]:
    photos = defaultdict(list)
    for e in evs:
        if e["kind"] == "PHOTO":
            photos[e["source_sha"]].append(e)
    cands = [Candidate("photo_mtime_sha", f, p) for f in evs if f["kind"] == "FILE_MTIME"
             for p in photos.get(f["payload"].get("sha256"), [])]
    return _unique(cands)


def match_dvr_photo(evs: list[dict]) -> list[Candidate]:
    photos = defaultdict(list)
    for e in evs:
        if e["kind"] == "PHOTO" and e["payload"].get("corr"):
            photos[e["payload"]["corr"]].append(e)
    cands = [Candidate("dvr_photo_corr", d, p) for d in evs if d["kind"] == "DVR_MOTION"
             for p in photos.get(d["payload"].get("corr"), [])]
    return _unique(cands)


def match_sms_statement(evs: list[dict]) -> list[Candidate]:
    """Bank SMS on the handset <-> the statement row it confirms. Exact keys only.
    SMS forwarded into a chat are listed but refused: their time is the forward time."""
    txns = defaultdict(list)
    for e in evs:
        if e["kind"] == "TXN":
            p = e["payload"]
            txns[(p.get("amount_paise"), p.get("owner_last4"), p.get("ref"))].append(e)
    direct, forwarded = [], []
    for s in evs:
        b = s["payload"].get("bank_sms") if s["kind"] == "SMS" else None
        if not b:
            continue
        for t in txns.get((b["amount_paise"], b["last4"], b["ref"]), []):
            if s["payload"].get("forwarded"):
                forwarded.append(Candidate("sms_statement", s, t,
                                           "forwarded copy: chat time is when it was forwarded, not received"))
            else:
                direct.append(Candidate("sms_statement", s, t))
    return _unique(direct) + forwarded


def match_all(conn, case_id: str) -> dict:
    evs = _events(conn, case_id)
    names = _all_source_names(conn, case_id)
    cands = (match_calllog_cdr(evs) + match_photo_wa(evs, names) + match_photo_mtime(evs)
             + match_dvr_photo(evs) + match_sms_statement(evs))
    with conn:
        for c in cands:
            if c.a["device"] == c.b["device"]:
                c.refused = "both events on the same clock"
            rule = c.rule if not c.refused else f"{c.rule}|REFUSED:{c.refused}"
            measured = c.a["payload"]["reading_ms"] - c.b["payload"]["reading_ms"]
            conn.execute(
                "INSERT INTO anchors(event_a, event_b, match_rule, residual_ms, used_in_solve)"
                " VALUES (?,?,?,?,?)", (c.a["id"], c.b["id"], rule, measured, 0))
    by_rule = defaultdict(lambda: {"candidates": 0, "refused": 0})
    for c in cands:
        by_rule[c.rule]["candidates"] += 1
        by_rule[c.rule]["refused"] += int(bool(c.refused))
    return {"step": "anchors", "by_rule": dict(by_rule)}
