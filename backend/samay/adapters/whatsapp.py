"""WhatsApp chat export (.txt), Android format: 'dd/mm/yy, HH:MM - Sender: text'.

Times are device-local and the export declares no offset, so every event is
NAIVE_ASSUMED_IST (+/-2 h) and, being printed to the minute, covers [t, t+60 s).
Continuation lines belong to the message above. Attachment names are kept in the payload
so the anchor matcher can tie them to photo exhibits by SHA-256.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Iterator

from samay.adapters.base import read_lines, row_locator
from samay.adapters.sms import parse_bank_sms
from samay.model import Event, SourceRef
from samay.tz.resolver import resolve

LINE = re.compile(
    r"^(?P<date>\d{1,2}/\d{1,2}/\d{2,4}), (?P<time>\d{1,2}:\d{2}(?::\d{2})?(?:\s?[apAP][mM])?)"
    r" - (?P<rest>.*)$"
)
# (?<!\S): a name starts at a word boundary. Without it the search restarts \S+ at every
# character of a long unbroken token (a pasted blob or URL) and is quadratic: ~40 min for 1 MB.
ATTACH = re.compile(r"<attached: (?P<a>[^>]+)>|(?<!\S)(?P<b>\S+\.\w{3,4}) \(file attached\)")
FORMATS = ("%d/%m/%y %H:%M", "%d/%m/%Y %H:%M", "%d/%m/%y %H:%M:%S", "%d/%m/%Y %H:%M:%S",
           "%d/%m/%y %I:%M %p", "%d/%m/%Y %I:%M %p", "%d/%m/%y %I:%M%p", "%d/%m/%Y %I:%M%p")
FWD_SMS = re.compile(r"^\s*(Fwd|Forwarded)( SMS)?\s*:", re.I)
NARROW_NBSP = " "


def _parse_local(date: str, time: str) -> datetime:
    text = f"{date} {time}".replace(NARROW_NBSP, " ")
    for fmt in FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(f"unrecognised WhatsApp timestamp {text!r}")


class WhatsAppAdapter:
    name = "whatsapp_txt"
    version = "0.3.0"
    device_label = "handset"

    def sniff(self, path: Path, head: str) -> bool:
        if path.suffix.lower() != ".txt":
            return False
        return sum(1 for ln in head.splitlines()[:20] if LINE.match(ln)) >= 2

    def parse(self, path: Path, *, source_id: int, case_id: str) -> Iterator[Event]:
        messages: list[dict] = []
        for i, line in enumerate(read_lines(path), start=1):
            m = LINE.match(line)
            if m:
                sender, sep, text = m["rest"].partition(": ")
                if not sep:  # system line ("X added Y"): no sender
                    sender, text = None, m["rest"]
                messages.append(dict(first=i, last=i, date=m["date"], time=m["time"],
                                     raw=f"{m['date']}, {m['time']}", sender=sender, text=[text]))
            elif messages:
                messages[-1]["last"] = i
                messages[-1]["text"].append(line)
            # lines before the first timestamp (encryption banner) carry no event

        senders = sorted({m["sender"] for m in messages if m["sender"]})
        for m in messages:
            local = _parse_local(m["date"], m["time"])
            has_seconds = m["time"].count(":") == 2
            res = resolve(local, resolution_ms=1000 if has_seconds else 60_000)
            text = "\n".join(m["text"])
            att = ATTACH.search(text)
            payload = {"text": text, "local_time": local.isoformat(), **res.payload()}
            if att:
                payload["attachment"] = att["a"] or att["b"]
            # A bank SMS pasted/forwarded into the chat: an SMS event, but its time is when it was
            # forwarded, not when the phone received it, so it is never used as a clock anchor.
            bank = parse_bank_sms(text) if FWD_SMS.match(text) else None
            if bank:
                payload.update(bank_sms=bank, forwarded=True)
            others = [s for s in senders if s != m["sender"]]
            yield Event(
                case_id=case_id,
                raw_timestamp=m["raw"],
                tz_declaration=res.tz_declaration,
                provenance_class=res.provenance_class,
                utc_lower=res.interval.lower,
                utc_upper=res.interval.upper,
                kind="SMS" if bank else "MESSAGE",
                device_label=self.device_label,
                actor=m["sender"],
                counterparty=others[0] if len(others) == 1 else None,
                payload=payload,
                source_ref=SourceRef(source_id, row_locator(m["first"], m["last"]),
                                     self.name, self.version),
            )
