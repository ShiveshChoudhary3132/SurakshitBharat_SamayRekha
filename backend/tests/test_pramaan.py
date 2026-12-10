"""Pramaan-Check: one positive + one negative case per check, on tiny generated fixtures,
plus the demo case's ground truth."""
import io
import json
import re
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from samay.db import store
from samay.ingest import ingest_folder
from samay.pramaan import jpeg, pdf

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "data" / "gen"))
import pdfgen  # noqa: E402

EXHIBITS = ROOT / "data" / "case_DEMO-01" / "exhibits"
TRUTH = json.loads((ROOT / "data" / "case_DEMO-01" / "ground_truth.json").read_text(encoding="utf-8"))
CAM = jpeg.profiles()["cameras"][0]
STAMP = "2026:11:07 10:00:00"


@pytest.fixture(autouse=True)
def _no_exiftool(monkeypatch):
    monkeypatch.setattr(jpeg, "exiftool_path", lambda: None)


def _img(size=(1600, 1200), seed=1):
    im = Image.new("RGB", size, (120, 130, 140))
    d = ImageDraw.Draw(im)
    for i in range(12):
        d.rectangle([i * 97 % size[0], i * 61 % size[1], i * 97 % size[0] + 200, i * 61 % size[1] + 150],
                    fill=((i * 40 + seed) % 255, (i * 70) % 255, (i * 20) % 255))
    return im


def camera_jpeg(path, *, size=(1600, 1200), software="K7PRO-FW 3.1", modify=STAMP, original=STAMP,
                exif=True, make=CAM["make"], model=CAM["model"], offsets=(None, None)):
    kw = {"qtables": [CAM["qtables"]["luma"], CAM["qtables"]["chroma"]], "subsampling": 2}
    if exif:
        e = Image.Exif()
        e[0x010F], e[0x0110], e[0x0131], e[0x0132] = make, model, software, modify
        e.get_ifd(0x8769)[0x9003] = original
        for tag, off in zip((0x9011, 0x9010), offsets):  # OffsetTimeOriginal, OffsetTime
            if off:
                e.get_ifd(0x8769)[tag] = off
        kw["exif"] = e.tobytes()
    _img(size).save(path, "JPEG", **kw)
    return path


def insert_app13(path):
    data = path.read_bytes()
    seg = jpeg.segments(data)
    app1 = next(s for s in seg if s[0] == "APP1")
    payload = b"Photoshop 3.0\x008BIM\x04\x04\x00\x00\x00\x00\x00\x00"
    app13 = b"\xff\xed" + (len(payload) + 2).to_bytes(2, "big") + payload
    path.write_bytes(data[:app1[2] + 1] + app13 + data[app1[2] + 1:])
    return path


def by_id(a):
    return {c.id: c for c in a.checks}


# ------------------------------------------------------------------ JPEG
def test_segment_parser_reports_offsets(tmp_path):
    data = camera_jpeg(tmp_path / "seg.jpg").read_bytes()
    seg = jpeg.segments(data)
    assert seg[0] == ("SOI", 0, 1)
    names = [s[0] for s in seg]
    assert names[:3] == ["SOI", "APP0", "APP1"] and "DQT" in names and names[-1] == "SOS"
    for name, a, b in seg[1:]:
        assert data[a] == 0xFF and b > a
    with pytest.raises(ValueError):
        jpeg.segments(b"not a jpeg")


def test_original_camera_file_is_consistent(tmp_path):
    a = jpeg.assess(camera_jpeg(tmp_path / "ok.jpg"))
    assert (a.verdict, a.rule_id, a.status) == ("Consistent", "PRM-IMG-001", "HIGH")
    c = by_id(a)
    assert c["QT"].outcome == c["MRK"].outcome == c["DATE"].outcome == c["DIM"].outcome == "pass"
    assert "not proof the scene is authentic" in a.detail


def test_qt_flags_reencoded_tables_under_camera_claim(tmp_path):
    p = tmp_path / "re.jpg"
    e = Image.Exif()
    e[0x010F], e[0x0110], e[0x0131], e[0x0132] = CAM["make"], CAM["model"], "K7PRO-FW 3.1", STAMP
    e.get_ifd(0x8769)[0x9003] = STAMP
    _img().save(p, "JPEG", quality=90, exif=e.tobytes())
    a = jpeg.assess(p)
    assert by_id(a)["QT"].outcome == "flag" and "quality 90" in by_id(a)["QT"].detail
    assert (a.verdict, a.rule_id, a.status) == ("Anomalous", "PRM-IMG-003", "REVIEW")
    assert any(loc.startswith("bytes:") for loc in a.locators)


def test_mrk_flags_app13_editor_residue(tmp_path):
    a = jpeg.assess(insert_app13(camera_jpeg(tmp_path / "ps.jpg")))
    m = by_id(a)["MRK"]
    assert m.outcome == "flag" and "APP13" in m.detail
    assert a.rule_id == "PRM-IMG-003"
    lo, hi = map(int, m.locator.split(":")[1].split("-"))
    assert (tmp_path / "ps.jpg").read_bytes()[lo:lo + 2] == b"\xff\xed"


def test_mrk_flags_editor_software_tag(tmp_path):
    a = jpeg.assess(camera_jpeg(tmp_path / "sw.jpg", software="Adobe Photoshop 25.0"))
    assert by_id(a)["MRK"].outcome == "flag" and "Photoshop" in by_id(a)["MRK"].detail
    assert a.verdict == "Anomalous"


def test_date_modify_before_original_is_conflict(tmp_path):
    a = jpeg.assess(camera_jpeg(tmp_path / "d.jpg", modify="2026:11:06 09:00:00"))
    assert by_id(a)["DATE"].outcome == "flag"
    assert (a.verdict, a.rule_id, a.status) == ("Anomalous", "PRM-IMG-002", "CONFLICT")


@pytest.mark.parametrize("modify, offsets, outcome", [
    # edited 90 minutes after capture, in a zone 5 h 30 m behind: earlier wall clock, later instant
    ("2026:11:07 06:00:00", ("+05:30", "+00:00"), "info"),
    # same zones and earlier: still impossible
    ("2026:11:07 09:00:00", ("+05:30", "+05:30"), "flag"),
    # only one offset recorded: the two dates are read as the same clock, as before
    ("2026:11:07 06:00:00", ("+05:30", None), "flag"),
])
def test_date_check_compares_instants_when_both_offsets_are_recorded(tmp_path, modify, offsets, outcome):
    p = camera_jpeg(tmp_path / "tz.jpg", original="2026:11:07 10:00:00", modify=modify, offsets=offsets)
    a = jpeg.assess(p)
    assert by_id(a)["DATE"].outcome == outcome, by_id(a)["DATE"].detail
    assert (a.status == "CONFLICT") == (outcome == "flag")


def test_date_modify_after_original_is_info_not_flag(tmp_path):
    a = jpeg.assess(camera_jpeg(tmp_path / "d2.jpg", modify="2026:11:08 09:00:00"))
    assert by_id(a)["DATE"].outcome == "info" and a.verdict == "Consistent"


def test_dim_flags_non_native_size(tmp_path):
    a = jpeg.assess(camera_jpeg(tmp_path / "crop.jpg", size=(1600, 1000)))
    assert by_id(a)["DIM"].outcome == "flag" and a.rule_id == "PRM-IMG-003"
    a2 = jpeg.assess(camera_jpeg(tmp_path / "portrait.jpg", size=(1200, 1600)))
    assert by_id(a2)["DIM"].outcome == "pass"


def test_msg_reencode_is_inconclusive_false_alarm_not_anomalous(tmp_path):
    p = tmp_path / "wa.jpg"
    _img((1280, 960)).save(p, "JPEG", quality=70)
    a = jpeg.assess(p)
    assert by_id(a)["MSG"].outcome == "info"
    assert (a.verdict, a.rule_id, a.status) == ("Inconclusive", "PRM-IMG-004", "REVIEW")
    assert "nothing here indicates editing" in a.detail


def test_msg_not_matched_when_too_large_or_quality_out_of_range(tmp_path):
    p = tmp_path / "big.jpg"
    _img((2400, 1800)).save(p, "JPEG", quality=70)
    assert by_id(jpeg.assess(p))["MSG"].outcome == "na"
    p2 = tmp_path / "q95.jpg"
    _img((1280, 960)).save(p2, "JPEG", quality=95)
    a = jpeg.assess(p2)
    assert by_id(a)["MSG"].outcome == "na"
    assert (a.rule_id, a.status) == ("PRM-IMG-006", "INSUFFICIENT_DATA")


def test_stripped_exif_with_camera_tables(tmp_path):
    a = jpeg.assess(camera_jpeg(tmp_path / "strip.jpg", exif=False))
    assert (a.verdict, a.rule_id, a.status) == ("Inconclusive", "PRM-IMG-005", "REVIEW")
    assert by_id(a)["QT"].outcome == "info"


def test_unknown_camera_is_insufficient_data(tmp_path):
    a = jpeg.assess(camera_jpeg(tmp_path / "u.jpg", make="Acme", model="Z1"))
    assert (a.verdict, a.rule_id, a.status) == ("Inconclusive", "PRM-IMG-007", "INSUFFICIENT_DATA")


def test_ijg_quality_recognises_standard_tables(tmp_path):
    for q in (50, 70, 85):
        p = tmp_path / f"q{q}.jpg"
        _img((64, 64)).save(p, "JPEG", quality=q)
        assert jpeg.ijg_quality(jpeg.facts(p).qtables) == q
    assert jpeg.ijg_quality({0: CAM["qtables"]["luma"], 1: CAM["qtables"]["chroma"]}) is None


# THM: ExifTool is an external binary; the comparison logic is tested with its output stubbed.
class _Run:
    def __init__(self, out):
        self.stdout = out


def _thumb(im):
    b = io.BytesIO()
    im.resize((160, 120)).save(b, "JPEG")
    return b.getvalue()


def test_thm_na_without_exiftool(tmp_path):
    c = jpeg.thumbnail_check(camera_jpeg(tmp_path / "t.jpg"))
    assert c.outcome == "na" and "ExifTool" in c.detail


def test_thm_pass_and_flag(tmp_path, monkeypatch):
    p = camera_jpeg(tmp_path / "t.jpg")
    monkeypatch.setattr(jpeg, "exiftool_path", lambda: "exiftool")
    monkeypatch.setattr(jpeg.subprocess, "run", lambda *a, **k: _Run(_thumb(Image.open(p))))
    assert jpeg.thumbnail_check(p).outcome == "pass"
    changed = Image.open(p).copy()
    ImageDraw.Draw(changed).rectangle([0, 0, 1600, 700], fill=(255, 255, 255))
    monkeypatch.setattr(jpeg.subprocess, "run", lambda *a, **k: _Run(_thumb(changed)))
    c = jpeg.thumbnail_check(p)
    assert c.outcome == "flag" and "changed after the thumbnail" in c.detail
    monkeypatch.setattr(jpeg.subprocess, "run", lambda *a, **k: _Run(b""))
    assert jpeg.thumbnail_check(p).outcome == "na"


# ------------------------------------------------------------------ PDF
DOC = dict(title="Investor Agreement", producer="Kestrel DocSign 2.1", creator_tool="Kestrel DocSign 2.1",
           created_pdf="D:20261106184000+05'30'", created_xmp="2026-11-06T18:40:00+05:30", signer="Signer")
LINES = ["INVESTOR AGREEMENT", "Lock-in period: 21 days"]


def _signed():
    return pdfgen.signed_document(lines=LINES, **DOC)


def test_pdf_signed_untouched_is_consistent(tmp_path):
    p = tmp_path / "s.pdf"
    p.write_bytes(_signed())
    a = pdf.assess(p)
    assert (a.verdict, a.rule_id, a.status) == ("Consistent", "PRM-PDF-001", "HIGH")
    c = by_id(a)
    assert c["REV"].outcome == c["SIG"].outcome == c["PRD"].outcome == c["DTS"].outcome == "pass"
    assert "not checked" in a.detail
    assert c["XRF"].outcome == "pass"


def test_pdf_with_damaged_structure_is_not_rated_consistent(tmp_path):
    # The reader rebuilds a broken cross-reference table without complaint; every other check then
    # passes on its reconstruction. The repair itself must stop a "Consistent / HIGH" verdict.
    data = _signed()
    for name, bad in (("noxref", data.replace(b"startxref", b"startxxxx").replace(b"xref", b"xxxx")),
                      ("offset", re.sub(rb"startxref\s+\d+", b"startxref\n12", data))):
        p = tmp_path / f"{name}.pdf"
        p.write_bytes(bad)
        a = pdf.assess(p)
        assert (a.verdict, a.rule_id, a.status) == ("Anomalous", "PRM-PDF-005", "REVIEW"), name
        assert by_id(a)["XRF"].outcome == "flag" and "repair" in a.detail


def test_pdf_edit_after_signing_is_conflict_with_text_diff(tmp_path):
    signed = _signed()
    p = tmp_path / "e.pdf"
    p.write_bytes(pdfgen.edit_after_signing(
        signed, lines=["INVESTOR AGREEMENT", "Lock-in period: 365 days"], title=DOC["title"],
        producer="QuickPDF Editor 4.0", creator_tool=DOC["creator_tool"], created_pdf=DOC["created_pdf"],
        modified_pdf="D:20261108221500+05'30'"))
    a = pdf.assess(p)
    assert (a.verdict, a.rule_id, a.status) == ("Anomalous", "PRM-PDF-002", "CONFLICT")
    c = by_id(a)
    assert c["REV"].outcome == "info" and c["SIG"].outcome == "flag"
    assert c["PRD"].outcome == "flag" and c["DTS"].outcome == "flag"
    assert "-Lock-in period: 21 days" in c["DIF"].detail and "+Lock-in period: 365 days" in c["DIF"].detail
    lo, hi = map(int, c["SIG"].locator.split(":")[1].split("-"))
    assert lo == len(signed) and hi == p.stat().st_size - 1


def test_pdf_byte_range_not_from_zero_flags(tmp_path):
    data = _signed()
    m = re.search(rb"/ByteRange \[0 ", data)
    p = tmp_path / "br.pdf"
    p.write_bytes(data[:m.start()] + b"/ByteRange [9 " + data[m.end():])
    a = pdf.assess(p)
    assert by_id(a)["SIG"].outcome == "flag" and a.status == "CONFLICT"


def _unsigned(producer_info, producer_xmp, mod_info="D:20261106184000+05'30'",
              mod_xmp="2026-11-06T18:40:00+05:30"):
    objs = {
        1: b"<< /Type /Catalog /Pages 2 0 R /Metadata 5 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R >>",
        4: pdfgen.stream_obj(pdfgen.text_stream(["x"])),
        5: pdfgen.stream_obj(pdfgen.xmp_packet(producer_xmp, mod_xmp, mod_xmp, producer_xmp),
                             "/Type /Metadata /Subtype /XML "),
        6: f"<< /Producer ({producer_info}) /Creator ({producer_xmp}) /ModDate ({mod_info}) >>".encode(),
    }
    return pdfgen.build(objs, root=1, info=6)


def test_pdf_unsigned_clean_is_insufficient_data(tmp_path):
    p = tmp_path / "u.pdf"
    p.write_bytes(_unsigned("Tool A", "Tool A"))
    a = pdf.assess(p)
    assert (a.verdict, a.rule_id, a.status) == ("Inconclusive", "PRM-PDF-004", "INSUFFICIENT_DATA")
    assert by_id(a)["SIG"].outcome == "na"


def test_pdf_producer_mismatch_is_review(tmp_path):
    p = tmp_path / "prd.pdf"
    p.write_bytes(_unsigned("Tool B", "Tool A"))
    a = pdf.assess(p)
    assert by_id(a)["PRD"].outcome == "flag" and by_id(a)["DTS"].outcome == "pass"
    assert (a.verdict, a.rule_id, a.status) == ("Anomalous", "PRM-PDF-003", "REVIEW")


def test_pdf_moddate_tolerance(tmp_path):
    p = tmp_path / "dts.pdf"
    p.write_bytes(_unsigned("Tool A", "Tool A", mod_info="D:20261106184045+05'30'"))
    assert by_id(pdf.assess(p))["DTS"].outcome == "pass"          # 45 s: within tolerance
    p.write_bytes(_unsigned("Tool A", "Tool A", mod_info="D:20261106185000+05'30'"))
    assert by_id(pdf.assess(p))["DTS"].outcome == "flag"          # 10 min


def test_pdf_date_parsing_keeps_offset():
    d = pdf.pdf_date("D:20261106184000+05'30'")
    assert d.utcoffset().total_seconds() == 19800 and d.hour == 18
    assert pdf.pdf_date("D:2026") .year == 2026 and pdf.pdf_date("junk") is None


# ------------------------------------------------------------------ demo case
@pytest.fixture(scope="module")
def demo():
    conn = store.connect(":memory:")
    ingest_folder(conn, EXHIBITS, case_id="T")
    return conn


def test_demo_verdicts_match_ground_truth(demo):
    got = {}
    for f in demo.execute("SELECT status, basis_json FROM findings WHERE module='pramaan'"):
        b = json.loads(f["basis_json"])
        got[b["file"].replace("\\", "/")] = (b["verdict"], f["status"])
    for name, exp in TRUTH["pramaan"].items():
        verdict, status = got[name]
        assert exp["expected"] in (verdict, status), (name, got[name], exp)
    assert got["agreement.pdf"] == ("Anomalous", "CONFLICT")


def test_demo_false_alarm_cites_whatsapp_sender(demo):
    f = demo.execute("SELECT id, rule_id, detail FROM findings WHERE module='pramaan'"
                     " AND title LIKE 'IMG_0408%'").fetchone()
    assert f["rule_id"] == "PRM-IMG-004" and "sent by" in f["detail"]
    msg = demo.execute("SELECT e.kind FROM finding_events fe JOIN events e ON e.id=fe.event_id"
                       " WHERE fe.finding_id=? AND e.kind='MESSAGE'", (f["id"],)).fetchall()
    assert msg


def test_every_pramaan_finding_cited_and_no_banned_words(demo):
    rows = demo.execute("SELECT id, title, detail, basis_json FROM findings WHERE module='pramaan'").fetchall()
    assert len(rows) == len(TRUTH["pramaan"])
    for r in rows:
        assert demo.execute("SELECT count(*) FROM finding_refs WHERE finding_id=?", (r["id"],)).fetchone()[0] > 0
        assert "fake" not in (r["title"] + r["detail"] + r["basis_json"]).lower()


def test_rerun_replaces_not_duplicates(demo):
    from samay.pramaan import run

    before = demo.execute("SELECT count(*) FROM findings WHERE module='pramaan'").fetchone()[0]
    refs = demo.execute("SELECT count(*) FROM source_refs WHERE extractor='pramaan'").fetchone()[0]
    run.run(demo, "T")
    assert demo.execute("SELECT count(*) FROM findings WHERE module='pramaan'").fetchone()[0] == before
    assert demo.execute("SELECT count(*) FROM source_refs WHERE extractor='pramaan'").fetchone()[0] == refs


def test_ui_never_uses_the_word_fake():
    hits = [str(p) for p in (ROOT / "frontend" / "app").rglob("*.ts*")
            if "fake" in p.read_text(encoding="utf-8").lower()]
    assert hits == []


def test_truncated_jpeg_is_not_rated_a_camera_original(tmp_path):
    # Every other check reads the headers only, which survive when the picture data is cut off.
    p = camera_jpeg(tmp_path / "t.jpg")
    assert jpeg.assess(p).rule_id == "PRM-IMG-001"
    p.write_bytes(p.read_bytes()[: p.stat().st_size // 2])
    a = jpeg.assess(p)
    assert (a.verdict, a.rule_id, a.status) == ("Anomalous", "PRM-IMG-008", "REVIEW")
    assert by_id(a)["STR"].outcome == "flag" and "End Of Image" in a.detail


def test_unreadable_exif_is_reported_as_damaged_not_removed(tmp_path):
    p = camera_jpeg(tmp_path / "e.jpg")
    data = p.read_bytes()
    app1 = next(s for s in jpeg.segments(data) if s[0] == "APP1")
    p.write_bytes(data[:app1[1] + 2] + b"\x00\x00" + data[app1[1] + 4:])  # EXIF length field zeroed
    a = jpeg.assess(p)
    assert a.rule_id == "PRM-IMG-008", (a.rule_id, a.title)
    assert "removed" not in a.title.lower() and "damaged" in by_id(a)["STR"].detail
