"""Uploaded evidence folders: each is its own case with its own database, invisible from the demo
and from other uploads; paths that could escape the upload are refused; limits hold."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from samay.api import main
from samay.db import store

CONTROL = Path(__file__).resolve().parents[2] / "data" / "case_CONTROL-01" / "exhibits"


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "UPLOAD_ROOT", tmp_path / "uploads")
    prev = main._conn
    main.set_connection(store.connect(":memory:"))  # an empty demo database
    try:
        yield TestClient(main.app)
    finally:
        for cid in list(main._conns):
            main._conns.pop(cid).close()
        main.set_connection(prev)


def _upload(api, files: dict[str, bytes]) -> str:
    cid = api.post("/api/uploads").json()["case_id"]
    for rel, data in files.items():
        r = api.put(f"/api/uploads/{cid}/files", params={"path": rel}, content=data)
        assert r.status_code == 200, r.text
    return cid


def _control_files() -> dict[str, bytes]:
    return {f"exhibits/{p.relative_to(CONTROL).as_posix()}": p.read_bytes()
            for p in sorted(CONTROL.rglob("*")) if p.is_file()}


def test_upload_is_its_own_case_and_invisible_from_the_demo(api):
    cid = _upload(api, _control_files())
    rep = api.post(f"/api/uploads/{cid}/ingest").json()
    assert rep["case_id"] == cid and rep["events"] > 50
    mine = api.get("/api/events", headers={"X-SR-Case": cid}).json()
    assert mine["case_id"] == cid and mine["count"] == rep["events"]
    # the demo database saw none of it, not even in its ledger
    assert api.get("/api/events").json()["count"] == 0
    assert api.get("/api/ledger").json()["entries"] == []
    assert len(api.get("/api/ledger", headers={"X-SR-Case": cid}).json()["entries"]) > 10
    # a second upload does not see the first
    other = _upload(api, {"a.txt": b"hello"})
    assert api.get("/api/events", headers={"X-SR-Case": other}).json()["count"] == 0
    # source rows are served from the upload's own files
    ev = mine["events"][0]
    src = api.get(f"/api/source-refs/{ev['source_ref_id']}", headers={"X-SR-Case": cid})
    assert src.status_code == 200 and src.json()["sha256"] == ev["sha256"]
    # reloading an uploaded case reads its own folder again
    assert api.post("/api/ingest", json={}, headers={"X-SR-Case": cid}).json()["case_id"] == cid


@pytest.mark.parametrize("bad", ["../x.txt", "a/../../x.txt", "/etc/passwd", "\\\\host\\share\\x", "C:/x.txt",
                                 "./x.txt", ""])
def test_paths_that_could_escape_the_upload_are_refused(api, bad):
    cid = api.post("/api/uploads").json()["case_id"]
    r = api.put(f"/api/uploads/{cid}/files", params={"path": bad}, content=b"x")
    assert r.status_code == 422
    assert not any((main.UPLOAD_ROOT / cid / "exhibits").rglob("*"))


def test_unknown_or_malformed_case_is_refused(api):
    assert api.get("/api/events", headers={"X-SR-Case": "UP-" + "0" * 20}).status_code == 404
    assert api.get("/api/events", headers={"X-SR-Case": "../../var"}).status_code == 404
    assert api.put("/api/uploads/UP-nothere/files", params={"path": "a"}, content=b"x").status_code == 404


def test_size_and_count_limits(api, monkeypatch):
    monkeypatch.setattr(main, "UPLOAD_MAX_MB", 0.001)  # about 1 KB
    cid = api.post("/api/uploads").json()["case_id"]
    assert api.put(f"/api/uploads/{cid}/files", params={"path": "a"}, content=b"x" * 600).status_code == 200
    assert api.put(f"/api/uploads/{cid}/files", params={"path": "b"}, content=b"x" * 600).status_code == 413
    monkeypatch.setattr(main, "UPLOAD_MAX_MB", 100)
    monkeypatch.setattr(main, "UPLOAD_MAX_FILES", 1)
    assert api.put(f"/api/uploads/{cid}/files", params={"path": "c"}, content=b"x").status_code == 413
    assert api.put(f"/api/uploads/{cid}/files", params={"path": "a"}, content=b"y").status_code == 200  # replace


def test_read_only_demo_refuses_writes_but_uploads_still_work(api, monkeypatch):
    monkeypatch.setattr(main, "DEMO_READONLY", True)
    r = api.post("/api/review/finding", json={"finding_id": 1, "action": "ACCEPT", "reviewer": "x"})
    assert r.status_code == 403 and "read-only" in r.json()["detail"]
    assert api.post("/api/ingest", json={}).status_code == 403
    assert api.get("/api/findings").status_code == 200
    cid = _upload(api, {"a.txt": b"hello"})
    assert api.post("/api/ingest", json={}, headers={"X-SR-Case": cid}).status_code == 200


def test_delete_removes_everything(api):
    cid = _upload(api, {"a.txt": b"hello"})
    api.post(f"/api/uploads/{cid}/ingest")
    assert api.delete(f"/api/uploads/{cid}").status_code == 200
    assert not (main.UPLOAD_ROOT / cid).exists()
    assert api.get("/api/events", headers={"X-SR-Case": cid}).status_code == 404
