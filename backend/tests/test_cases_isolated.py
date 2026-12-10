"""Two cases in one database must not see each other's clocks, seizures or files."""
import shutil
from pathlib import Path

import pytest

from samay import custody, review
from samay.db import store
from samay.ingest import ingest_folder
from samay.rules import checks

DATA = Path(__file__).resolve().parents[2] / "data"
DEMO, CONTROL = DATA / "case_DEMO-01" / "exhibits", DATA / "case_CONTROL-01" / "exhibits"
CLOCKS = ("handset", "camera", "dvr")


def _clocks(c, case):
    return {r["label"]: (r["clock_offset_ms"], r["clock_sigma_ms"]) for r in c.execute(
        "SELECT * FROM devices WHERE case_id=?", (case,)) if r["label"] in CLOCKS}


@pytest.fixture(scope="module")
def two():
    alone_b = store.connect(":memory:")
    ingest_folder(alone_b, CONTROL, case_id="B")
    c = store.connect(":memory:")
    ingest_folder(c, DEMO, case_id="A")
    a_alone = _clocks(c, "A")
    ingest_folder(c, CONTROL, case_id="B")
    return c, a_alone, _clocks(alone_b, "B")


def test_each_case_keeps_its_own_device_clocks(two):
    c, a_alone, b_alone = two
    assert a_alone != b_alone  # the two cases' clocks differ, so a leak would show
    assert _clocks(c, "A") == a_alone and _clocks(c, "B") == b_alone


def test_devices_api_lists_only_the_case_asked_for(two, monkeypatch):
    from fastapi.testclient import TestClient

    from samay.api import main
    c, a_alone, _ = two
    monkeypatch.setattr(main, "_conn", c)
    devs = TestClient(main.app).get("/api/devices?case_id=A").json()["devices"]
    assert {d["case_id"] for d in devs} == {"A"}
    assert {d["label"]: d["clock_offset_ms"] for d in devs if d["label"] in CLOCKS} == {k: v[0] for k, v in a_alone.items()}


def test_a_seizure_in_one_case_does_not_apply_to_another(two):
    c, *_ = two
    custody.record_seizure(c, case_id="B", device="handset", seized_at="2026-11-01T00:00:00+05:30",
                           reviewer="IO", basis="test")
    assert "handset" in checks.seizures(c, "B")
    assert "handset" not in checks.seizures(c, "A")
    with pytest.raises(ValueError, match="no device 'telco_B'"):
        custody.record_seizure(c, case_id="A", device="telco_B", seized_at="2026-11-01T00:00:00+05:30",
                               reviewer="IO", basis="test")


def test_reviewing_one_case_leaves_the_other_case_clocks_alone(two):
    c, _, b_alone = two
    review.repropagate(c, "A")
    assert _clocks(c, "B") == b_alone


def test_a_file_in_two_cases_stays_evidence_in_both(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    for d in (a, b):
        shutil.copy(DEMO / "call_log.csv", d)
    c = store.connect(":memory:")
    ingest_folder(c, a, case_id="A")
    ingest_folder(c, b, case_id="B")
    assert [s["file_name"] for s in store.case_sources(c, "A")] == ["call_log.csv"]
    assert [s["file_name"] for s in store.case_sources(c, "B")] == ["call_log.csv"]


def test_old_shared_devices_table_is_split_per_case_on_connect(tmp_path):
    import sqlite3

    old_devices = """CREATE TABLE IF NOT EXISTS devices(
  id              INTEGER PRIMARY KEY,
  label           TEXT NOT NULL UNIQUE,
  clock_offset_ms INTEGER,
  clock_sigma_ms  INTEGER,
  anchor_count    INTEGER NOT NULL DEFAULT 0,
  method          TEXT
);"""
    schema = store.SCHEMA.read_text(encoding="utf-8")
    start = schema.index("CREATE TABLE IF NOT EXISTS devices(")
    schema = schema[:start] + old_devices + schema[schema.index(");", start) + 2:]
    db = tmp_path / "old.db"
    raw = sqlite3.connect(db)
    raw.executescript(schema)
    raw.execute("INSERT INTO sources VALUES (1, ?, 'f', NULL, 1, 't', 't', '{}')", ("0" * 64,))
    raw.execute("INSERT INTO source_refs VALUES (1, 1, 'row:1', 'x', '1')")
    raw.execute("INSERT INTO devices VALUES (1, 'handset', 5000, 100, 4, 'WLS')")   # used by A and B
    raw.execute("INSERT INTO devices VALUES (2, 'dvr', -9000, 200, 3, 'WLS')")      # used by A only
    ev = "INSERT INTO events(case_id, raw_timestamp, provenance_class, utc_lower, utc_upper, device_id, kind," \
         " source_ref_id) VALUES (?, 'r', 'UNKNOWN', 0, 0, ?, 'CALL', 1)"
    raw.executemany(ev, [("A", 1), ("B", 1), ("A", 2)])
    raw.commit()
    raw.close()

    c = store.connect(db)
    rows = {(r["case_id"], r["label"]): dict(r) for r in c.execute("SELECT * FROM devices")}
    assert set(rows) == {("A", "handset"), ("B", "handset"), ("A", "dvr")}
    assert rows[("A", "dvr")]["clock_offset_ms"] == -9000          # used by one case: kept
    for case in ("A", "B"):                                         # shared: unknown until re-solved
        assert rows[(case, "handset")]["clock_offset_ms"] is None
        assert "shared between cases" in rows[(case, "handset")]["method"]
    got = c.execute("SELECT e.case_id, d.case_id, d.label FROM events e JOIN devices d ON d.id = e.device_id").fetchall()
    assert all(r[0] == r[1] for r in got) and len(got) == 3
    assert not c.execute("PRAGMA foreign_key_check").fetchall()
    store.connect(db)  # second connect: already migrated, nothing changes
    assert c.execute("SELECT COUNT(*) FROM devices").fetchone()[0] == 3


def test_money_trail_is_read_for_the_case_asked_for(two, monkeypatch):
    from fastapi.testclient import TestClient

    from samay.api import main
    c, *_ = two
    monkeypatch.setattr(main, "_conn", c)
    cl = TestClient(main.app)
    for case in ("A", "B"):
        own = {s["sha256"] for s in store.case_sources(c, case)}
        m = cl.get(f"/api/money?case_id={case}").json()
        assert m["statements"] and {s["sha256"] for s in m["statements"]} <= own
        assert all(x["sha256"] in own for t in m["transfers"] for x in t["sightings"])
    src = cl.get("/api/money?case_id=B").json()["statements"][0]["owner"]
    assert cl.get(f"/api/money/trace?case_id=B&source={src}").status_code == 200
    assert cl.get(f"/api/money/trace?case_id=B&source={src}&dst=NOPE:0000").status_code == 404
