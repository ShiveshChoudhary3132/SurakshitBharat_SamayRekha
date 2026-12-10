"""CCTV / DVR event log: 'YYYY-MM-DD HH:MM:SS CHnn MOTION_START key=val ...'.

The recorder's RTC is unset and drifts; the log declares no zone. Times are treated as
NAIVE_ASSUMED_IST (+/-2 h) until the skew solver (build step 5) has anchors for this device.
Only MOTION_START lines become events; system lines (BOOT, HDD_OK, VIDEO_LOSS) are skipped.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Iterator

from samay.adapters.base import read_lines, row_locator
from samay.model import Event, SourceRef
from samay.tz.resolver import resolve

LINE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) (?P<ch>CH\d+) MOTION_START(?P<kv>(?: \S+=\S+)*)\s*$"
)


class DvrAdapter:
    name = "dvr_log"
    version = "0.1.0"
    device_label = "dvr"

    def sniff(self, path: Path, head: str) -> bool:
        return bool(head) and ("MOTION_START" in head or "Event Log" in head.splitlines()[0])

    def parse(self, path: Path, *, source_id: int, case_id: str) -> Iterator[Event]:
        for i, line in enumerate(read_lines(path), start=1):
            m = LINE.match(line)
            if not m:
                if "MOTION_START" in line:  # a motion event we cannot read: fail loudly, never drop it
                    raise ValueError(f"line {i}: MOTION_START line not in the expected format: {line[:80]!r}")
                continue  # system lines (BOOT, HDD_OK, VIDEO_LOSS) and comments
            local = datetime.strptime(m["ts"], "%Y-%m-%d %H:%M:%S")
            res = resolve(local, resolution_ms=1000)
            fields = dict(kv.split("=", 1) for kv in m["kv"].split())
            yield Event(
                case_id=case_id,
                raw_timestamp=m["ts"],
                tz_declaration=res.tz_declaration,
                provenance_class=res.provenance_class,
                utc_lower=res.interval.lower,
                utc_upper=res.interval.upper,
                kind="DVR_MOTION",
                device_label=self.device_label,
                actor=m["ch"],
                payload={"channel": m["ch"], **fields, "local_time": local.isoformat(),
                         **res.payload()},
                source_ref=SourceRef(source_id, row_locator(i), self.name, self.version),
            )
