"""Handset call log, UFDR-style CSV export. Device clock (may be wrong), no zone, seconds."""
from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
from typing import Iterator

from samay.adapters.base import row_locator
from samay.model import Event, SourceRef
from samay.phone import normalise
from samay.tz.resolver import resolve

TS_COL, DUR_COL, NUM_COL, DIR_COL = "Timestamp (device)", "Duration (s)", "Number", "Direction"


class CallLogAdapter:
    name = "handset_calllog_csv"
    version = "0.1.0"
    device_label = "handset"
    trusted_clock = False

    def sniff(self, path: Path, head: str) -> bool:
        first = head.splitlines()[0] if head else ""
        return path.suffix.lower() == ".csv" and TS_COL in first and DUR_COL in first

    def parse(self, path: Path, *, source_id: int, case_id: str) -> Iterator[Event]:
        with path.open(encoding="utf-8-sig", newline="") as fh:  # a BOM (spreadsheet export) is not part of the first column name
            for line_no, row in enumerate(csv.DictReader(fh), start=2):
                raw = row[TS_COL]
                res = resolve(datetime.strptime(raw, "%d-%m-%Y %H:%M:%S"), resolution_ms=1000)
                yield Event(
                    case_id=case_id, raw_timestamp=raw, tz_declaration=res.tz_declaration,
                    provenance_class=res.provenance_class,
                    utc_lower=res.interval.lower, utc_upper=res.interval.upper,
                    kind="CALL", device_label=self.device_label,
                    actor="handset owner", counterparty=normalise(row[NUM_COL]),
                    payload={"direction": row[DIR_COL], "duration_s": int(row[DUR_COL] or 0),
                             "number_raw": row[NUM_COL], "name": row.get("Name") or None,
                             "status": row.get("Status"), **res.payload()},
                    source_ref=SourceRef(source_id, row_locator(line_no), self.name, self.version),
                )
