"""Seizure memo: OCR -> SEIZURE event, IMEI check digit, optional LLM that may only copy text."""
import json
import sqlite3
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from samay.db import store
from samay.ingest import ingest_folder
from samay.seizure import imei, llm, memo, ocr

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "data" / "case_DEMO-01"
CONTROL = ROOT / "data" / "case_CONTROL-01"
needs_ocr = pytest.mark.skipif(ocr.tesseract_path() is None, reason="Tesseract not installed")
sys.path.insert(0, str(ROOT / "data" / "gen"))
import memogen  # noqa: E402


def _only_memo(tmp_path: Path, case: Path) -> Path:
    d = tmp_path / "ex"
    d.mkdir()
    (d / "seizure_memo.pdf").write_bytes((case / "exhibits" / "seizure_memo.pdf").read_bytes())
    return d


# ------------------------------------------------------------------ IMEI check digit
def test_generated_imeis_are_valid_and_the_planted_swap_is_not():
    true1, true2 = memogen.imeis()
    assert imei.luhn_ok(true1) and imei.luhn_ok(true2)
    written = memogen.written_imei1(true1)
    assert written != true1 and not imei.luhn_ok(written)
    assert true1 in imei.swap_candidates(written)  # the real number is among the candidates


def test_check_lists_candidates_but_never_picks_one():
    c = imei.check("359174062818438")
    assert c["check_digit_ok"] is False and len(c["swap_candidates"]) >= 2
    assert "corrected" not in c and "imei_fixed" not in c


def test_a_0_9_swap_is_not_caught_and_the_docs_say_so():
    body = "35917406218800"
    good = body + memogen.luhn_digit(body)
    i = good.index("09") if "09" in good else None
    if i is None:  # build one: put 0 and 9 next to each other
        body = "35917406209000"
        good = body + memogen.luhn_digit(body)
        i = good.index("09")
    swapped = good[:i] + "90" + good[i + 2:]
    assert imei.luhn_ok(good) and imei.luhn_ok(swapped)  # Luhn's known blind spot
    assert "0/9" in memogen.__doc__


def test_normalise_accepts_spaces_only():
    assert imei.normalise("35917 40621 88438") == "359174062188438"
    assert imei.normalise("3591740621884") is None
    assert imei.normalise("35917406218843O") is None  # an O is not silently read as 0


# ------------------------------------------------------------------ OCR pipeline
@needs_ocr
def test_demo_memo_gives_amber_seizure_event_and_one_imei_finding(tmp_path):
    c = store.connect(":memory:")
    ingest_folder(c, _only_memo(tmp_path, DEMO), case_id="M")
    ev = c.execute("SELECT * FROM events WHERE case_id='M'").fetchall()
    assert len(ev) == 1 and ev[0]["kind"] == "SEIZURE"
    assert ev[0]["raw_timestamp"] == memogen.SEIZED_AT
    assert ev[0]["provenance_class"] == "NAIVE_ASSUMED_IST" and ev[0]["device_id"] is None
    fs = c.execute("SELECT * FROM findings WHERE case_id='M' AND module='seizure'").fetchall()
    assert [f["rule_id"] for f in fs] == ["SEZ-IMEI-001"] and fs[0]["status"] == "REVIEW"
    b = json.loads(fs[0]["basis_json"])
    true1 = memogen.imeis()[0]
    assert b["written"] == memogen.written_imei1(true1) and true1 in b["swap_candidates"]
    ref = c.execute("SELECT r.locator FROM finding_refs fr JOIN source_refs r ON r.id=fr.source_ref_id"
                    " WHERE fr.finding_id=?", (fs[0]["id"],)).fetchone()["locator"]
    lines, i, _ = ocr.locate(tmp_path / "ex" / "seizure_memo.pdf", ref)
    assert b["written"] in lines[i]  # the citation opens the exact line with the IMEI


@needs_ocr
def test_control_memo_raises_nothing(tmp_path):
    c = store.connect(":memory:")
    rep = ingest_folder(c, _only_memo(tmp_path, CONTROL), case_id="C")
    assert c.execute("SELECT COUNT(*) FROM findings WHERE module='seizure'").fetchone()[0] == 0
    step = next(s for s in rep.steps if s.get("step") == "seizure")
    assert all(x["check_digit_ok"] for x in step["memos"]["seizure_memo.pdf"])


def test_without_tesseract_the_memo_is_reported_unread_and_nothing_breaks(tmp_path, monkeypatch):
    monkeypatch.setenv("SR_TESSERACT", str(tmp_path / "no-such-tesseract.exe"))
    c = store.connect(":memory:")
    ingest_folder(c, _only_memo(tmp_path, DEMO), case_id="N")
    assert c.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
    f = c.execute("SELECT * FROM findings WHERE module='seizure'").fetchall()
    assert [x["rule_id"] for x in f] == ["SEZ-OCR"] and f[0]["status"] == "INSUFFICIENT_DATA"
    assert "Tesseract not found" in f[0]["detail"]


@needs_ocr
def test_viewer_shows_the_ocr_line_and_the_scanned_crop(tmp_path):
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from samay.api import main
    c = store.connect(":memory:")
    ingest_folder(c, _only_memo(tmp_path, DEMO), case_id="V")
    main.set_connection(c)
    try:
        cl = TestClient(main.app)
        rid = c.execute("SELECT source_ref_id FROM events").fetchone()[0]
        v = cl.get(f"/api/source-refs/{rid}", params={"context": 2}).json()
        hl = next(x for x in v["lines"] if x["n"] == v["highlight"][0])
        assert memogen.SEIZED_AT in hl["text"] and v["unit"] == "OCR line"
        png = cl.get(v["ocr"]["image"])
        assert png.status_code == 200 and png.content[:4] == b"\x89PNG"
        s = cl.get("/api/seizure-memo", params={"case_id": "V"}).json()
        m = s["memos"][0]
        assert m["seized_at"]["raw"] == memogen.SEIZED_AT and "+05:30" in m["seized_at"]["iso_assumed_ist"]
        assert [x["check_digit_ok"] for x in m["imeis"]] == [False, True]
        assert all(f["status"] == llm.CD for f in m["llm"]["fields"].values())  # LLM off by default
    finally:
        main.set_connection(None)


# ------------------------------------------------------------------ optional LLM: copies, never concludes
TEXT = "Seized from: Arjun Mehra (complainant)\nArticle 1: Mobile handset, Kestrel K7 Pro, colour black"


def test_llm_values_must_be_literal_substrings():
    got = llm.verify({"seized_from": "Arjun Mehra", "handset_make_model": "Kestrel K7 Pro Max",
                      "handset_colour": "", "place_of_seizure": "Navapur"}, TEXT)
    assert got["seized_from"] == {"value": "Arjun Mehra", "status": "VERIFIED_LITERAL"}
    assert got["handset_make_model"]["status"] == llm.CD and got["handset_make_model"]["value"] is None
    assert got["handset_make_model"]["discarded"] == "Kestrel K7 Pro Max"
    assert got["place_of_seizure"]["status"] == llm.CD  # not in the text: discarded
    assert got["handset_colour"]["status"] == llm.CD


def test_llm_off_by_default_and_unreachable_server_is_harmless(monkeypatch):
    monkeypatch.delenv("SR_LLM", raising=False)
    assert llm.extract(TEXT)["used"] is False
    monkeypatch.setenv("SR_LLM", "1")
    monkeypatch.setenv("SR_OLLAMA_URL", "http://127.0.0.1:9")  # nothing listens on the discard port
    r = llm.extract(TEXT)
    assert r["used"] is False and "not reachable" in r["problem"]
    assert all(f["status"] == llm.CD for f in r["fields"].values())


def test_llm_refuses_a_remote_server(monkeypatch):
    monkeypatch.setenv("SR_LLM", "1")
    monkeypatch.setenv("SR_OLLAMA_URL", "http://example.com:11434")
    with pytest.raises(ValueError):
        llm.extract(TEXT)


def test_llm_request_is_deterministic_and_schema_constrained(monkeypatch):
    seen = {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            out = {"seized_from": "Arjun Mehra", "handset_make_model": "Kestrel K9"}
            data = json.dumps({"response": json.dumps(out)}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.handle_request, daemon=True).start()
    monkeypatch.setenv("SR_LLM", "1")
    monkeypatch.setenv("SR_OLLAMA_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.delenv("SR_MODEL", raising=False)
    r = llm.extract(TEXT)
    srv.server_close()
    b = seen["body"]
    assert b["model"] == llm.DEFAULT_MODEL and b["options"]["temperature"] == 0
    assert b["format"]["type"] == "object" and set(b["format"]["required"]) == set(llm.FIELDS)
    assert r["fields"]["seized_from"]["status"] == "VERIFIED_LITERAL"
    assert r["fields"]["handset_make_model"]["status"] == llm.CD  # "K9" is not in the text


def test_findings_never_read_llm_output(tmp_path, monkeypatch):
    """The pipeline step must not call the model at all."""
    monkeypatch.setenv("SR_LLM", "1")
    monkeypatch.setattr(llm, "ask", lambda *a, **k: (_ for _ in ()).throw(AssertionError("LLM called")))
    c = store.connect(":memory:")
    ingest_folder(c, _only_memo(tmp_path, DEMO), case_id="L")  # pipeline runs memo.run


# ------------------------------------------------------------------ schema migration for the new kind
def test_old_database_is_migrated_and_keeps_its_rows(tmp_path):
    db = tmp_path / "old.db"
    old = store.SCHEMA.read_text(encoding="utf-8").replace(",'SEIZURE'", "")
    raw = sqlite3.connect(db)
    raw.executescript(old)
    raw.execute("INSERT INTO sources(id, sha256, file_name, size_bytes, registered_at, registered_by)"
                " VALUES (1,?,'f',1,'t','x')", ("a" * 64,))
    raw.execute("INSERT INTO source_refs(id, source_id, locator, extractor, extractor_version)"
                " VALUES (1,1,'row:1','e','1')")
    raw.execute("INSERT INTO events(case_id, raw_timestamp, provenance_class, utc_lower, utc_upper, kind,"
                " source_ref_id) VALUES ('C','r','UNKNOWN',1,2,'SMS',1)")
    raw.commit()
    with pytest.raises(sqlite3.IntegrityError):
        raw.execute("INSERT INTO events(case_id, raw_timestamp, provenance_class, utc_lower, utc_upper, kind,"
                    " source_ref_id) VALUES ('C','r','UNKNOWN',1,2,'SEIZURE',1)")
    raw.close()
    c = store.connect(db)
    c.execute("INSERT INTO events(case_id, raw_timestamp, provenance_class, utc_lower, utc_upper, kind,"
              " source_ref_id) VALUES ('C','r','UNKNOWN',1,2,'SEIZURE',1)")
    assert [r[0] for r in c.execute("SELECT kind FROM events ORDER BY id")] == ["SMS", "SEIZURE"]
    with pytest.raises(sqlite3.IntegrityError):  # NOT NULL source ref survives the rebuild
        c.execute("INSERT INTO events(case_id, raw_timestamp, provenance_class, utc_lower, utc_upper, kind)"
                  " VALUES ('C','r','UNKNOWN',1,2,'SMS')")


def _one_shot_server(handler_cls):
    srv = HTTPServer(("127.0.0.1", 0), handler_cls)
    threading.Thread(target=srv.handle_request, daemon=True).start()
    return srv


def test_llm_ignores_proxy_settings_and_stays_on_this_machine(monkeypatch):
    """With HTTP_PROXY set, plain urlopen() would hand the memo text to the proxy even for 127.0.0.1."""
    hits = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            hits.append(self.path)
            self.rfile.read(int(self.headers["Content-Length"]))
            data = json.dumps({"response": json.dumps({"seized_from": "Arjun Mehra"})}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = _one_shot_server(H)
    for var in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(var, "http://127.0.0.1:9")  # a proxy that would fail if it were used
    for var in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("SR_LLM", "1")
    monkeypatch.setenv("SR_OLLAMA_URL", f"http://127.0.0.1:{srv.server_port}")
    r = llm.extract(TEXT)
    srv.server_close()
    assert hits == ["/api/generate"] and r["used"] is True


def test_llm_never_follows_a_redirect(monkeypatch):
    """A 302 from the local server must not lead to any further request (plain urlopen follows it)."""
    elsewhere = []

    class Elsewhere(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            elsewhere.append(self.path)
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_POST = do_GET

        def log_message(self, *a):
            pass

    other = _one_shot_server(Elsewhere)

    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{other.server_port}/elsewhere")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = _one_shot_server(H)
    monkeypatch.setenv("SR_LLM", "1")
    monkeypatch.setenv("SR_OLLAMA_URL", f"http://127.0.0.1:{srv.server_port}")
    r = llm.extract(TEXT)
    srv.server_close()
    other.server_close()
    assert elsewhere == [] and r["used"] is False and "302" in r["problem"]
