"""/api/ingest only reads folders inside the evidence root, never an arbitrary path from the request."""
import pytest
from fastapi.testclient import TestClient

from samay.api import main
from samay.db import store


@pytest.fixture
def client():
    prev = main._conn
    c = store.connect(":memory:")
    main.set_connection(c)
    try:
        yield TestClient(main.app), c
    finally:
        main.set_connection(prev)


def _ledger_rows(c) -> int:
    return c.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]


def test_folder_outside_the_root_is_refused_before_anything_is_read(client, tmp_path):
    cl, c = client
    (tmp_path / "secret.txt").write_text("not evidence", encoding="utf-8")
    r = cl.post("/api/ingest", json={"case_id": "X", "folder": str(tmp_path)})
    assert r.status_code == 403 and "evidence root" in r.json()["detail"]
    assert _ledger_rows(c) == 0  # nothing hashed, registered or logged


@pytest.mark.parametrize("folder", ["..", "../backend", "case_DEMO-01/../../backend"])
def test_parent_traversal_is_refused(client, folder):
    cl, c = client
    assert cl.post("/api/ingest", json={"case_id": "X", "folder": folder}).status_code == 403
    assert _ledger_rows(c) == 0


def test_folder_inside_the_root_is_ingested(client):
    cl, c = client
    r = cl.post("/api/ingest", json={"case_id": "IN", "folder": "case_CONTROL-01/exhibits"})
    assert r.status_code == 200 and r.json()["events"] > 100


def test_missing_folder_inside_the_root_is_404(client):
    cl, _ = client
    assert cl.post("/api/ingest", json={"case_id": "X", "folder": "no_such_case"}).status_code == 404


def test_demo_tamper_can_still_be_undone_after_a_reload(client, monkeypatch):
    cl, _ = client
    monkeypatch.setattr(main, "DEMO_TAMPER", True)
    monkeypatch.setattr(main, "_tampered", {})
    body = {"case_id": "T", "folder": "case_CONTROL-01/exhibits"}
    assert cl.post("/api/ingest", json=body).status_code == 200
    assert cl.post("/api/ledger/demo-tamper").status_code == 200
    assert cl.post("/api/ledger/verify", json={}).json()["ok"] is False
    assert cl.post("/api/ingest", json=body).status_code == 200  # reload while the forgery is in place
    assert cl.post("/api/ledger/demo-restore").json()["restored"]
    assert cl.post("/api/ledger/verify", json={}).json()["ok"] is True
