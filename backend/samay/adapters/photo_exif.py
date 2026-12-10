"""JPEG photos: EXIF DateTimeOriginal -> PHOTO event on the 'camera' clock.

EXIF 2.2 dates carry no zone, so they are NAIVE_ASSUMED_IST unless OffsetTimeOriginal is
present. The SourceRef points at the exact bytes of the DateTimeOriginal string in the file.
Photos without EXIF produce no event here (Pramaan-Check reports on them instead).
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Iterator

from samay.model import Event, SourceRef
from samay.tz.resolver import resolve

TAG_MAKE, TAG_MODEL, TAG_SOFTWARE, TAG_DESC = 0x010F, 0x0110, 0x0131, 0x010E
TAG_EXIF_IFD, TAG_DTO, TAG_OFFSET_DTO = 0x8769, 0x9003, 0x9011


class PhotoExifAdapter:
    name = "photo_exif"
    version = "0.1.0"
    device_label = "camera"
    trusted_clock = False

    def sniff(self, path: Path, head: str) -> bool:
        return path.suffix.lower() in (".jpg", ".jpeg")

    def parse(self, path: Path, *, source_id: int, case_id: str) -> Iterator[Event]:
        from PIL import Image

        with Image.open(path) as im:
            exif = im.getexif()
            sub = exif.get_ifd(TAG_EXIF_IFD)
        raw = sub.get(TAG_DTO)
        if not raw:
            return
        offset = sub.get(TAG_OFFSET_DTO)
        dt = datetime.strptime(raw.strip("\x00 "), "%Y:%m:%d %H:%M:%S")
        if offset:
            dt = datetime.fromisoformat(dt.isoformat() + offset)
        res = resolve(dt, resolution_ms=1000)

        data = path.read_bytes()
        # DateTime (0x0132) usually precedes DateTimeOriginal with the same text; locate the
        # occurrence that follows the Exif sub-IFD by taking the last match within APP1.
        app1_end = data.find(b"\xff\xdb")
        needle = raw.encode("ascii")
        pos = data.rfind(needle, 0, app1_end if app1_end > 0 else len(data))
        locator = f"bytes:{pos}-{pos + len(needle) - 1}" if pos >= 0 else "exif:DateTimeOriginal"

        yield Event(
            case_id=case_id, raw_timestamp=raw, tz_declaration=offset or res.tz_declaration,
            provenance_class=res.provenance_class,
            utc_lower=res.interval.lower, utc_upper=res.interval.upper,
            kind="PHOTO", device_label=self.device_label, actor=None,
            payload={"file": path.name, "make": exif.get(TAG_MAKE), "model": exif.get(TAG_MODEL),
                     "software": exif.get(TAG_SOFTWARE), "corr": exif.get(TAG_DESC),
                     **res.payload()},
            source_ref=SourceRef(source_id, locator, self.name, self.version),
        )
