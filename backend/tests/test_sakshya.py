"""Section 63 checklist, draft certificate and export bundle (Sakshya-Setu export)."""
import ast
import json
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

import pytest
from pypdf import PdfReader

from samay import review
from samay.db import store
from samay.ingest import ingest_folder
from samay.sakshya import checklist as ck
from samay.sakshya import export, pdf, verify_ledger

ROOT = Path(__file__).resolve().parents[2]
EXHIBITS = ROOT / "data" / "case_DEMO-01" / "exhibits"
C = "T"
NOW = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
FIXED = {"S63-REGULAR-USE", "S63-SIGNATORY"}
NEVER_PASS = FIXED | {"S63-DEVICE", "S63-MANNER"}


@pytest.fixture
def conn():
    c = store.connect(":memory:")
    ingest_folder(c, EXHIBITS, case_id=C)
    return c


@pytest.fixture(scope="module")
def shared():
    c = store.connect(":memory:")
    ingest_folder(c, EXHIBITS, case_id=C)
    return c


def by_file(cl, name):
    return next(e for e in cl["exhibits"] if e["file"] == name)


def text_of(b: bytes) -> list[str]:
    return [p.extract_text() for p in PdfReader(BytesIO(b)).pages]


# ------------------------------------------------------------------ checklist rules
def test_every_item_cites_a_clause_and_results_are_the_three_outcomes(shared):
    cl = ck.evaluate(shared, C)
    assert cl["items"] and all(it["clause"].strip() for it in cl["items"])
    assert len(cl["exhibits"]) == shared.execute("SELECT count(*) FROM sources").fetchone()[0]
    for ex in cl["exhibits"]:
        assert set(ex["results"]) == {it["id"] for it in cl["items"]}
        for r in ex["results"].values():
            assert r["result"] in ck.RESULTS and r["basis"].strip()
    assert sum(cl["totals"].values()) == len(cl["exhibits"]) * len(cl["items"])
    assert "not a legal opinion" in cl["disclaimer"]


def test_facts_only_a_person_can_state_are_never_pass(shared):
    for ex in ck.evaluate(shared, C)["exhibits"]:
        for i in NEVER_PASS:
            assert ex["results"][i]["result"] == ck.CD, (ex["file"], i)


def test_exif_device_claim_is_reported_as_a_claim_not_a_particular(shared):
    r = by_file(ck.evaluate(shared, C), "IMG_0401.jpg")["results"]["S63-DEVICE"]
    assert r["result"] == ck.CD and "claim" in r["basis"]


def test_modified_after_signing_fails_integrity(shared):
    r = by_file(ck.evaluate(shared, C), "agreement.pdf")["results"]["S63-INTEGRITY"]
    assert r["result"] == ck.FAIL and "PRM-PDF-002" in r["basis"]


def test_dismissed_false_alarm_stays_cannot_determine_and_quotes_the_reason(conn):
    fid = conn.execute("SELECT id FROM findings WHERE rule_id='PRM-IMG-004'").fetchone()[0]
    review.record_finding(conn, fid, "DISMISS", "IO-demo", "received over WhatsApp; re-encode explains it")
    r = by_file(ck.evaluate(conn, C), "IMG_0408.jpg")["results"]["S63-INTEGRITY"]
    assert r["result"] == ck.CD
    assert "re-encode explains it" in r["basis"] and "does not prove integrity" in r["basis"]


def test_clock_pass_needs_a_measured_offset_or_stated_offsets(shared):
    cl = ck.evaluate(shared, C)
    assert by_file(cl, "cdr_operator_A.csv")["results"]["S63-CLOCK"]["result"] == ck.PASS
    hs = by_file(cl, "call_log.csv")["results"]["S63-CLOCK"]
    assert hs["result"] == ck.PASS and "anchors" in hs["basis"]
    # a file with no timestamped events cannot pass the clock item
    assert by_file(cl, "agreement.pdf")["results"]["S63-CLOCK"]["result"] == ck.CD


def test_unsolved_clock_is_cannot_determine(conn):
    conn.execute("UPDATE devices SET clock_offset_ms=NULL, anchor_count=0, method=NULL WHERE label='dvr'")
    r = by_file(ck.evaluate(conn, C), "DVR_events.log")["results"]["S63-CLOCK"]
    assert r["result"] == ck.CD and "INSUFFICIENT_DATA" in r["basis"]


def test_changed_evidence_file_fails_hash(tmp_path):
    folder = tmp_path / "ex"
    shutil.copytree(EXHIBITS, folder)
    c = store.connect(":memory:")
    ingest_folder(c, folder, case_id=C)
    (folder / "call_log.csv").write_bytes((folder / "call_log.csv").read_bytes() + b"\n")
    cl = ck.evaluate(c, C)
    assert by_file(cl, "call_log.csv")["results"]["S63-HASH"]["result"] == ck.FAIL
    assert by_file(cl, "cdr_operator_A.csv")["results"]["S63-HASH"]["result"] == ck.PASS
    with pytest.raises(export.ExportRefused, match="custody check fails"):
        export.build(c, C, tmp_path / "out", "IO-demo", NOW)


def test_broken_ledger_fails_custody_and_refuses_export(conn, tmp_path):
    conn.execute("UPDATE reviews SET reviewer='someone else' WHERE id=3")
    cl = ck.evaluate(conn, C)
    assert all(ex["results"]["S63-CUSTODY"]["result"] == ck.FAIL for ex in cl["exhibits"])
    with pytest.raises(export.ExportRefused):
        export.build(conn, C, tmp_path, "IO-demo", NOW)


# ------------------------------------------------------------------ PDFs
def test_pdfs_are_deterministic(shared):
    cl = ck.evaluate(shared, C)
    assert pdf.timeline_pdf(shared, C, "fixed") == pdf.timeline_pdf(shared, C, "fixed")
    assert pdf.section63_pdf(cl, C, "fixed", 3) == pdf.section63_pdf(cl, C, "fixed", 3)


def test_draft_notice_on_every_page(shared):
    cl = ck.evaluate(shared, C)
    for b in (pdf.timeline_pdf(shared, C, "fixed"), pdf.section63_pdf(cl, C, "fixed", 0)):
        pages = text_of(b)
        assert pages and all(pdf.DRAFT_LINE in t for t in pages)


def test_certificate_has_every_hash_and_leaves_unverifiable_fields_blank(shared):
    cl = ck.evaluate(shared, C)
    text = "".join(text_of(pdf.section63_pdf(cl, C, "fixed", 0))).replace("\n", "")
    for ex in cl["exhibits"]:
        assert ex["sha256"] in text
    groups = pdf.certificate_groups(cl)
    assert sum(len(g["exhibits"]) for g in groups) == len(cl["exhibits"])
    # Part A: 13 blank fields, Part B: 12; nothing about the device or signatory is filled in
    assert text.count(pdf.BLANK) >= 25 * len(groups)
    assert "Part A - to be filled by" in text and "Part B - to be filled by the expert" in text


def test_timeline_marks_amber_classes_in_words_and_lists_rejected_rows(conn):
    e = conn.execute("""SELECT e.id FROM events e JOIN source_refs r ON r.id=e.source_ref_id
                        JOIN sources s ON s.id=r.source_id WHERE s.file_name='call_log.csv' AND r.locator='row:3'""").fetchone()[0]
    review.record_event(conn, e, "REJECT", "IO-demo", "row edited by the extraction tool")
    review.repropagate(conn, C)
    text = "".join(text_of(pdf.timeline_pdf(conn, C, "fixed")))
    assert "ASSUMED IST - verify" in text
    assert "Rows rejected by a reviewer" in text and "row edited by the extraction tool" in text


def test_pdf_text_is_safe_for_builtin_fonts():
    assert pdf.clean("₹ 5,000 → − 14 m") == "Rs  5,000 -> - 14 m"


# ------------------------------------------------------------------ bundle + standalone verifier
@pytest.fixture
def bundle(conn, tmp_path):
    r = export.build(conn, C, tmp_path / "out", "IO-demo", NOW)
    d = tmp_path / "b"
    with zipfile.ZipFile(r["path"]) as z:
        z.extractall(d)
    return conn, r, d


def test_bundle_contents_and_ledger_commits_to_documents(bundle):
    conn, r, d = bundle
    names = {p.name for p in d.iterdir()}
    assert names == {"timeline.pdf", "section63_draft.pdf", "section63_checklist.json", "ledger.jsonl", "evidence_tree.json",
                     "verify_ledger.py", "manifest.json", "README.txt"}
    e = conn.execute("SELECT * FROM reviews WHERE id=?", (r["ledger_entry"]["id"],)).fetchone()
    assert e["action"] == "EXPORT_CREATED" and e["reviewer"] == "IO-demo"
    recorded = json.loads(e["reason"])["files"]
    assert set(recorded) == {"timeline.pdf", "section63_draft.pdf", "section63_checklist.json"}
    lines = (d / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == conn.execute("SELECT count(*) FROM reviews").fetchone()[0]
    assert "not a legal opinion" in (d / "README.txt").read_text(encoding="utf-8")


def test_bundle_verifies_from_folder_and_zip(bundle):
    _, r, d = bundle
    for target in (d, Path(r["path"])):
        ok, lines = verify_ledger.verify_bundle(target)
        assert ok, lines


def test_tampered_ledger_line_goes_red_and_names_the_entry(bundle):
    _, _, d = bundle
    p = d / "ledger.jsonl"
    lines = p.read_text(encoding="utf-8").splitlines()
    row = json.loads(lines[4])
    row["reviewer"] = "someone else"
    lines[4] = json.dumps(row, ensure_ascii=False, sort_keys=True)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    ok, out = verify_ledger.verify_bundle(d)
    assert not ok and "entry #5" in out[-1]


def test_deleted_ledger_line_goes_red(bundle):
    _, _, d = bundle
    p = d / "ledger.jsonl"
    lines = p.read_text(encoding="utf-8").splitlines()
    p.write_text("\n".join(lines[:3] + lines[4:]) + "\n", encoding="utf-8")
    ok, out = verify_ledger.verify_bundle(d)
    assert not ok and "entry #4" in out[-1]


def test_swapped_document_goes_red(bundle):
    _, _, d = bundle
    p = d / "section63_draft.pdf"
    p.write_bytes(p.read_bytes() + b"%edited after export\n")  # PDF streams are compressed; any byte counts
    ok, out = verify_ledger.verify_bundle(d)
    assert not ok and "section63_draft.pdf" in out[-1]


def test_standalone_verifier_uses_only_the_standard_library_and_runs_isolated(bundle):
    _, _, d = bundle
    tree = ast.parse((d / "verify_ledger.py").read_text(encoding="utf-8"))
    mods = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    mods |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert mods <= {"__future__", "base64", "hashlib", "json", "os", "sys", "zipfile", "pathlib"}
    run = subprocess.run([sys.executable, "-I", str(d / "verify_ledger.py")], capture_output=True, text=True)
    assert run.returncode == 0 and "VERIFIED" in run.stdout
    (d / "timeline.pdf").write_bytes(b"%PDF-1.4 not the export")
    run = subprocess.run([sys.executable, "-I", str(d / "verify_ledger.py")], capture_output=True, text=True)
    assert run.returncode == 1 and "VERIFICATION FAILED" in run.stdout


def test_bundle_ledger_chain_matches_the_case_database(bundle):
    conn, _, d = bundle
    rows = [json.loads(x) for x in (d / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    db = {r["id"]: r["entry_hash"] for r in conn.execute("SELECT id, entry_hash FROM reviews")}
    assert {r["id"]: r["entry_hash"] for r in rows} == db


def test_export_needs_a_reviewer(conn, tmp_path):
    with pytest.raises(export.ExportRefused, match="reviewer"):
        export.build(conn, C, tmp_path, "  ", NOW)


def test_second_export_in_the_same_second_does_not_overwrite_the_first(conn, tmp_path):
    out = tmp_path / "out"
    first = export.build(conn, C, out, "IO-demo", NOW)
    entries = conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
    with pytest.raises(export.ExportRefused, match="already exists"):
        export.build(conn, C, out, "IO-demo", NOW)
    # the bundle the ledger points at is untouched, and no second EXPORT_CREATED was recorded
    assert export._sha(Path(first["path"]).read_bytes()) == first["sha256"]
    assert conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == entries


@pytest.mark.parametrize("case_id", ["..\\..\\escaped", "../../escaped", "Case 7/2026"])
def test_export_file_stays_in_the_export_folder_and_is_downloadable(tmp_path, case_id):
    from samay.api.main import EXPORT_NAME

    ev = tmp_path / "ev"
    ev.mkdir()
    shutil.copy(EXHIBITS / "call_log.csv", ev)
    c = store.connect(":memory:")
    ingest_folder(c, ev, case_id=case_id)
    out = tmp_path / "a" / "b" / "out"
    r = export.build(c, case_id, out, "IO-demo", NOW)
    assert Path(r["path"]).resolve().parent == out.resolve()
    assert EXPORT_NAME.match(r["name"]) and not r["name"].startswith(".")


# ------------------------------------------------------------------ API + UI copy
def test_export_api(conn, tmp_path, monkeypatch):
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from samay.api import main

    monkeypatch.setattr(main, "EXPORT_DIR", tmp_path)
    main.set_connection(conn)
    try:
        cl = TestClient(main.app)
        s63 = cl.get("/api/section63", params={"case_id": C}).json()
        assert s63["totals"][ck.FAIL] >= 1
        r = cl.post("/api/export", params={"case_id": C}, json={"reviewer": "IO"}).json()
        z = cl.get(f"/api/export/{r['name']}")
        assert z.status_code == 200 and z.content[:2] == b"PK"
        assert cl.get("/api/export/..%2F..%2Fsamay.db").status_code == 404
        conn.execute("UPDATE reviews SET reviewer='x' WHERE id=2")
        assert cl.post("/api/export", params={"case_id": C}, json={"reviewer": "IO"}).status_code == 409
    finally:
        main.set_connection(None)


def test_ui_says_draft_not_legal_opinion():
    src = (ROOT / "frontend" / "app" / "ExportPanel.tsx").read_text(encoding="utf-8")
    assert "qualified signatory" in src and "not a legal opinion" in src


def test_export_of_a_case_with_no_evidence_is_refused(conn, tmp_path):
    # Another case id, or an empty database: a Section 63 draft over no exhibits certifies nothing,
    # and must not be written to the ledger as an export.
    for c in (conn, store.connect(":memory:")):
        before = c.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
        with pytest.raises(export.ExportRefused, match="no evidence is registered"):
            export.build(c, "NOT-THIS-CASE", tmp_path / "out", "IO-demo", NOW)
        assert c.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == before
    assert not (tmp_path / "out").exists()
