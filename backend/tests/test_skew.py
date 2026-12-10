import json
from pathlib import Path

import pytest

from samay.db import store
from samay.ingest import ingest_folder

ROOT = Path(__file__).resolve().parents[2]
EXHIBITS = ROOT / "data" / "case_DEMO-01" / "exhibits"
TRUTH = json.loads((ROOT / "data" / "case_DEMO-01" / "ground_truth.json").read_text(encoding="utf-8"))
TOLERANCE_MS = 10_000


@pytest.fixture(scope="module")
def conn():
    c = store.connect(":memory:")
    ingest_folder(c, EXHIBITS, case_id="T")
    return c


def dev(conn, label):
    return dict(conn.execute("SELECT * FROM devices WHERE label=?", (label,)).fetchone())


@pytest.mark.parametrize("label", ["handset", "dvr", "camera"])
def test_planted_offsets_recovered(conn, label):
    d = dev(conn, label)
    truth = TRUTH["devices"][label]["true_offset_ms"]
    assert d["clock_offset_ms"] is not None
    assert abs(d["clock_offset_ms"] - truth) < TOLERANCE_MS
    assert d["anchor_count"] >= 4
    # truth lies within the reported 3-sigma band
    assert abs(d["clock_offset_ms"] - truth) <= 3 * d["clock_sigma_ms"]


def test_telco_is_reference(conn):
    d = dev(conn, "telco_A")
    assert d["clock_offset_ms"] == 0 and d["method"].startswith("REFERENCE")


def test_ambiguous_duration_pairs_refused(conn):
    refused = conn.execute("SELECT count(*) FROM anchors WHERE match_rule LIKE"
                           " 'calllog_cdr|REFUSED%' AND used_in_solve = 0").fetchone()[0]
    assert refused == 4


def test_used_calllog_anchors_are_genuine(conn):
    genuine = {(p["call_log_row"], p["cdr_row"]) for p in TRUTH["anchors"]["calllog_cdr"]}
    rows = conn.execute(
        """SELECT ra.locator la, rb.locator lb FROM anchors a
           JOIN events ea ON ea.id=a.event_a JOIN events eb ON eb.id=a.event_b
           JOIN source_refs ra ON ra.id=ea.source_ref_id JOIN source_refs rb ON rb.id=eb.source_ref_id
           WHERE a.match_rule='calllog_cdr' AND a.used_in_solve=1""").fetchall()
    assert rows
    for r in rows:
        assert (int(r["la"][4:]), int(r["lb"][4:])) in genuine


def test_insufficient_anchors_reports_unknown_not_zero(tmp_path):
    """DVR log alone: no anchors -> offset NULL, INSUFFICIENT_DATA finding, widened events."""
    (tmp_path / "DVR_events.log").write_bytes((EXHIBITS / "DVR_events.log").read_bytes())
    c = store.connect(":memory:")
    ingest_folder(c, tmp_path, case_id="X")
    d = dev(c, "dvr")
    assert d["clock_offset_ms"] is None and d["method"].startswith("INSUFFICIENT_DATA")
    f = c.execute("SELECT * FROM findings WHERE rule_id='clock.insufficient_anchors'").fetchone()
    assert f and f["status"] == "INSUFFICIENT_DATA"
    assert c.execute("SELECT count(*) FROM finding_refs WHERE finding_id=?", (f["id"],)).fetchone()[0] > 0
    ops = {r[0] for r in c.execute("SELECT op FROM transforms")}
    assert ops == {"SKEW_UNKNOWN_WIDEN"}


def test_corrected_events_contain_true_time(conn):
    """After correction, the true time of each planted DVR/WA event lies inside its interval."""
    from datetime import datetime
    by_loc = {}
    for r in conn.execute("""SELECT s.file_name, r.locator, e.utc_lower, e.utc_upper FROM events e
                             JOIN source_refs r ON r.id=e.source_ref_id JOIN sources s ON s.id=r.source_id"""):
        by_loc[(r["file_name"], r["locator"].split(":")[1].split("-")[0])] = (r["utc_lower"], r["utc_upper"])
    checked = 0
    for t in TRUTH["events"]:
        if t["exhibit"] not in ("DVR_events.log",) or "row" not in t:
            continue
        lo, hi = by_loc[(t["exhibit"], str(t["row"]))]
        true = int(datetime.fromisoformat(t["true_ist"]).timestamp() * 1000)
        assert lo <= true <= hi, (t, lo, hi)
        checked += 1
    assert checked > 20


# ------------------------------------------------------------------ one-sided delays (SMS, file write, WA send)
def _anchor(i, measured, rule="sms_statement", sign=1):
    from samay.clock.anchors import RULES
    r = RULES[rule]
    return {"id": i, "match_rule": rule, "dev_a": "handset", "dev_b": "bank", "measured": measured,
            "sigma": r.sigma_ms, "lag_sign": sign, "shared_sigma": r.lag_sigma_ms if sign else 0.0}


def test_rule_delay_direction_and_size():
    from samay.clock.anchors import RULES
    sms = RULES["sms_statement"]
    assert sms.lag_sign("SMS", "TXN") == 1 and sms.lag_sign("TXN", "SMS") == -1
    assert sms.lag_mean_ms == 2500 and sms.sigma_ms > sms.base_sigma_ms
    assert RULES["calllog_cdr"].lag_sign("CALL", "CALL") == 0  # no one-sided delay: centred as before
    assert RULES["dvr_photo_corr"].lag_mean_ms == 0


def test_expected_delay_is_subtracted_before_solving(conn):
    """The solver sees reading(a) - reading(b) minus the delay of whichever side is the later one."""
    from samay.clock import skew
    from samay.clock.anchors import RULES
    loaded = skew._load(conn, "T")
    sms = [a for a in loaded if a["match_rule"] == "sms_statement"]
    assert sms
    for a in sms:
        sign = 1 if a["kind_a"] == "SMS" else -1
        assert a["lag_sign"] == sign
        assert a["measured"] == a["ra"] - a["rb"] - sign * RULES["sms_statement"].lag_mean_ms
    cdr = [a for a in loaded if a["match_rule"] == "calllog_cdr"]
    assert cdr and all(a["measured"] == a["ra"] - a["rb"] and a["lag_sign"] == 0 for a in cdr)


def test_shared_delay_uncertainty_does_not_average_away():
    """More SMS anchors shrink the per-message noise, never the uncertainty about the typical delay."""
    from samay.clock import skew
    from samay.clock.anchors import RULES
    few = skew._solve([_anchor(i, 190_000) for i in range(7)], {"handset"})[0]["handset"]
    many = skew._solve([_anchor(i, 190_000) for i in range(700)], {"handset"})[0]["handset"]
    floor = RULES["sms_statement"].lag_sigma_ms
    assert many[1] >= floor * 0.999 and few[1] > many[1]
    # a rule with no one-sided delay keeps the old behaviour: σ shrinks with more anchors
    plain = skew._solve([_anchor(i, 190_000, "calllog_cdr", 0) for i in range(700)], {"handset"})[0]["handset"]
    assert plain[1] < RULES["calllog_cdr"].sigma_ms / 20


def test_handset_clock_recovered_within_two_sigma(conn):
    truth = json.loads((Path(__file__).resolve().parents[2] / "data" / "case_DEMO-01" / "ground_truth.json")
                       .read_text(encoding="utf-8"))
    ingest_folder(conn, Path(__file__).resolve().parents[2] / "data" / "case_DEMO-01" / "exhibits", case_id="T")
    for label in ("handset", "camera", "dvr"):
        d = conn.execute("SELECT clock_offset_ms, clock_sigma_ms FROM devices WHERE label=?", (label,)).fetchone()
        assert abs(d[0] - truth["devices"][label]["true_offset_ms"]) <= 2 * d[1], label
