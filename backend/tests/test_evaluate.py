"""`make eval`: each metric's rule, plus regression thresholds on the synthetic cases."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from samay import evaluate as ev
from samay.db import store
from samay.ingest import ingest_folder

ROOT = Path(__file__).resolve().parents[2]
GEN = ROOT / "data" / "gen" / "generate_case.py"


@pytest.fixture(scope="module")
def result():
    return ev.run()


def _e(true, lo, hi, raw=None, file="x.txt", row=1):
    return {"kind": "MESSAGE", "file_name": file, "row": row, "locator": f"row:{row}", "utc_lower": lo,
            "utc_upper": hi, "payload": {"parsed": {"reading_ms": raw if raw is not None else (lo + hi) // 2}}}


# ------------------------------------------------------------------ metric rules (small hand-built inputs)
def test_ordering_counts_ties_out_and_scores_committed_order():
    evs = [_e(0, 0, 0, row=1), _e(10_000, 9_000, 11_000, row=2), _e(10_500, 10_400, 10_600, row=3),
           _e(20_000, 25_000, 26_000, raw=5_000, row=4)]
    tt = {("x.txt", i): t for i, t in zip((1, 2, 3, 4), (0, 10_000, 10_500, 20_000))}
    od = ev.ordering(evs, tt)
    assert od["pairs"] == 5  # 2<->3 are 500 ms apart: a tie, not scored
    assert od["decided_correct_pct"] == 100.0
    assert od["truth_inside_interval"] == 3  # row 4's interval misses its true time
    assert od["raw_order_pct"] < 100.0  # row 4 read raw sits before rows 2 and 3


def test_wrong_anchor_pairs_are_not_genuine():
    truth = {"anchors": {"calllog_cdr": [{"call_log_row": 2, "cdr_row": 2, "ambiguous": False}],
                         "sms_statement": []}}
    a = {"rule": "calllog_cdr", "sides": {"call_log.csv": {"row": 2}, "cdr_operator_A.csv": {"row": 3}}}
    assert ev._genuine(a, truth) is False
    a["sides"]["cdr_operator_A.csv"]["row"] = 2
    assert ev._genuine(a, truth) is True
    fwd = {"rule": "sms_statement", "sides": {"WA_chat_export.txt": {"row": 14},
                                              "statement_victim.pdf": {"loc": "page:1/table:1/row:1"}}}
    assert ev._genuine(fwd, truth) is False  # a forwarded copy is never a receive-time anchor


def test_conflict_must_cite_the_planted_rows():
    truth = {"planted_conflicts": [{"rule_id": "CAUS-001", "exhibit": "w.txt", "message_row": 5, "reply_row": 6}],
             "pramaan": {}}
    hit = {"rule_id": "CAUS-001", "status": "CONFLICT", "module": "rules", "basis": {}, "title": "t",
           "refs": {("w.txt", "row:5"), ("w.txt", "row:6")}}
    wrong_rows = dict(hit, refs={("w.txt", "row:7"), ("w.txt", "row:8")})
    assert ev.conflicts([hit], truth)["precision_pct"] == 100.0
    c = ev.conflicts([wrong_rows], truth)
    assert c["precision_pct"] == 0.0 and c["recall_pct"] == 0.0 and c["missed"] == ["CAUS-001"]


def test_broken_locator_drops_traceability_below_100():
    c = store.connect(":memory:")
    ingest_folder(c, ROOT / "data" / "case_DEMO-01" / "exhibits", case_id="T")
    assert ev.traceability(c, "T")["coverage_pct"] == 100.0
    rid = c.execute("SELECT source_ref_id FROM events LIMIT 1").fetchone()[0]
    c.execute("UPDATE source_refs SET locator='row:99999' WHERE id=?", (rid,))
    tr = ev.traceability(c, "T")
    assert tr["coverage_pct"] < 100.0 and tr["events_ok"] == tr["events"] - 1


def test_false_alarm_metric_is_not_trivially_zero():
    """The same counter that reads 0 on the control case must fire on the case with planted defects."""
    conn, truth, _ = ev.load(ev.DEMO, "D")
    fa = ev.false_alarms(conn, "D", truth)
    assert fa["alarms"] >= 2 and fa["exhibits_flagged"] >= 2


# ------------------------------------------------------------------ the control case
def test_control_case_has_no_planted_defects_and_demo_is_unchanged(tmp_path):
    t = json.loads((ev.CONTROL / "ground_truth.json").read_text(encoding="utf-8"))
    assert t["control"] is True and t["planted_conflicts"] == []
    assert t["dhanjaal"]["unreliable_statements"] == [] and t["dhanjaal"]["reconcile_break"] is None
    assert "Anomalous" not in {v["expected"] for v in t["pramaan"].values()}
    subprocess.run([sys.executable, str(GEN), "--control", str(tmp_path / "c")], check=True, capture_output=True)

    def digest(d):
        return {p.relative_to(d).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(d.rglob("*")) if p.is_file()}
    assert digest(tmp_path / "c" / "exhibits") == digest(ev.CONTROL / "exhibits")  # deterministic
    demo = digest(ev.DEMO / "exhibits")
    assert demo != digest(ev.CONTROL / "exhibits")
    subprocess.run([sys.executable, str(GEN), str(tmp_path / "d")], check=True, capture_output=True)
    assert digest(tmp_path / "d" / "exhibits") == demo  # control mode leaves the demo case byte-identical


# ------------------------------------------------------------------ regression thresholds on the full run
def test_traceability_is_100_percent_on_both_cases(result):
    assert result["traceability"]["coverage_pct"] == 100.0
    assert result["control_traceability"]["coverage_pct"] == 100.0


def test_clean_control_raises_no_alarms(result):
    fa = result["false_alarm"]
    assert fa["alarms"] == 0 and fa["rate_pct"] == 0.0


def test_anchor_precision_and_abstention(result):
    assert result["anchors"]["precision_pct"] == 100.0
    ab = result["abstention"]
    assert ab["precision_pct"] == 100.0 and ab["ambiguous_accepted"] == 0 and ab["recall_pct"] == 100.0


def test_conflicts_and_modules(result):
    assert result["conflicts"]["recall_pct"] == 100.0 and result["conflicts"]["precision_pct"] == 100.0
    assert all(m["precision_pct"] == 100.0 for m in result["modules"].values() if m["scored"])
    # pattern leads have no planted ground truth: counted, never scored
    assert result["modules"]["patterns"]["scored"] == 0 and result["modules"]["patterns"]["CONFLICT"] == 0


def test_clock_skew_error_is_small(result):
    assert result["skew"]["mae_s"] < 5
    assert all(d["abs_err_s"] < 5 for d in result["skew"]["devices"])


def test_committed_order_is_wrong_only_where_a_line_was_planted_wrong(result):
    """The tool may only commit to a wrong order when the file itself states a wrong time
    (the planted reordered reply), and then CAUS-001 flags it."""
    od = result["ordering"]
    assert od["decided_wrong"] and len(od["decided_wrong"]) == od["decided_wrong_planted"]
    assert od["corrected_order_pct"] >= od["raw_order_pct"]


def test_report_is_readable_and_has_every_metric(result):
    text = ev.report(result, color=False)
    for h in ("Event ordering", "Clock-skew", "Anchor pairs", "Conflicts", "False alarms",
              "Abstention", "Traceability coverage", "Findings per module", "Clock-fault scenarios"):
        assert h in text
    assert "\033[" not in text


def test_cli_exit_code_and_json(tmp_path):
    out = tmp_path / "r.json"
    run = subprocess.run([sys.executable, "-m", "samay.evaluate", "--no-color", "--json", str(out)],
                         cwd=ROOT / "backend", capture_output=True, text=True, encoding="utf-8")
    assert run.returncode == 0, run.stderr
    assert json.loads(out.read_text(encoding="utf-8"))["traceability"]["coverage_pct"] == 100.0


def test_true_time_is_inside_every_interval_except_planted_lines(result):
    """Each interval must contain the true time, unless the file itself prints a wrong time on purpose."""
    od = result["ordering"]
    assert all(planted for _n, _w, planted in od["miss_summary"].values()), od["miss_summary"]
    assert all(d["within_2sigma"] for d in result["skew"]["devices"])
