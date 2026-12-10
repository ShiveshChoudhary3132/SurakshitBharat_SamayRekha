"""One unreadable file must not stop the case or leave a partial set of its rows."""
import shutil
from pathlib import Path

from samay.db import store
from samay.ingest import ingest_folder

CONTROL = Path(__file__).resolve().parents[2] / "data" / "case_CONTROL-01" / "exhibits"


def test_excel_resaved_cdr_is_reported_not_fatal(tmp_path):
    d = tmp_path / "ex"
    shutil.copytree(CONTROL, d)
    cdr = d / "cdr_operator_A.csv"
    lines = cdr.read_text(encoding="utf-8").splitlines()
    # what a spreadsheet re-save does: BOM, US-style short dates, offset dropped (from row 2 on)
    lines[2] = lines[2].replace("2026-11-07T09:57+05:30", "11/7/26 9:57")
    cdr.write_text("﻿" + "\n".join(lines) + "\n", encoding="utf-8")
    c = store.connect(":memory:")
    rep = ingest_folder(c, d, case_id="R")
    (f,) = [x for x in rep.files if x["file_name"] == "cdr_operator_A.csv"]
    assert f["events"] == 0 and "Invalid isoformat" in f["errors"][0]["error"]  # row 1 parsed, then rolled back
    assert c.execute("SELECT COUNT(*) FROM reviews WHERE action='PARSE_FAILED'").fetchone()[0] == 1
    assert rep.events > 100 and any(s.get("step") == "skew" for s in rep.steps)  # the rest of the case ran


def test_bom_only_csv_keeps_its_first_column(tmp_path):
    """A UTF-8 BOM alone (common in spreadsheet exports) must not rename or drop the first column."""
    d = tmp_path / "ex"
    shutil.copytree(CONTROL, d)
    for name in ("cdr_operator_A.csv", "call_log.csv", "sms_inbox.csv", "handset_file_listing.csv"):
        p = d / name
        p.write_bytes(b"\xef\xbb\xbf" + p.read_bytes())
    c = store.connect(":memory:")
    rep = ingest_folder(c, d, case_id="B")
    for f in rep.files:
        if f["file_name"].endswith(".csv"):
            assert not f.get("errors") and f["events"] > 0, f
    ids = [r[0] for r in c.execute(
        "SELECT json_extract(payload_json, '$.record_id') FROM events e JOIN source_refs r ON r.id = e.source_ref_id"
        " JOIN sources s ON s.id = r.source_id WHERE s.file_name = 'cdr_operator_A.csv'")]
    assert ids and all(i and i.startswith("OPA") for i in ids)


def test_source_viewer_names_a_missing_exhibit(tmp_path):
    from fastapi.testclient import TestClient

    from samay.api import main

    d = tmp_path / "ex"
    shutil.copytree(CONTROL, d)
    c = store.connect(":memory:")
    ingest_folder(c, d, case_id="M")
    ref = c.execute("""SELECT e.source_ref_id FROM events e JOIN source_refs r ON r.id = e.source_ref_id
                       JOIN sources s ON s.id = r.source_id WHERE s.file_name = 'call_log.csv' LIMIT 1""").fetchone()[0]
    (d / "call_log.csv").unlink()
    prev = main._conn
    main.set_connection(c)
    try:
        r = TestClient(main.app).get(f"/api/source-refs/{ref}")
    finally:
        main.set_connection(prev)
    assert r.status_code == 404 and "call_log.csv is no longer at its registered path" in r.json()["detail"]


def test_source_viewer_explains_a_statement_changed_since_ingest(tmp_path):
    # Re-reading a statement row from a file that was damaged or replaced after ingest must give a
    # reason (409), not a bare 500.
    from fastapi.testclient import TestClient

    from samay.api import main

    d = tmp_path / "ex"
    shutil.copytree(CONTROL, d)
    c = store.connect(":memory:")
    ingest_folder(c, d, case_id="M")
    ref, fn = c.execute("""SELECT e.source_ref_id, s.file_name FROM events e JOIN source_refs r ON r.id = e.source_ref_id
                           JOIN sources s ON s.id = r.source_id WHERE r.locator LIKE 'page:%' LIMIT 1""").fetchone()
    original = (d / fn).read_bytes()
    prev = main._conn
    main.set_connection(c)
    try:
        client = TestClient(main.app, raise_server_exceptions=False)
        assert client.get(f"/api/source-refs/{ref}").status_code == 200
        for bad in (original[:200], (d / "agreement.pdf").read_bytes()):
            (d / fn).write_bytes(bad)
            r = client.get(f"/api/source-refs/{ref}")
            assert r.status_code == 409, r.text
            assert r.json()["detail"].startswith("cannot show statement row:")
    finally:
        main.set_connection(prev)
