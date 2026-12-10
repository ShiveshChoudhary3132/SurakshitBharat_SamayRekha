"""Timestamps are intervals [lower, upper] in epoch milliseconds, never points.

Rules fire only when they hold at the conservative end of the error bars.
"""
from __future__ import annotations

from dataclasses import dataclass

SECOND = 1_000
MINUTE = 60 * SECOND
HOUR = 60 * MINUTE


@dataclass(frozen=True)
class Interval:
    lower: int
    upper: int

    def __post_init__(self) -> None:
        if self.lower > self.upper:
            raise ValueError(f"empty interval [{self.lower}, {self.upper}]")

    @classmethod
    def around(cls, centre_ms: int, half_width_ms: int) -> "Interval":
        return cls(centre_ms - half_width_ms, centre_ms + half_width_ms)

    @property
    def width(self) -> int:
        return self.upper - self.lower

    @property
    def midpoint(self) -> int:
        return (self.lower + self.upper) // 2

    def widen(self, by_ms: int) -> "Interval":
        """Widen symmetrically, e.g. by 2 sigma after skew correction."""
        if by_ms < 0:
            raise ValueError("widen() takes a non-negative amount")
        return Interval(self.lower - by_ms, self.upper + by_ms)

    def shift(self, by_ms: int) -> "Interval":
        return Interval(self.lower + by_ms, self.upper + by_ms)


def overlaps(a: Interval, b: Interval) -> bool:
    return a.lower <= b.upper and b.lower <= a.upper


def strictly_before(a: Interval, b: Interval) -> bool:
    """True only if every possible instant of a precedes every possible instant of b."""
    return a.upper < b.lower


def gap_lower_bound(earlier: Interval, later: Interval) -> int:
    """Smallest possible time between the two (negative if they may overlap)."""
    return later.lower - earlier.upper
