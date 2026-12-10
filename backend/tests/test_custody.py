from pathlib import Path

import pytest

from samay import custody
from samay.db import store
from samay.ingest import ingest_folder

EXHIBITS = Path(__file__).resolve().parents[2] / "data" / "case_DEMO-01" / "exhibits"


@pytest.fixture
def conn():
    c = store.connect(":memory:")
    ingest_folder(c, EXHIBITS, case_id="T")
    return c


def test_fresh_ledger_verifies(conn):
    v = custody.verify(conn)
    assert v.ok and v.entries > 10 and v.first_bad_id is None
    assert all(f["ok"] for f in v.files)


def test_every_file_registered_before_parse(conn):
    actions = [r["action"] for r in conn.execute("SELECT action FROM reviews ORDER BY id")]
    assert actions[0] == "INGEST_RUN_START" and actions[-1] == "INGEST_RUN_COMPLETE"
    assert actions.count("INTAKE_DUPLICATE_COPY") == 5  # WA_media copies


def test_edited_entry_detected(conn):
    conn.execute("UPDATE reviews SET reason = reason || ' ' WHERE id = 3")
    v = custody.verify(conn)
    assert not v.ok and v.first_bad_id == 3


def test_deleted_entry_detected(conn):
    conn.execute("DELETE FROM reviews WHERE id = 4")
    v = custody.verify(conn)
    assert not v.ok and v.first_bad_id == 5


def test_rehashed_entry_with_forged_chain_detected(conn):
    """Even recomputing the edited row's own hash breaks the next link."""
    row = dict(conn.execute("SELECT * FROM reviews WHERE id = 3").fetchone())
    row["reason"] = "forged"
    h = custody.entry_hash(row["prev_hash"], row)
    conn.execute("UPDATE reviews SET reason='forged', entry_hash=? WHERE id=3", (h,))
    v = custody.verify(conn)
    assert not v.ok and v.first_bad_id == 4


def test_reingest_appends_never_rewrites(conn):
    before = conn.execute("SELECT count(*) FROM reviews").fetchone()[0]
    ingest_folder(conn, EXHIBITS, case_id="T")
    after = conn.execute("SELECT count(*) FROM reviews").fetchone()[0]
    assert after > before and custody.verify(conn).ok
