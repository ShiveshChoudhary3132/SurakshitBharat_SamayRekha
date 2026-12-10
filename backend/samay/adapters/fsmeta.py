"""Handset file-system listing (UFDR-style CSV): file mtimes on the handset clock."""
from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
from typing import Iterator

from samay.adapters.base import row_locator
from samay.model import Event, SourceRef
from samay.tz.resolver import resolve

MTIME_COL = "Modified (device local)"


class FsMetaAdapter:
    name = "fs_listing_csv"
    version = "0.1.0"
    device_label = "handset"
    trusted_clock = False

    def sniff(self, path: Path, head: str) -> bool:
        first = head.splitlines()[0] if head else ""
        return path.suffix.lower() == ".csv" and MTIME_COL in first and "Path" in first

    def parse(self, path: Path, *, source_id: int, case_id: str) -> Iterator[Event]:
        with path.open(encoding="utf-8-sig", newline="") as fh:  # a BOM (spreadsheet export) is not part of the first column name
            for line_no, r in enumerate(csv.DictReader(fh), start=2):
                raw = r[MTIME_COL]
                res = resolve(datetime.strptime(raw, "%Y-%m-%d %H:%M:%S"), resolution_ms=1000)
                yield Event(
                    case_id=case_id, raw_timestamp=raw, tz_declaration=res.tz_declaration,
                    provenance_class=res.provenance_class,
                    utc_lower=res.interval.lower, utc_upper=res.interval.upper,
                    kind="FILE_MTIME", device_label=self.device_label, actor=None,
                    payload={"path": r["Path"], "file": r["Path"].rsplit("/", 1)[-1],
                             "size": int(r.get("Size") or 0),
                             "sha256": (r.get("SHA256") or "").lower() or None, **res.payload()},
                    source_ref=SourceRef(source_id, row_locator(line_no), self.name, self.version),
                )
