"""Core data model. Everything is an Event or a Finding, and both carry SourceRefs."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

PROVENANCE_CLASSES = (
    "UTC_EXPLICIT",
    "OFFSET_EXPLICIT",
    "TZ_INFERRED",
    "NAIVE_ASSUMED_IST",
    "UNKNOWN",
)
EVENT_KINDS = ("MESSAGE", "CALL", "PHOTO", "TXN", "SMS", "FILE_MTIME", "DVR_MOTION", "SEIZURE")
FINDING_STATUSES = ("HIGH", "REVIEW", "INSUFFICIENT_DATA", "CONFLICT")


@dataclass(frozen=True)
class SourceRef:
    """Points at the exact place in an exhibit that a fact came from."""

    source_id: int
    locator: str  # "row:1423" | "rows:12-14" | "page:7,bbox:[..]" | "bytes:3391-3450"
    extractor: str
    extractor_version: str

    def __post_init__(self) -> None:
        if not self.source_id or not self.locator:
            raise ValueError("SourceRef needs a source_id and a locator")


@dataclass(frozen=True)
class Event:
    case_id: str
    raw_timestamp: str
    tz_declaration: str | None
    provenance_class: str
    utc_lower: int
    utc_upper: int
    kind: str
    source_ref: SourceRef
    device_label: str | None = None
    actor: str | None = None
    counterparty: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.source_ref is None:
            raise ValueError("Event without a SourceRef is not allowed")
        if self.provenance_class not in PROVENANCE_CLASSES:
            raise ValueError(f"bad provenance_class {self.provenance_class!r}")
        if self.kind not in EVENT_KINDS:
            raise ValueError(f"bad kind {self.kind!r}")
        if self.utc_lower > self.utc_upper:
            raise ValueError("utc_lower must be <= utc_upper")


@dataclass(frozen=True)
class Finding:
    case_id: str
    rule_id: str
    module: str
    title: str
    status: str
    source_ref_ids: tuple[int, ...]
    event_ids: tuple[int, ...] = ()
    severity: str | None = None
    detail: str | None = None
    confidence: float | None = None
    basis: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.status not in FINDING_STATUSES:
            raise ValueError(f"bad status {self.status!r}")
