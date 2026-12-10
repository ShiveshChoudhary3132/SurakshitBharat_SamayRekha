"""A file that changed, or went missing, since it was first registered for the case is a CONFLICT,
survives re-analysis, and holds the Section 63 export until a reviewer decides."""
import shutil
from pathlib import Path

import pytest

from samay import review
from samay.db import store
from samay.ingest import ingest_folder
from samay.sakshya import export

CONTROL = Path(__file__).resolve().parents[2] / "data" / "case_CONTROL-01" / "exhibits"


@pytest.fixture
def case(tmp_path):
    d = tmp_path / "ex"
    shutil.copytree(CONTROL, d)
    c = store.connect(":memory:")
    rep = ingest_folder(c, d, case_id="I")
    assert rep.integrity == {"changed": [], "missing": [], "restored": []}
    return c, d


def _intake(c):
    return [dict(r) for r in c.execute("SELECT * FROM findings WHERE module='intake' ORDER BY id")]


def test_reingest_of_an_unchanged_folder_raises_nothing(case):
    c, d = case
    assert ingest_folder(c, d, case_id="I").integrity == {"changed": [], "missing": [], "restored": []} and _intake(c) == []


def test_format_preserving_edit_is_caught_and_cites_both_ledger_entries(case):
    c, d = case
    cdr = d / "cdr_operator_A.csv"
    cdr.write_text(cdr.read_text(encoding="utf-8").replace(",412\n", ",0\n", 1), encoding="utf-8")  # still parses
    rep = ingest_folder(c, d, case_id="I")
    assert rep.integrity["changed"] == ["cdr_operator_A.csv"]
    (f,) = _intake(c)
    assert f["rule_id"] == "CUST-002" and f["status"] == "CONFLICT"
    assert "first registered" in f["title"] and "ledger entry #" in f["detail"]
    assert c.execute("SELECT COUNT(*) FROM reviews WHERE action='INTAKE_HASH_CHANGED'").fetchone()[0] == 1
    # still flagged on the next load: it is compared with the FIRST registration, not the last one
    ingest_folder(c, d, case_id="I")
    assert [x["rule_id"] for x in _intake(c)] == ["CUST-002"]


def test_missing_file_is_caught(case):
    c, d = case
    (d / "DVR_events.log").unlink()
    assert ingest_folder(c, d, case_id="I").integrity["missing"] == ["DVR_events.log"]
    assert [x["rule_id"] for x in _intake(c)] == ["CUST-003"]


def test_finding_survives_reanalysis_and_holds_export_until_decided(case, tmp_path):
    c, d = case
    (d / "call_log.csv").write_bytes((d / "call_log.csv").read_bytes() + b"\n")
    ingest_folder(c, d, case_id="I")
    review.repropagate(c, "I")
    (f,) = _intake(c)
    with pytest.raises(export.ExportRefused, match="changed since it was first registered"):
        export.build(c, "I", tmp_path / "out", reviewer="IO")
    review.record_finding(c, f["id"], "ACCEPT", "SI Rao", "checked against seizure copy; trailing newline only")
    assert export.build(c, "I", tmp_path / "out", reviewer="IO")["name"].endswith(".zip")


def test_file_restored_after_an_edit_verifies_once_the_change_is_decided(case):
    """Edit, load, restore, load: the edited copy's registration no longer matches the file. Until a
    reviewer decides on the change it fails verification; after that it is reported as superseded."""
    from samay import custody

    c, d = case
    cdr = d / "cdr_operator_A.csv"
    original = cdr.read_bytes()
    cdr.write_text(original.decode("utf-8").replace(",412\n", ",0\n", 1), encoding="utf-8")
    ingest_folder(c, d, case_id="I")
    cdr.write_bytes(original)
    rep = ingest_folder(c, d, case_id="I")
    assert rep.integrity["restored"] == ["cdr_operator_A.csv"] and rep.integrity["changed"] == []
    v = custody.verify(c)
    assert not v.ok and [f["file_name"] for f in v.files if not f["ok"]] == ["cdr_operator_A.csv"]
    (f,) = _intake(c)
    assert f["rule_id"] == "CUST-002" and "now matches it again" in f["title"]
    review.record_finding(c, f["id"], "DISMISS", "SI Rao", "file restored from the seizure copy; edit was a test")
    v = custody.verify(c)
    assert v.ok
    (s,) = [x for x in v.files if x.get("superseded")]
    assert "dismissed by SI Rao" in s["superseded"]
    # The Section 63 draft must not say the edited copy's hash re-computes to a match: it no longer does.
    from samay.sakshya import checklist
    res = {e["source_id"]: e["results"]["S63-HASH"] for e in checklist.evaluate(c, "I")["exhibits"]
           if e["file"] == "cdr_operator_A.csv"}
    gone = res.pop(s["source_id"])
    assert gone["result"] == "CANNOT-DETERMINE" and "matches" not in gone["basis"] and "SI Rao" in gone["basis"]
    assert [r["result"] for r in res.values()] == ["PASS"]  # the original, which the file matches again
