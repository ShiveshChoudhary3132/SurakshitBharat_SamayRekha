"""Handset SMS inbox (UFDR-style CSV) -> SMS events, plus the bank-SMS field parser.

Device clock, no zone, seconds -> NAIVE_ASSUMED_IST. Bank confirmation messages carry amount,
last 4 digits of the account and a reference number: the exact keys the SMS <-> statement anchor
rule matches on. Nothing is inferred from SMS that do not match the pattern.
"""
from __future__ import annotations

import csv
import re
from datetime import datetime
from pathlib import Path
from typing import Iterator

from samay.adapters.base import row_locator
from samay.model import Event, SourceRef
from samay.tz.resolver import resolve

BANK_SMS = re.compile(
    r"Rs\.?\s?(?P<amt>[\d,]+\.\d{2})\s+(?P<verb>debited from|credited to|withdrawn from)\s+"
    r"A/c\s+X+(?P<last4>\d{4}).*?\bRef\s+(?:No\.?\s*)?(?P<ref>\w{6,})", re.I | re.S)
TS_COL, BODY_COL = "Received (device)", "Body"


def parse_bank_sms(text: str) -> dict | None:
    m = BANK_SMS.search(text or "")
    if not m:
        return None
    return {"amount_paise": int(m["amt"].replace(",", "").replace(".", "")),
            "dir": "CR" if m["verb"].lower().startswith("credited") else "DR",
            "last4": m["last4"], "ref": m["ref"]}


class SmsInboxAdapter:
    name = "handset_sms_csv"
    version = "0.1.0"
    device_label = "handset"
    trusted_clock = False

    def sniff(self, path: Path, head: str) -> bool:
        first = head.splitlines()[0] if head else ""
        return path.suffix.lower() == ".csv" and TS_COL in first and BODY_COL in first

    def parse(self, path: Path, *, source_id: int, case_id: str) -> Iterator[Event]:
        with path.open(encoding="utf-8-sig", newline="") as fh:  # a BOM (spreadsheet export) is not part of the first column name
            for line_no, row in enumerate(csv.DictReader(fh), start=2):
                raw = row[TS_COL]
                res = resolve(datetime.strptime(raw, "%d-%m-%Y %H:%M:%S"), resolution_ms=1000)
                bank = parse_bank_sms(row[BODY_COL])
                yield Event(
                    case_id=case_id, raw_timestamp=raw, tz_declaration=res.tz_declaration,
                    provenance_class=res.provenance_class,
                    utc_lower=res.interval.lower, utc_upper=res.interval.upper,
                    kind="SMS", device_label=self.device_label, actor=row["Sender"], counterparty=None,
                    payload={"text": row[BODY_COL], "sender": row["Sender"], "bank_sms": bank,
                             "forwarded": False, **res.payload()},
                    source_ref=SourceRef(source_id, row_locator(line_no), self.name, self.version),
                )
