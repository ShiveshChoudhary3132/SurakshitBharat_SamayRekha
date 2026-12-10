"""A clock offset entered by hand: recorded in the ledger, used for the timeline, survives a
re-ingest, checked against the device's own anchors, and removable."""
import json
from pathlib import Path

import pytest

from samay import review
from samay.db import store
from samay.ingest import ingest_folder

ROOT = Path(__file__).resolve().parents[2]
EXHIBITS = ROOT / "data" / "case_DEMO-01" / "exhibits"
TRUTH = json.loads((ROOT / "data" / "case_DEMO-01" / "ground_truth.json").read_text(encoding="utf-8"))
C = "T"
WHY = "DVR screen photographed beside a synced phone at seizure"


@pytest.fixture
def conn():
    c = store.connect(":memory:")
    ingest_folder(c, EXHIBITS, case_id=C)
    return c


def dev(c, label):
    return dict(c.execute("SELECT * FROM devices WHERE case_id=? AND label=?", (C, label)).fetchone())


def dvr_event(c):
    return dict(c.execute("""SELECT e.utc_lower, e.utc_upper, e.payload_json FROM events e JOIN devices d
                             ON d.id=e.device_id WHERE d.label='dvr' AND e.case_id=? ORDER BY e.id LIMIT 1""",
                          (C,)).fetchone())


def test_manual_offset_is_used_and_survives_reingest(conn):
    true_ms = TRUTH["devices"]["dvr"]["true_offset_ms"]
    entry = review.record_clock(conn, C, "dvr", true_ms, 3000, "IO-demo", WHY)
    assert entry["action"] == "CLOCK_OFFSET_SET"
    review.repropagate(conn, C)
    d = dev(conn, "dvr")
    assert d["clock_offset_ms"] == true_ms and d["clock_sigma_ms"] == 3000
    assert d["method"].startswith("MANUAL") and "IO-demo" in d["method"]
    e = dvr_event(conn)
    reading = json.loads(e["payload_json"])["reading_ms"]
    centre = (e["utc_lower"] + e["utc_upper"]) / 2
    assert abs(centre - (reading - true_ms)) <= 1000  # corrected by the entered offset
    assert e["utc_upper"] - e["utc_lower"] >= 4 * 3000  # ±2σ of the entered uncertainty
    # the planted anchors agree with the true offset: no disagreement finding
    assert not conn.execute("SELECT 1 FROM findings WHERE rule_id='CLK-MANUAL'").fetchone()
    ingest_folder(conn, EXHIBITS, case_id=C)  # from the ledger again
    assert dev(conn, "dvr")["method"].startswith("MANUAL")


def test_a_wrong_manual_offset_is_flagged_against_the_anchors(conn):
    review.record_clock(conn, C, "dvr", 0, 2000, "IO-demo", WHY)  # DVR really is about −14 min off
    review.repropagate(conn, C)
    f = conn.execute("SELECT * FROM findings WHERE rule_id='CLK-MANUAL'").fetchone()
    assert f and f["status"] == "REVIEW" and "dvr" in f["title"]
    assert dev(conn, "dvr")["clock_offset_ms"] == 0  # the entry is still what the timeline uses


def test_revert_goes_back_to_the_solved_value(conn):
    solved = dev(conn, "dvr")["clock_offset_ms"]
    review.record_clock(conn, C, "dvr", 0, 2000, "IO-demo", WHY)
    review.repropagate(conn, C)
    review.record_clock(conn, C, "dvr", None, None, "IO-demo", "entry was a typo, use anchors")
    review.repropagate(conn, C)
    d = dev(conn, "dvr")
    assert d["clock_offset_ms"] == solved and d["method"].startswith("WLS")


def test_manual_offset_on_one_device_informs_the_others(conn):
    """A manual clock acts like a fixed clock, so devices linked only through it can be solved."""
    true_ms = TRUTH["devices"]["handset"]["true_offset_ms"]
    review.record_clock(conn, C, "handset", true_ms, 500, "IO-demo", WHY)
    review.repropagate(conn, C)
    cam = dev(conn, "camera")
    assert cam["clock_offset_ms"] is not None
    assert abs(cam["clock_offset_ms"] - TRUTH["devices"]["camera"]["true_offset_ms"]) < 5000


@pytest.mark.parametrize("kw,msg", [
    ({"device": "telco_A"}, "reference clock"),
    ({"device": "nope"}, "no device"),
    ({"text": "short"}, "reason"),
    ({"sigma_ms": 0}, "uncertainty"),
    ({"offset_ms": 10 ** 13}, "at most a year"),
    ({"reviewer": " "}, "reviewer"),
])
def test_bad_entries_are_refused(conn, kw, msg):
    args = {"device": "dvr", "offset_ms": 1000, "sigma_ms": 1000, "reviewer": "IO-demo", "text": WHY, **kw}
    with pytest.raises(review.ReviewError, match=msg):
        review.record_clock(conn, C, args["device"], args["offset_ms"], args["sigma_ms"], args["reviewer"], args["text"])


def test_revert_without_an_entry_is_refused(conn):
    with pytest.raises(review.ReviewError, match="no manual offset"):
        review.record_clock(conn, C, "dvr", None, None, "IO-demo", WHY)
