import json
from datetime import datetime
from pathlib import Path

import pytest

from samay.adapters.dvr import DvrAdapter
from samay.adapters.whatsapp import WhatsAppAdapter
from samay.intervals import HOUR, Interval, gap_lower_bound, overlaps, strictly_before
from samay.tz.resolver import resolve_naive

ROOT = Path(__file__).resolve().parents[2]
CASE_DIR = ROOT / "data" / "case_DEMO-01"
EXHIBITS = CASE_DIR / "exhibits"
TRUTH = json.loads((CASE_DIR / "ground_truth.json").read_text(encoding="utf-8"))


def test_strictly_before_needs_whole_interval():
    assert strictly_before(Interval(0, 10), Interval(11, 20))
    assert not strictly_before(Interval(0, 10), Interval(10, 20))  # touching = cannot tell
    assert not strictly_before(Interval(0, 15), Interval(10, 20))
    assert overlaps(Interval(0, 15), Interval(10, 20))


def test_widen_and_gap():
    iv = Interval(100, 200).widen(50)
    assert (iv.lower, iv.upper) == (50, 250)
    assert gap_lower_bound(Interval(0, 10), Interval(30, 40)) == 20
    with pytest.raises(ValueError):
        Interval(5, 1)


def test_naive_time_is_never_silently_ist():
    r = resolve_naive(datetime(2026, 11, 7, 10, 0))
    assert r.provenance_class == "NAIVE_ASSUMED_IST"
    assert r.interval.width == 4 * HOUR
    assert "ASSUMED" in r.transform


def _parse(adapter, name):
    path = EXHIBITS / name
    head = path.read_text(encoding="utf-8")[:4096]
    assert adapter.sniff(path, head)
    return list(adapter.parse(path, source_id=1, case_id="T"))


def test_whatsapp_parses_every_message_with_multiline_body():
    evs = _parse(WhatsAppAdapter(), "WA_chat_export.txt")
    truth = [e for e in TRUTH["events"] if e["exhibit"] == "WA_chat_export.txt"]
    assert len(evs) == len(truth)
    assert {e.source_ref.locator.split(":")[1].split("-")[0] for e in evs} == \
           {str(t["row"]) for t in truth}
    multi = [e for e in evs if e.source_ref.locator.startswith("rows:")]
    assert multi and "IFSC" in multi[0].payload["text"]
    assert all(e.tz_declaration is None and e.provenance_class == "NAIVE_ASSUMED_IST" for e in evs)


def test_dvr_parses_motion_only_and_keeps_corr_id():
    evs = _parse(DvrAdapter(), "DVR_events.log")
    truth = [e for e in TRUTH["events"] if e["exhibit"] == "DVR_events.log"]
    assert len(evs) == len(truth)
    assert all(e.kind == "DVR_MOTION" for e in evs)
    assert any(e.payload.get("corr") == "SR-CORR-0402" for e in evs)


def test_adapters_do_not_claim_each_others_files():
    wa, dvr = EXHIBITS / "WA_chat_export.txt", EXHIBITS / "DVR_events.log"
    assert not DvrAdapter().sniff(wa, wa.read_text(encoding="utf-8")[:4096])
    assert not WhatsAppAdapter().sniff(dvr, dvr.read_text(encoding="utf-8")[:4096])


def test_whatsapp_long_unbroken_token_is_read_in_linear_time(tmp_path):
    # A pasted blob or URL with no spaces made the attachment search quadratic (1 MB: ~40 min,
    # holding the API's request lock). 200 k characters took ~90 s; it must now be instant.
    import time
    p = tmp_path / "WA_chat_export.txt"
    p.write_text("07/11/26, 09:15 - Neha: see " + "x" * 200_000 + "\n"
                 "07/11/26, 09:16 - Neha: IMG_0408.jpg (file attached)\n", encoding="utf-8")
    t = time.perf_counter()
    evs = list(WhatsAppAdapter().parse(p, source_id=1, case_id="T"))
    assert time.perf_counter() - t < 5
    assert len(evs) == 2 and evs[1].payload.get("attachment") == "IMG_0408.jpg"


@pytest.mark.parametrize("damage", [b"\x00", b"\xff\xfe"])
def test_dvr_motion_line_that_cannot_be_read_fails_the_file_not_silently(tmp_path, damage):
    # Like every other reader: a damaged row fails the file (PARSE_FAILED, hash kept, red banner),
    # it is never just left out of the timeline.
    src = (Path(__file__).resolve().parents[2] / "data" / "case_DEMO-01" / "exhibits" / "DVR_events.log").read_bytes()
    lines = src.split(b"\n")
    i = next(k for k, ln in enumerate(lines) if b"MOTION_START" in ln)
    lines[i] = lines[i].replace(b" CH", b" " + damage + b"CH", 1)  # between fields, as the fuzz found
    p = tmp_path / "DVR_events.log"
    p.write_bytes(b"\n".join(lines))
    with pytest.raises(ValueError, match=f"line {i + 1}: MOTION_START"):
        list(DvrAdapter().parse(p, source_id=1, case_id="T"))
