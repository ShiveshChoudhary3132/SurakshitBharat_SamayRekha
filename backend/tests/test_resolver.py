from datetime import datetime, timedelta, timezone

import pytest

from samay.intervals import HOUR, MINUTE
from samay.tz.resolver import AMBER_CLASSES, resolve

NAIVE = datetime(2026, 11, 7, 10, 0)
IST_EPOCH = int(datetime(2026, 11, 7, 10, 0, tzinfo=timezone(timedelta(hours=5, minutes=30))).timestamp() * 1000)


def test_utc_explicit_is_a_point():
    r = resolve(datetime(2026, 11, 7, 4, 30, tzinfo=timezone.utc))
    assert r.provenance_class == "UTC_EXPLICIT" and r.interval.width == 0
    assert r.interval.lower == IST_EPOCH


def test_offset_explicit_minute_resolution_is_60s():
    r = resolve(datetime.fromisoformat("2026-11-07T10:00+05:30"), resolution_ms=60_000)
    assert r.provenance_class == "OFFSET_EXPLICIT" and r.tz_declaration == "+05:30"
    assert (r.interval.lower, r.interval.upper) == (IST_EPOCH, IST_EPOCH + MINUTE)


def test_tz_inferred_from_declared_zone():
    r = resolve(NAIVE, declared_zone="Asia/Kolkata")
    assert r.provenance_class == "TZ_INFERRED" and r.interval.width == 2 * HOUR
    assert r.reading_ms == IST_EPOCH


def test_naive_assumed_ist_is_flagged_not_coerced():
    r = resolve(NAIVE)
    assert r.provenance_class == "NAIVE_ASSUMED_IST" and r.tz_declaration is None
    assert r.interval.width == 4 * HOUR and "ASSUMED" in r.transform
    assert r.provenance_class in AMBER_CLASSES


def test_unknown_is_28_hours_wide():
    r = resolve(NAIVE, assume_ist=False)
    assert r.provenance_class == "UNKNOWN" and r.interval.width == 28 * HOUR


def test_bad_rounding_rejected():
    with pytest.raises(ValueError):
        resolve(NAIVE, rounding="ceil")
