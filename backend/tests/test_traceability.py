import sqlite3
from pathlib import Path

import pytest

from samay.adapters.base import parse_row_locator, read_lines
from samay.db import store
from samay.ingest import ingest_folder
from samay.model import Finding

ROOT = Path(__file__).resolve().parents[2]
EXHIBITS = ROOT / "data" / "case_DEMO-01" / "exhibits"
CASE = "SBIC/2026/DEMO-01"


@pytest.fixture
def conn():
    return store.connect(":memory:")


def _source(conn):
    return store.insert_source(conn, sha256="a" * 64, file_name="x.txt", mime="text/plain",
                               size_bytes=1, registered_by="test", tech_profile={})


def test_event_without_source_ref_raises(conn):
    """The DB itself refuses an uncited event (NOT NULL on events.source_ref_id)."""
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO events(case_id, raw_timestamp, provenance_class, utc_lower, utc_upper,"
            " kind, source_ref_id) VALUES ('c','t','UNKNOWN',0,0,'MESSAGE',NULL)")


def test_event_with_dangling_source_ref_raises(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO events(case_id, raw_timestamp, provenance_class, utc_lower, utc_upper,"
            " kind, source_ref_id) VALUES ('c','t','UNKNOWN',0,0,'MESSAGE',999)")


def test_source_ref_without_source_raises(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO source_refs(source_id, locator, extractor, extractor_version)"
                     " VALUES (NULL,'row:1','x','1')")


def test_finding_without_refs_raises_and_stores_nothing(conn):
    f = Finding(case_id=CASE, rule_id="r", module="m", title="t", status="REVIEW",
                source_ref_ids=())
    with pytest.raises(store.UncitedFindingError):
        store.store_finding(conn, f)
    assert conn.execute("SELECT count(*) FROM findings").fetchone()[0] == 0


def test_finding_with_bad_ref_rolls_back(conn):
    f = Finding(case_id=CASE, rule_id="r", module="m", title="t", status="REVIEW",
                source_ref_ids=(12345,))
    with pytest.raises(sqlite3.IntegrityError):
        store.store_finding(conn, f)
    assert conn.execute("SELECT count(*) FROM findings").fetchone()[0] == 0


def test_inverted_interval_rejected_by_db(conn):
    sid = _source(conn)
    rid = conn.execute("INSERT INTO source_refs(source_id, locator, extractor, extractor_version)"
                       " VALUES (?,?,?,?)", (sid, "row:1", "x", "1")).lastrowid
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO events(case_id, raw_timestamp, provenance_class, utc_lower,"
                     " utc_upper, kind, source_ref_id) VALUES ('c','t','UNKNOWN',10,0,'MESSAGE',?)",
                     (rid,))


def test_every_ingested_event_dereferences_to_its_raw_line(conn):
    """Traceability coverage = 100%: each event's locator points at a line containing its
    raw timestamp, in a file whose stored hash is the file's real hash."""
    rep = ingest_folder(conn, EXHIBITS, case_id=CASE)
    assert rep.events > 0
    rows = conn.execute(
        """SELECT e.raw_timestamp, r.locator, s.sha256, s.tech_profile_json FROM events e
           JOIN source_refs r ON r.id = e.source_ref_id JOIN sources s ON s.id = r.source_id
           WHERE e.case_id = ?""", (CASE,)).fetchall()
    assert len(rows) == rep.events
    import json
    from samay.ingest import sha256_file
    for raw, locator, sha, prof in rows:
        path = Path(json.loads(prof)["path"])
        assert sha256_file(path) == sha
        span = parse_row_locator(locator)
        if span:
            assert raw in read_lines(path)[span[0] - 1], (locator, raw)
        elif locator.startswith("page:"):  # statement table row: every part of the stamp on that line
            from samay.dhanjaal.statement import locate
            lines, i = locate(path, locator)
            assert all(part in lines[i] for part in raw.split()), (locator, raw, lines[i])
        elif locator.startswith("ocr:"):  # scanned memo: the OCR line of that page
            from samay.seizure import ocr
            lines, i, _ln = ocr.locate(path, locator)
            assert raw in lines[i], (locator, raw, lines[i])
        else:
            assert locator.startswith("bytes:"), locator
            a, b = (int(x) for x in locator[6:].split("-"))
            assert path.read_bytes()[a:b + 1].decode("ascii") == raw


def test_ingest_is_rerunnable(conn):
    a = ingest_folder(conn, EXHIBITS, case_id=CASE).events
    b = ingest_folder(conn, EXHIBITS, case_id=CASE).events
    assert a == b == conn.execute("SELECT count(*) FROM events").fetchone()[0]
