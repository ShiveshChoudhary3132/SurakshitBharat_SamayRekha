"""Daylight saving: ambiguous (repeated) and nonexistent (skipped) local times."""
from datetime import datetime

from samay.db import store
from samay.model import Event, SourceRef
from samay.rules import checks
from samay.tz.resolver import HALF_WIDTH_MS, resolve

LONDON = "Europe/London"
HOUR = 3_600_000


def test_ambiguous_fall_back_time_keeps_both_readings():
    r = resolve(datetime(2026, 10, 25, 1, 30), declared_zone=LONDON)
    assert r.dst == "ambiguous" and r.provenance_class == "TZ_INFERRED"
    bst = int(datetime.fromisoformat("2026-10-25T00:30:00+00:00").timestamp() * 1000)  # 01:30 BST
    gmt = bst + HOUR                                                                   # 01:30 GMT
    assert r.interval.lower <= bst - HALF_WIDTH_MS["TZ_INFERRED"] and r.interval.upper >= gmt + HALF_WIDTH_MS["TZ_INFERRED"]
    assert "occurs twice" in r.transform and r.payload()["dst"] == "ambiguous"


def test_nonexistent_spring_forward_time_is_marked():
    r = resolve(datetime(2026, 3, 29, 1, 30), declared_zone=LONDON)
    assert r.dst == "nonexistent" and "does not exist" in r.transform


def test_ordinary_times_and_fixed_offsets_are_untouched():
    r = resolve(datetime(2026, 7, 1, 12, 0), declared_zone=LONDON)
    assert r.dst is None and "dst" not in r.payload()
    assert r.interval.upper - r.interval.lower == 2 * HALF_WIDTH_MS["TZ_INFERRED"]
    assert resolve(datetime(2026, 3, 29, 1, 30), declared_zone="+04:00").dst is None
    assert resolve(datetime(2026, 3, 29, 1, 30)).dst is None  # naive IST: India has no DST


def _conn_with(local):
    c = store.connect(":memory:")
    sid = store.insert_source(c, sha256="a" * 64, file_name="log.txt", mime=None, size_bytes=1,
                              registered_by="t", tech_profile={"path": "log.txt"})
    r = resolve(local, declared_zone=LONDON)
    store.insert_event(c, Event(case_id="T", raw_timestamp=f"{local:%Y-%m-%d %H:%M}", tz_declaration=LONDON,
                                provenance_class=r.provenance_class, utc_lower=r.interval.lower,
                                utc_upper=r.interval.upper, kind="MESSAGE", device_label="handset",
                                payload=r.payload(), source_ref=SourceRef(sid, "row:1", "t", "1")))
    return c


def test_rule_fires_on_a_skipped_time_only():
    hits = checks.dst_nonexistent(_conn_with(datetime(2026, 3, 29, 1, 30)), "T", {})
    assert len(hits) == 1 and hits[0].basis["zone"] == LONDON
    assert checks.dst_nonexistent(_conn_with(datetime(2026, 10, 25, 1, 30)), "T", {}) == []


def test_rule_explains_why_it_cannot_run_without_named_zones():
    c = store.connect(":memory:")
    assert "no file names a time zone" in checks.dst_nonexistent(c, "T", {})
