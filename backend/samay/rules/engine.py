"""Conflict rule bank: declarative YAML rule files, deterministic check primitives.

Each file in <repo>/rules/*.yaml is one rule family:

    family: causality
    rules:
      - id: CAUS-001
        check: reply_before_message        # a primitive in samay.rules.checks
        params: {extractors: [whatsapp_txt]}
        status: CONFLICT                   # HIGH | REVIEW | INSUFFICIENT_DATA | CONFLICT
        severity: high
        confidence: 0.95
        title: "Reply timestamped before the message it answers"
        detail: "Line {b_loc} ({b_raw}) answers line {a_loc} ({a_raw}) but ..."

The YAML decides *what* is checked, with which thresholds and wording; the Python
primitives only know *how* to test one pattern. Every finding carries its rule_id and cites
the source rows of every event it relies on. Delete a YAML file to drop that family.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from samay.db import store
from samay.model import FINDING_STATUSES, Finding

RULES_DIR = Path(os.environ.get("SR_RULES_DIR", Path(__file__).resolve().parents[3] / "rules"))
MODULE = "rules"


@dataclass
class Hit:
    event_ids: tuple[int, ...]
    basis: dict = field(default_factory=dict)
    extra_ref_ids: tuple[int, ...] = ()


def load_rules(rules_dir: Path = RULES_DIR) -> list[dict]:
    from samay.rules.checks import CHECKS

    rules = []
    for path in sorted(Path(rules_dir).glob("*.yaml")):
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        family = doc.get("family", path.stem)
        for r in doc.get("rules", []):
            missing = {"id", "check", "status", "title"} - r.keys()
            if missing:
                raise ValueError(f"{path.name}: rule missing {sorted(missing)}")
            if r["check"] not in CHECKS:
                raise ValueError(f"{path.name}:{r['id']}: unknown check {r['check']!r}")
            if r["status"] not in FINDING_STATUSES:
                raise ValueError(f"{path.name}:{r['id']}: bad status {r['status']!r}")
            rules.append({**r, "family": family, "file": path.name, "params": r.get("params") or {}})
    ids = [r["id"] for r in rules]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate rule ids in rule bank")
    return rules


def _refs_for(conn, event_ids) -> tuple[int, ...]:
    if not event_ids:
        return ()
    q = ",".join("?" * len(event_ids))
    return tuple(r[0] for r in conn.execute(
        f"SELECT DISTINCT source_ref_id FROM events WHERE id IN ({q})", tuple(event_ids)))


class _SafeDict(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def run(conn, case_id: str, rules_dir: Path = RULES_DIR) -> dict:
    from samay.rules.checks import CHECKS

    with conn:
        conn.execute("DELETE FROM finding_events WHERE finding_id IN (SELECT id FROM findings"
                     " WHERE case_id=? AND module=?)", (case_id, MODULE))
        conn.execute("DELETE FROM finding_refs WHERE finding_id IN (SELECT id FROM findings"
                     " WHERE case_id=? AND module=?)", (case_id, MODULE))
        conn.execute("DELETE FROM findings WHERE case_id=? AND module=?", (case_id, MODULE))

    report = {"step": "rules", "rules": {}, "skipped": {}}
    for rule in load_rules(rules_dir):
        outcome = CHECKS[rule["check"]](conn, case_id, rule["params"])
        if isinstance(outcome, str):  # a check may decline to run, saying why
            report["skipped"][rule["id"]] = outcome
            continue
        n = 0
        for hit in outcome:
            refs = tuple(dict.fromkeys(_refs_for(conn, hit.event_ids) + hit.extra_ref_ids))
            fmt = _SafeDict({**rule["params"], **hit.basis})
            store.store_finding(conn, Finding(
                case_id=case_id, rule_id=rule["id"], module=MODULE,
                title=rule["title"].format_map(fmt), status=rule["status"],
                severity=rule.get("severity"), confidence=rule.get("confidence"),
                detail=(rule.get("detail") or "").format_map(fmt).strip() or None,
                source_ref_ids=refs, event_ids=tuple(hit.event_ids),
                basis={"family": rule["family"], "rule_file": rule["file"], "check": rule["check"],
                       "params": rule["params"], **hit.basis}))
            n += 1
        report["rules"][rule["id"]] = n
    return report
