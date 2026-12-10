"""Research-backed upgrades: clock-model checks, PDF objects after signing, ledger checkpoints,
Section 63 clause mapping, digits-only IMEI re-read."""
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from samay import custody
from samay.clock import modelcheck
from samay.db import store
from samay.ingest import ingest_folder
from samay.pramaan import pdf as ppdf
from samay.seizure import imei, ocr

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "data" / "case_DEMO-01" / "exhibits"
sys.path.insert(0, str(ROOT / "data" / "gen"))
import pdfgen  # noqa: E402

HOUR = 3_600_000


# ------------------------------------------------------------------ clock model checks
def _rows(offsets, sigma=400.0, span_h=10.0):
    n = len(offsets)
    return [{"anchor": {"id": i + 1}, "t": i * span_h * HOUR / (n - 1), "o": float(o), "s": sigma}
            for i, o in enumerate(offsets)]


def test_constant_clock_raises_nothing():
    rows = _rows([190_000 + d for d in (120, -80, 30, -150, 60, 10, -40, 90)])
    assert not modelcheck.drift(rows)["flag"] and not modelcheck.step(rows)["flag"]


def test_drifting_clock_is_flagged_with_its_rate():
    rate = 50e-6  # 50 ppm
    rows = _rows([190_000 + rate * (i * 10 * HOUR / 7) for i in range(8)])
    d = modelcheck.drift(rows)
    assert d["flag"] and abs(d["rate_ppm"] - 50) < 1


def test_drift_needs_four_anchors():
    assert modelcheck.drift(_rows([0, 5_000, 10_000])) is None


def test_clock_reset_is_flagged_as_a_step_not_drift_only():
    rows = _rows([190_000] * 5 + [250_000] * 5)
    st = modelcheck.step(rows)
    assert st["flag"] and abs(st["jump_ms"] - 60_000) < 1 and st["split_after_anchor"] == 5


def test_zone_shaped_offsets():
    assert modelcheck.zone_shaped(5.5 * HOUR + 12_000, 2_000)["flag"]          # +5:30 and 12 s
    assert modelcheck.zone_shaped(-HOUR + 40_000, 1_500)["flag"]               # -1:00 and 40 s
    assert modelcheck.zone_shaped(190_000, 1_500) is None                       # +3 m 10 s: ordinary skew
    assert not modelcheck.zone_shaped(27 * 60_000, 1_500)["flag"]               # 27 min: 3 min off a quarter
    assert modelcheck.zone_shaped(-(14 * 60_000 + 22_000), 1_900) is None      # DVR -14 m 22 s: under 15 min


def test_demo_clocks_pass_the_model_checks():
    c = store.connect(":memory:")
    rep = ingest_folder(c, DEMO, case_id="D")
    mc = next(s for s in rep.steps if s.get("step") == "skew")["model_checks"]
    assert set(mc) >= {"handset", "camera", "dvr"}
    assert c.execute("SELECT COUNT(*) FROM findings WHERE module='clock'").fetchone()[0] == 0


# ------------------------------------------------------------------ PDF: objects written after signing
def test_post_sign_objects_names_replaced_page_content():
    a = ppdf.assess(DEMO / "agreement.pdf")
    obj = next(c for c in a.checks if c.id == "OBJ")
    assert obj.outcome == "flag" and "page content obj 4 replaced" in obj.detail
    clean = ppdf.assess(DEMO / "WA_media" / "agreement.pdf")
    assert not any(c.id == "OBJ" for c in clean.checks)


def _certified(p: int) -> bytes:
    objs = {
        1: b"<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [5 0 R] /SigFlags 3 >> /Perms << /DocMDP 7 0 R >> >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Annots [5 0 R] >>",
        4: pdfgen.stream_obj(pdfgen.text_stream(["certified"])),
        5: b"<< /Type /Annot /Subtype /Widget /FT /Sig /T (Sig1) /Rect [0 0 0 0] /P 3 0 R /V 7 0 R >>",
        7: (b"<< /Type /Sig /Filter /Adobe.PPKLite " + pdfgen.BR_PLACEHOLDER + b" /Contents <"
            + b"0" * (pdfgen.CONTENTS_BYTES * 2) + b"> /M (D:20261106184000+05'30') /Name (Signer)"
            + f" /Reference [<< /Type /SigRef /TransformMethod /DocMDP /TransformParams << /P {p} /V /1.2 >> >>] >>".encode()),
        6: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        8: b"<< /Producer (x) >>",
    }
    signed = pdfgen.sign_placeholder(pdfgen.build(objs, root=1, info=8), seed=str(p))
    note = {10: b"<< /Type /Annot /Subtype /FreeText /Rect [50 50 300 90] /Contents (added later) /P 3 0 R >>",
            3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Annots [5 0 R 10 0 R] >>"}
    return pdfgen.append_update(signed, note, root=1, info=8, size=11)


@pytest.mark.parametrize("p,flag", [(1, True), (2, True), (3, False)])
def test_docmdp_permission_decides_whether_an_added_annotation_is_allowed(tmp_path, p, flag):
    f = tmp_path / f"cert{p}.pdf"
    f.write_bytes(_certified(p))
    obj = next(c for c in ppdf.assess(f).checks if c.id == "OBJ")
    assert f"DocMDP P={p}" in obj.detail and "annotation obj 10 added" in obj.detail
    assert (obj.outcome == "flag") is flag


# ------------------------------------------------------------------ ledger checkpoints
@pytest.fixture
def ledger():
    c = store.connect(":memory:")
    for i in range(5):
        with c:
            custody.append(c, target_type="CASE", target_id=0, reviewer="t", action="NOTE", reason=str(i))
    return c


def test_checkpoint_matches_then_catches_truncation_and_rebuild(ledger):
    v = custody.verify(ledger, rehash_files=False)
    cp = f"{v.head_id}:{v.head_hash[:16]}"
    assert v.ok and custody.verify(ledger, rehash_files=False, checkpoint=cp).ok
    with ledger:  # cut the last entry off: the chain alone still verifies
        ledger.execute("DELETE FROM reviews WHERE id = 5")
    assert custody.verify(ledger, rehash_files=False).ok
    t = custody.verify(ledger, rehash_files=False, checkpoint=cp)
    assert not t.ok and "truncated" in t.problem
    with ledger:  # rebuild: same length, different content
        custody.append(ledger, target_type="CASE", target_id=0, reviewer="t", action="NOTE", reason="forged")
    r = custody.verify(ledger, rehash_files=False, checkpoint=cp)
    assert not r.ok and "rewritten" in r.problem


def test_bad_checkpoint_text_is_refused(ledger):
    with pytest.raises(ValueError):
        custody.verify(ledger, rehash_files=False, checkpoint="5:abc")


def test_standalone_verifier_expect_head(tmp_path):
    from samay.sakshya import export
    c = store.connect(":memory:")
    ingest_folder(c, DEMO, case_id="E")
    out = export.build(c, "E", tmp_path, reviewer="IO")
    z = tmp_path / out["name"] if not Path(out["name"]).is_absolute() else Path(out["name"])
    if not z.is_file():
        z = next(tmp_path.rglob("*.zip"))
    d = tmp_path / "x"
    zipfile.ZipFile(z).extractall(d)
    rows = [json.loads(x) for x in (d / "ledger.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    head = f"{rows[-1]['id']}:{rows[-1]['entry_hash'][:16]}"
    run = lambda *a: subprocess.run([sys.executable, str(d / "verify_ledger.py"), *a], cwd=d,  # noqa: E731
                                    capture_output=True, text=True, encoding="utf-8")
    ok = run("--expect-head", head)
    assert ok.returncode == 0 and "checkpoint" in ok.stdout
    later = run("--expect-head", f"{rows[-1]['id'] + 3}:{'0' * 16}")
    assert later.returncode == 1 and "truncated" in later.stdout


# ------------------------------------------------------------------ Section 63 mapping
def test_section63_conditions_sit_under_63_4_c():
    import yaml
    items = {i["id"]: i for i in yaml.safe_load((ROOT / "backend" / "samay" / "sakshya" / "checklist.yaml")
                                                .read_text(encoding="utf-8"))["items"]}
    for k in ("S63-REGULAR-USE", "S63-CLOCK", "S63-INTEGRITY", "S63-SIGNATORY"):
        assert "63(4)(c)" in items[k]["clause"], k
    assert "Part B" in items["S63-SIGNATORY"]["clause"]


# ------------------------------------------------------------------ OCR: digits
def test_devanagari_digits_map_to_ascii_and_nothing_else_does():
    assert imei.normalise("३५९१७४०६२१८८४३८") == "359174062188438"
    assert imei.normalise("35917406218843O") is None


@pytest.mark.skipif(ocr.tesseract_path() is None, reason="Tesseract not installed")
def test_imei_second_reading_agrees_on_the_demo_memo():
    c = store.connect(":memory:")
    rep = ingest_folder(c, DEMO, case_id="S")
    checks = next(s for s in rep.steps if s.get("step") == "seizure")["memos"]["seizure_memo.pdf"]
    assert all(x["second_reading"] == x["imei"] for x in checks)
    assert c.execute("SELECT COUNT(*) FROM findings WHERE rule_id='SEZ-IMEI-OCR'").fetchone()[0] == 0
    f = c.execute("SELECT detail FROM findings WHERE rule_id='SEZ-IMEI-001'").fetchone()
    assert "same digits" in f["detail"]


def test_disagreeing_readings_raise_review(tmp_path, monkeypatch):
    from samay.seizure import memo
    if ocr.tesseract_path() is None:
        pytest.skip("Tesseract not installed")
    real = memo.second_reading
    monkeypatch.setattr(memo, "second_reading",
                        lambda path, x, sha: "359174062188438" if "IMEI 1" in x.text else real(path, x, sha))
    d = tmp_path / "ex"
    d.mkdir()
    (d / "seizure_memo.pdf").write_bytes((DEMO / "seizure_memo.pdf").read_bytes())
    c = store.connect(":memory:")
    ingest_folder(c, d, case_id="Q")
    f = c.execute("SELECT * FROM findings WHERE rule_id='SEZ-IMEI-OCR'").fetchall()
    assert len(f) == 1 and f[0]["status"] == "REVIEW"  # only IMEI 1 differs


# ------------------------------------------------------------------ seeded clock-fault scenarios
def test_clock_scenarios_regression():
    from samay.clock import scenarios
    k = scenarios.run()["kinds"]
    assert k["constant"]["false_alarm_pct"] <= 2.0
    for kind in ("drift", "step", "zone", "bad_anchor"):
        assert k[kind]["detectable"] >= 50 and k[kind]["recall_pct"] >= 90.0, kind
        assert k[kind]["also_flagged_other"] <= 0.1 * k[kind]["detectable"], kind


def test_clock_scenarios_are_deterministic():
    from samay.clock import scenarios
    assert scenarios.run(per_kind=20) == scenarios.run(per_kind=20)


def test_drift_and_step_are_not_both_reported():
    rows = _rows([190_000 + 50e-6 * (i * 10 * HOUR / 9) for i in range(10)], sigma=200)
    best, alt = modelcheck.choose(modelcheck.drift(rows), modelcheck.step(rows))
    assert best == "drift"
    rows = _rows([190_000] * 6 + [260_000] * 6)
    assert modelcheck.choose(modelcheck.drift(rows), modelcheck.step(rows))[0] == "step"


def test_one_wrong_precise_anchor_is_named():
    rows = _rows([190_000 + d for d in (300, -500, 800, -200, 100, -700, 400, 0)], sigma=17_400)
    rows.append({"anchor": {"id": 99}, "t": 5 * HOUR, "o": 190_000 + 90_000, "s": 408.0})
    inf = modelcheck.influence(rows)
    assert inf["flag"] and inf["anchor"] == 99 and inf["z"] > 3.5


def test_a_dominant_but_agreeing_anchor_is_not_flagged():
    rows = _rows([190_000 + d for d in (3000, -5000, 8000, -2000, 1000, -7000, 4000, 0)], sigma=17_400)
    rows.append({"anchor": {"id": 99}, "t": 5 * HOUR, "o": 190_150, "s": 408.0})
    assert not modelcheck.influence(rows)["flag"]


# ------------------------------------------------------------------ PDF: shadow-attack traces
def _shd(tmp_path, data, name):
    f = tmp_path / name
    f.write_bytes(data)
    return next(c for c in ppdf.assess(f).checks if c.id == "SHD")


def test_shadow_check_passes_an_ordinary_annotation_update(tmp_path):
    assert _shd(tmp_path, _certified(3), "ok.pdf").outcome == "pass"


def test_shadow_check_flags_an_object_whose_type_changes_after_signing(tmp_path):
    signed = _certified(3)
    # hide variant: the font object (6) is redefined after signing as something else entirely
    data = pdfgen.append_update(signed, {6: b"<< /Type /XObject /Subtype /Form /BBox [0 0 595 842] >>"},
                                root=1, info=8, size=11)
    s = _shd(tmp_path, data, "hide.pdf")
    assert s.outcome == "flag" and "obj 6 was Font/Type1 when signed, is XObject/Form now" in s.detail and "obj 10" not in s.detail


def test_shadow_check_flags_a_duplicate_definition_inside_the_signed_bytes(tmp_path):
    data = bytearray(_certified(3))
    i = data.index(b"6 0 obj")
    j = data.index(b"endobj", i) + len(b"endobj")
    dup = bytes(data[i:j]).replace(b"Helvetica", b"Courier  ")
    k = data.index(b"8 0 obj")
    data[k:k] = dup + b"\n"  # an unreferenced second copy of obj 6, inside the signed range
    s = _shd(tmp_path, bytes(data), "dup.pdf")
    assert "defined twice" in s.detail
