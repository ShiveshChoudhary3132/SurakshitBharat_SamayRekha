"""Telco CDR CSV, used ONLY as an authoritative time reference for the skew solver.

Server clock, offset declared, minute-truncated -> OFFSET_EXPLICIT with a 60 s interval.
Deliberately reads only time, parties and duration. No cell-site, tower, location or IMEI
handling exists or should be added here (out of scope by design).
"""
from __future__ import annotations

import csv
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Iterator

from samay.adapters.base import row_locator
from samay.model import Event, SourceRef
from samay.phone import normalise
from samay.tz.resolver import resolve

REQUIRED = ("A_PARTY", "B_PARTY", "START_TIME", "DURATION_SEC")


class CdrAdapter:
    name = "telco_cdr_csv"
    version = "0.1.0"
    trusted_clock = True

    def sniff(self, path: Path, head: str) -> bool:
        first = head.splitlines()[0] if head else ""
        return path.suffix.lower() == ".csv" and all(c in first for c in REQUIRED)

    def parse(self, path: Path, *, source_id: int, case_id: str) -> Iterator[Event]:
        operator = path.stem.split("_")[-1] if "_" in path.stem else "X"
        device = f"telco_{operator}"
        with path.open(encoding="utf-8-sig", newline="") as fh:  # a BOM (spreadsheet export) is not part of the first column name
            rows = list(csv.DictReader(fh))
        # The CDR is one subscriber's record: that number appears on every row.
        counts = Counter(normalise(r["A_PARTY"]) for r in rows) + \
            Counter(normalise(r["B_PARTY"]) for r in rows)
        subscriber = counts.most_common(1)[0][0] if counts else None
        for line_no, r in enumerate(rows, start=2):
            a, b = normalise(r["A_PARTY"]), normalise(r["B_PARTY"])
            res = resolve(datetime.fromisoformat(r["START_TIME"]), resolution_ms=60_000,
                          rounding="floor")
            yield Event(
                case_id=case_id, raw_timestamp=r["START_TIME"], tz_declaration=res.tz_declaration,
                provenance_class=res.provenance_class,
                utc_lower=res.interval.lower, utc_upper=res.interval.upper,
                kind="CALL", device_label=device, actor=a, counterparty=b,
                payload={"record_id": r.get("RECORD_ID"), "call_type": r.get("CALL_TYPE"),
                         "duration_s": int(r["DURATION_SEC"]), "subscriber": subscriber,
                         "other_party": b if a == subscriber else a, **res.payload()},
                source_ref=SourceRef(source_id, row_locator(line_no), self.name, self.version),
            )
