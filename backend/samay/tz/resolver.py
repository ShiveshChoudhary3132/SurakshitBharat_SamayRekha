"""Timezone provenance resolver: every timestamp gets one of five classes and an interval.

| class              | when                                          | zone half-width |
|--------------------|-----------------------------------------------|-----------------|
| UTC_EXPLICIT       | file states UTC ('Z', '+00:00', 'UTC')        | 0               |
| OFFSET_EXPLICIT    | file states a numeric offset (+05:30)         | 0               |
| TZ_INFERRED        | no offset on the value, but the file/device   | ±1 h            |
|                    | declares a zone elsewhere (header, settings)  |                 |
| NAIVE_ASSUMED_IST  | no zone anywhere; IST assumed, flagged amber | ±2 h            |
| UNKNOWN            | no zone and no basis to assume one            | ±14 h           |

On top of the zone width, the value's own *resolution* is added: a time printed to the
minute (truncated) means the event happened somewhere in [t, t + 60 s).

Never silently coerce to IST. NAIVE_ASSUMED_IST must stay visibly distinct everywhere.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from samay.intervals import HOUR, Interval

IST = timezone(timedelta(hours=5, minutes=30), "IST")

HALF_WIDTH_MS = {
    "UTC_EXPLICIT": 0,
    "OFFSET_EXPLICIT": 0,
    "TZ_INFERRED": 1 * HOUR,
    "NAIVE_ASSUMED_IST": 2 * HOUR,
    "UNKNOWN": 14 * HOUR,
}
AMBER_CLASSES = {"TZ_INFERRED", "NAIVE_ASSUMED_IST", "UNKNOWN"}


@dataclass(frozen=True)
class Resolved:
    provenance_class: str
    interval: Interval
    reading_ms: int        # best single value for the stated time (centre of resolution window)
    resolution_ms: int
    tz_declaration: str | None
    transform: str         # human-readable description of what was done
    dst: str | None = None  # "ambiguous" (clock went back: the time occurs twice) | "nonexistent" (skipped)

    def payload(self) -> dict:
        out = {"reading_ms": self.reading_ms, "resolution_ms": self.resolution_ms,
               "transform": self.transform}
        if self.dst:
            out["dst"] = self.dst
        return out


def epoch_ms(dt: datetime) -> int:
    return int(round(dt.timestamp() * 1000))


def _res_text(res: int, rounding: str) -> str:
    if res <= 1000:
        return ""
    unit = f"{res // 60000} min" if res % 60000 == 0 else f"{res // 1000} s"
    return f"; printed to {unit} ({'truncated' if rounding == 'floor' else 'rounded'})"


OFFSET_TEXT = re.compile(r"^(?:UTC|GMT)?\s*([+-])(\d{1,2}):?(\d{2})$", re.I)


def zone_from(text: str):
    """'IST' / IANA name / numeric offset such as '+04:00' or 'UTC+04:00' -> tzinfo."""
    t = text.strip()
    if t.upper() in ("IST", "ASIA/KOLKATA", "ASIA/CALCUTTA"):
        return IST
    m = OFFSET_TEXT.match(t)
    if m:
        sign, hh, mm = m.groups()
        off = timedelta(hours=int(hh), minutes=int(mm))
        if off > timedelta(hours=14):
            raise ValueError(f"offset out of range: {text!r}")
        return timezone(off if sign == "+" else -off)
    return ZoneInfo(t)


def resolve(value: datetime, *, resolution_ms: int = 1000, rounding: str = "floor",
            declared_zone: str | None = None, assume_ist: bool = True) -> Resolved:
    """Classify `value` (aware or naive) and build its interval.

    declared_zone: an IANA zone or label the file declares *elsewhere* (header, settings);
                   used only for naive values -> TZ_INFERRED.
    """
    if rounding not in ("floor", "nearest"):
        raise ValueError("rounding must be 'floor' or 'nearest'")
    spread, dst = 0, None
    if value.tzinfo is not None and value.utcoffset() is not None:
        off = value.utcoffset()
        cls = "UTC_EXPLICIT" if off == timedelta(0) else "OFFSET_EXPLICIT"
        decl = value.strftime("%z")
        decl = "UTC" if cls == "UTC_EXPLICIT" else f"{decl[:3]}:{decl[3:]}"
        base = epoch_ms(value)
        how = f"offset {decl} stated in file → UTC"
    elif declared_zone:
        zone = zone_from(declared_zone)
        cls, decl = "TZ_INFERRED", declared_zone
        e0, e1 = epoch_ms(value.replace(tzinfo=zone, fold=0)), epoch_ms(value.replace(tzinfo=zone, fold=1))
        base, spread = min(e0, e1), abs(e0 - e1)
        how = f"no offset on value; file declares zone '{declared_zone}' elsewhere → applied, ±1 h"
        if spread:
            # Same wall-clock reading, two UTC instants: a daylight-saving change in this zone.
            back = datetime.fromtimestamp(e0 / 1000, zone).replace(tzinfo=None, microsecond=0)
            dst = "ambiguous" if back == value.replace(microsecond=0) else "nonexistent"
            how += (f"; {value:%Y-%m-%d %H:%M} occurs twice in {declared_zone} (clocks went back), so both "
                    f"readings, {spread // 60000} min apart, are kept in the interval" if dst == "ambiguous" else
                    f"; {value:%Y-%m-%d %H:%M} does not exist in {declared_zone} (clocks went forward over it): "
                    "the device clock or the stated zone is wrong; both neighbouring readings are kept")
    elif assume_ist:
        spread, dst = 0, None
        cls, decl = "NAIVE_ASSUMED_IST", None
        base = epoch_ms(value.replace(tzinfo=IST))
        how = "no zone in file → ASSUMED IST (UTC+05:30), widened ±2 h, verify"
    else:
        spread, dst = 0, None
        cls, decl = "UNKNOWN", None
        base = epoch_ms(value.replace(tzinfo=timezone.utc))
        how = "no zone and no basis to assume one → read as UTC, widened ±14 h"

    lo, hi = (base, base + resolution_ms) if rounding == "floor" else \
             (base - resolution_ms // 2, base + resolution_ms // 2)
    if resolution_ms <= 1000:
        lo, hi = base, base  # second-precision values are treated as instants
    hi += spread
    hw = HALF_WIDTH_MS[cls]
    return Resolved(cls, Interval(lo - hw, hi + hw), (lo + hi) // 2, resolution_ms, decl,
                    how + _res_text(resolution_ms, rounding), dst)


def resolve_naive(local: datetime, *, assume_ist: bool = True, resolution_ms: int = 1000) -> Resolved:
    if local.tzinfo is not None:
        raise ValueError("resolve_naive() expects a naive datetime")
    return resolve(local, assume_ist=assume_ist, resolution_ms=resolution_ms)
