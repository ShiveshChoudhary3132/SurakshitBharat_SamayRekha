"""Post-parse analysis steps, run in order after adapters. Remove a line to drop a module."""
from __future__ import annotations

from samay import review
from samay.clock import anchors, skew
from samay.dhanjaal import run as dhanjaal
from samay.patterns import run as patterns
from samay.pramaan import run as pramaan
from samay.rules import engine as rule_bank
from samay.seizure import memo as seizure_memo

STEPS = [
    review.apply_decisions,  # ledger decisions: time-zone corrections, rejections
    anchors.match_all,
    skew.solve,
    skew.apply,
    dhanjaal.run,
    rule_bank.run,
    patterns.run,  # routines, breaks, sequences, network, wording, other cases
    pramaan.run,
    seizure_memo.run,  # IMEI check digit on the seizure memo
]


def run(conn, case_id: str) -> list[dict]:
    return [step(conn, case_id) for step in STEPS]
