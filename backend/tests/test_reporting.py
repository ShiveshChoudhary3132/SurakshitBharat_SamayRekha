"""Wording discipline: findings are leads, never over-claimed (ENFSI 2015; UK FSR; Casey 2002)."""
from pathlib import Path

import pytest
import yaml

from samay import evaluate as ev
from samay.reporting import STRENGTH, lint, strength

ROOT = Path(__file__).resolve().parents[2]


def test_lint_catches_overclaims_and_allows_negations():
    assert lint("This proves the file was forged")
    assert lint("Structure consistent with an original file")
    assert lint("the photo is authentic")
    assert lint("A pattern to verify, not proof.") == []
    assert lint("it is not proof the scene is authentic") == []
    assert lint("cannot show the file was tampered") == []


def test_strength_is_capped_below_almost_certain():
    assert {v["scale"] for v in STRENGTH.values()} <= {"C1", "C3", "C4", None}
    assert strength("HIGH")["scale"] == "C4" and strength("nonsense")["scale"] is None


def test_rule_bank_wording():
    for f in (ROOT / "rules").glob("*.yaml"):
        for r in yaml.safe_load(f.read_text(encoding="utf-8"))["rules"]:
            assert lint(r.get("title", "")) == [] and lint(r.get("detail", "")) == [], (f.name, r["id"])


@pytest.mark.parametrize("case", ["DEMO-01", "CONTROL-01"])
def test_every_finding_produced_is_worded_as_a_lead(case):
    conn, _truth, _ = ev.load(ROOT / "data" / f"case_{case}", "W")
    bad = [(f["rule_id"], hit) for f in ev._findings(conn, "W")
           for hit in lint(f["title"]) + lint(f["detail"] or "")]
    assert bad == []
