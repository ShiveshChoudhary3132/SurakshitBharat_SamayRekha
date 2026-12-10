"""PAT-CROSS-CASE: identifiers shared with another case in the same database."""
import pytest
from pattern_kit import Kit

from samay.patterns import common


def two_cases(k: Kit):
    k.add("CALL", "2026-11-01 10:00", "5550000777", "5550000009", file="cdr_a.csv", device="telco_A")
    k.add("TXN", "2026-11-01 11:00", "CUBK:1111", "NGCB:2222", file="stmt_a.pdf", device="bank_CUBK",
          dir="DR", owner_key="CUBK:1111")
    k.add("CALL", "2026-11-01 12:00", "5550000123", "5550000009", file="cdr_a.csv", device="telco_A")
    other = Kit.__new__(Kit)
    other.__dict__.update(k.__dict__, case="Q", rows={}, sources={})
    other.add("CALL", "2026-10-01 10:00", "5550000777", "5550000444", file="cdr_b.csv", device="telco_A")
    other.add("TXN", "2026-10-01 11:00", "PLMB:9999", "NGCB:2222", file="stmt_b.pdf", device="bank_PLMB",
              dir="DR", owner_key="PLMB:9999")


def test_a_number_and_an_account_in_another_case_are_reported():
    k = Kit()
    two_cases(k)
    fs = k.run("PAT-CROSS-CASE")
    assert len(fs) == 1
    f = fs[0]
    assert f["title"] == "Also in case Q: 1 account; 1 phone number"
    assert k.cited(f["id"]) == {("cdr_a.csv", "row:1"), ("stmt_a.pdf", "row:1")}  # only this case's rows


def test_nothing_shared_nothing_reported():
    k = Kit()
    k.add("CALL", "2026-11-01 10:00", "5550000777", "5550000009", file="cdr_a.csv", device="telco_A")
    assert k.run("PAT-CROSS-CASE") == []


def test_can_be_switched_off(monkeypatch):
    k = Kit()
    two_cases(k)
    t = dict(common.thresholds())
    t["cross_case"] = {"enabled": False}
    monkeypatch.setattr(common, "thresholds", lambda: t)
    from samay.patterns import crosscase
    monkeypatch.setattr(crosscase, "thresholds", lambda: t)
    assert k.run("PAT-CROSS-CASE") == []
