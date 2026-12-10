"""Pramaan-Check for JPEG images: deterministic structural checks against reference profiles.

Checks
  QT   quantisation tables vs the claimed camera's reference tables
  THM  embedded EXIF thumbnail vs downscaled main image (needs ExifTool)
  MRK  segment order + editor residue (APP13, Software tag, xmp:CreatorTool)
  DATE EXIF ModifyDate vs DateTimeOriginal (Modify < Original is impossible)
  DIM  pixel dimensions vs the claimed camera
  MSG  messaging-app re-encode fingerprint (explains missing EXIF without implying editing)

Verdict is one of Consistent / Anomalous / Inconclusive, Inconclusive by default.
No deepfake or AI-generation detection is attempted.
"""
from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import yaml

PROFILES = Path(__file__).with_name("profiles.yaml")
STD_LUMA = [16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57,
            69, 56, 14, 17, 22, 29, 51, 87, 80, 62, 18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64,
            81, 104, 113, 92, 49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99]
STD_CHROMA = [17, 18, 24, 47, 99, 99, 99, 99, 18, 21, 26, 66, 99, 99, 99, 99, 24, 26, 56, 99, 99, 99,
              99, 99, 47, 66, 99, 99, 99, 99, 99, 99] + [99] * 32
THUMB_MEAN_DIFF_LIMIT = 18.0  # mean absolute difference (0-255) on a 32x32 greyscale comparison


@lru_cache(maxsize=1)
def profiles() -> dict:
    return yaml.safe_load(PROFILES.read_text(encoding="utf-8"))


def exiftool_path() -> str | None:
    p = os.environ.get("SR_EXIFTOOL") or shutil.which("exiftool")
    return p if p and Path(p).exists() else None


@dataclass
class Check:
    id: str
    label: str
    outcome: str          # pass | flag | info | na
    detail: str
    locator: str | None = None


@dataclass
class ImageFacts:
    size: tuple[int, int]
    segments: list[tuple[str, int, int]]      # (name, start offset, end offset inclusive)
    exif: dict = field(default_factory=dict)
    exif_sub: dict = field(default_factory=dict)
    xmp_creator_tool: str | None = None
    qtables: dict = field(default_factory=dict)
    ends_with_eoi: bool = True                # last bytes are the End Of Image marker FF D9
    exif_segment: str | None = None           # bytes:a-b of an APP1 "Exif" segment, read or not


MARKER_NAMES = {0xC0: "SOF0", 0xC1: "SOF1", 0xC2: "SOF2", 0xC4: "DHT", 0xDB: "DQT", 0xDD: "DRI",
                0xDA: "SOS", 0xFE: "COM", **{0xE0 + i: f"APP{i}" for i in range(16)}}


def segments(data: bytes) -> list[tuple[str, int, int]]:
    if not data.startswith(b"\xff\xd8"):
        raise ValueError("not a JPEG (no SOI)")
    out, i = [("SOI", 0, 1)], 2
    while i + 4 <= len(data) and data[i] == 0xFF:
        m = data[i + 1]
        if m == 0xFF:
            i += 1
            continue
        length = int.from_bytes(data[i + 2:i + 4], "big")
        out.append((MARKER_NAMES.get(m, f"0x{m:02X}"), i, i + 1 + length))
        if m == 0xDA:
            break
        i += 2 + length
    return out


def facts(path: Path) -> ImageFacts:
    from PIL import Image

    data = path.read_bytes()
    with Image.open(io.BytesIO(data)) as im:
        exif = im.getexif()
        f = ImageFacts(size=im.size, segments=segments(data),
                       exif={k: v for k, v in exif.items() if k != 0x8769},
                       exif_sub=dict(exif.get_ifd(0x8769)),
                       qtables={k: list(v) for k, v in (getattr(im, "quantization", None) or {}).items()})
    f.ends_with_eoi = data.rstrip(b"\x00").endswith(b"\xff\xd9")  # some writers pad with zeros
    f.exif_segment = next((f"bytes:{a}-{b}" for n, a, b in f.segments
                           if n == "APP1" and data[a + 4:a + 10] == b"Exif\x00\x00"), None)
    m = re.search(rb"<?xmp:CreatorTool>([^<]+)<|xmp:CreatorTool=\"([^\"]+)\"", data[:65536])
    if m:
        f.xmp_creator_tool = (m.group(1) or m.group(2)).decode("utf-8", "replace")
    return f


def ijg_quality(qt: dict) -> int | None:
    """If the tables are the libjpeg standard tables scaled to some quality, return it."""
    if 0 not in qt:
        return None
    for q in range(1, 101):
        s = 5000 // q if q < 50 else 200 - 2 * q
        luma = [min(255, max(1, (v * s + 50) // 100)) for v in STD_LUMA]
        if qt[0] == luma:
            if 1 not in qt or qt[1] == [min(255, max(1, (v * s + 50) // 100)) for v in STD_CHROMA]:
                return q
    return None


def _camera_profile(make, model):
    for c in profiles()["cameras"]:
        if make and model and c["make"].lower() == str(make).strip().lower() \
                and c["model"].lower() == str(model).strip().lower():
            return c
    return None


def _camera_by_tables(qt):
    for c in profiles()["cameras"]:
        if qt.get(0) == c["qtables"]["luma"] and qt.get(1) == c["qtables"]["chroma"]:
            return c
    return None


def _app_order(f: ImageFacts) -> list[str]:
    out = []
    for name, *_ in f.segments[1:]:
        if name == "DQT":
            break
        out.append(name)
    return out


def _seg(f: ImageFacts, name: str) -> str | None:
    for n, a, b in f.segments:
        if n == name:
            return f"bytes:{a}-{b}"
    return None


def _exif_dt(v) -> datetime | None:
    try:
        return datetime.strptime(str(v).strip("\x00 "), "%Y:%m:%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


def _exif_offset(v) -> timezone | None:
    """'+05:30' / '-04:00' -> tzinfo; anything else (absent, blank, malformed) -> None."""
    m = re.fullmatch(r"([+-])(\d{2}):(\d{2})", str(v or "").strip("\x00 "))
    if not m:
        return None
    off = timedelta(hours=int(m[2]), minutes=int(m[3]))
    return timezone(-off if m[1] == "-" else off) if off <= timedelta(hours=14) else None


def thumbnail_check(path: Path) -> Check:
    tool = exiftool_path()
    if not tool:
        return Check("THM", "EXIF thumbnail vs main image", "na",
                     "ExifTool not available (set SR_EXIFTOOL or add it to PATH); not checked")
    try:
        thumb = subprocess.run([tool, "-b", "-ThumbnailImage", str(path)], capture_output=True,
                               timeout=20, check=False).stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        return Check("THM", "EXIF thumbnail vs main image", "na", f"ExifTool failed: {e}")
    if not thumb:
        return Check("THM", "EXIF thumbnail vs main image", "na", "no embedded thumbnail")
    from PIL import Image, ImageChops, ImageStat

    with Image.open(io.BytesIO(thumb)) as t, Image.open(path) as m:
        a = t.convert("L").resize((32, 32))
        b = m.convert("L").resize((32, 32))
        diff = ImageStat.Stat(ImageChops.difference(a, b)).mean[0]
    if diff > THUMB_MEAN_DIFF_LIMIT:
        return Check("THM", "EXIF thumbnail vs main image", "flag",
                     f"embedded thumbnail differs from the main image (mean difference {diff:.1f} > "
                     f"{THUMB_MEAN_DIFF_LIMIT}): the picture was changed after the thumbnail was made")
    return Check("THM", "EXIF thumbnail vs main image", "pass",
                 f"thumbnail matches main image (mean difference {diff:.1f})")


@dataclass
class Assessment:
    verdict: str          # Consistent | Anomalous | Inconclusive
    rule_id: str
    status: str
    title: str
    detail: str
    checks: list[Check]
    locators: list[str]


FALSE_ALARM_TEXT = ("No EXIF, non-camera quantisation tables. These are also the normal signature "
                    "of a messaging app ({app} encoder fingerprint matched). This file is not "
                    "original, but nothing here indicates editing. Verify how it was received.")


def assess(path: Path) -> Assessment:
    f = facts(path)
    checks: list[Check] = []
    has_exif = bool(f.exif or f.exif_sub)
    make, model = f.exif.get(0x010F), f.exif.get(0x0110)
    software = f.exif.get(0x0131)
    prof = _camera_profile(make, model)
    q = ijg_quality(f.qtables)
    editors = [e.lower() for e in profiles()["editors"]]

    # QT
    if prof:
        ok = f.qtables.get(0) == prof["qtables"]["luma"] and f.qtables.get(1) == prof["qtables"]["chroma"]
        checks.append(Check("QT", "Quantisation tables vs claimed camera", "pass" if ok else "flag",
                            f"tables {'match' if ok else 'do NOT match'} the {make} {model} reference"
                            + (f"; they are standard libjpeg tables at quality {q}" if q and not ok else ""),
                            _seg(f, "DQT")))
    else:
        by_tables = _camera_by_tables(f.qtables)
        checks.append(Check("QT", "Quantisation tables vs claimed camera", "na" if not by_tables else "info",
                            ("no camera claimed in EXIF" if not make else f"no reference profile for {make} {model}")
                            + (f"; tables match the {by_tables['make']} {by_tables['model']} reference"
                               if by_tables else f"; tables are standard libjpeg quality {q}" if q else ""),
                            _seg(f, "DQT")))

    # THM
    checks.append(thumbnail_check(path))

    # MRK
    order = _app_order(f)
    residue = []
    if "APP13" in order:
        residue.append("APP13 (Photoshop IRB) segment present")
    if software and any(e in str(software).lower() for e in editors):
        residue.append(f"Software tag '{software}'")
    if f.xmp_creator_tool and any(e in f.xmp_creator_tool.lower() for e in editors):
        residue.append(f"xmp:CreatorTool '{f.xmp_creator_tool}'")
    if prof and software and not str(software).startswith(prof["software_prefix"]):
        residue.append(f"Software tag '{software}' is not the {model} firmware")
    if prof and order != prof["app_markers"]:
        residue.append(f"segment order {order} differs from the {model} firmware {prof['app_markers']}")
    checks.append(Check("MRK", "Encoder markers / editor residue", "flag" if residue else "pass",
                        "; ".join(residue) if residue else f"segment order {order}, no editor residue",
                        _seg(f, "APP13") or _seg(f, "APP1") or _seg(f, "APP0")))

    # DATE
    dto, mod = _exif_dt(f.exif_sub.get(0x9003)), _exif_dt(f.exif.get(0x0132))
    # EXIF 2.31 offsets (OffsetTimeOriginal, OffsetTime). With both, compare instants: a file edited
    # later in a zone further west has an earlier wall-clock ModifyDate. Without both, the two
    # dates are taken to come from the same clock.
    o_dto, o_mod = _exif_offset(f.exif_sub.get(0x9011)), _exif_offset(f.exif_sub.get(0x9010))
    if dto and mod and o_dto is not None and o_mod is not None:
        dto, mod = dto.replace(tzinfo=o_dto), mod.replace(tzinfo=o_mod)
    if dto and mod and mod < dto:
        checks.append(Check("DATE", "EXIF date cross-consistency", "flag",
                            f"ModifyDate {mod} is earlier than DateTimeOriginal {dto}, which is impossible",
                            _seg(f, "APP1")))
    elif dto and mod and (mod - dto).total_seconds() > 60:
        checks.append(Check("DATE", "EXIF date cross-consistency", "info",
                            f"ModifyDate {mod} is after DateTimeOriginal {dto}: re-saved later", _seg(f, "APP1")))
    elif dto:
        checks.append(Check("DATE", "EXIF date cross-consistency", "pass",
                            f"DateTimeOriginal {dto}" + (f", ModifyDate {mod}" if mod else ""), _seg(f, "APP1")))
    else:
        checks.append(Check("DATE", "EXIF date cross-consistency", "na", "no EXIF dates"))

    # DIM
    if prof:
        ok = list(f.size) in prof["dimensions"]
        checks.append(Check("DIM", "Dimensions vs claimed camera", "pass" if ok else "flag",
                            f"{f.size[0]}×{f.size[1]} " + ("is" if ok else "is NOT")
                            + f" a native {model} size {prof['dimensions']}"))
    else:
        checks.append(Check("DIM", "Dimensions vs claimed camera", "na", f"{f.size[0]}×{f.size[1]}; no profile"))

    # MSG
    msg = None
    for app in profiles()["messaging_apps"]:
        lo, hi = app["ijg_quality"]
        if not has_exif and q is not None and lo <= q <= hi and order == app["app_markers"] \
                and max(f.size) <= app["max_long_edge"]:
            msg = app
    checks.append(Check("MSG", "Messaging-app re-encode fingerprint", "info" if msg else "na",
                        f"matches {msg['name']}: libjpeg tables q{q}, JFIF only, no EXIF, long edge "
                        f"{max(f.size)} ≤ {msg['max_long_edge']}" if msg else "no messaging-app fingerprint"))

    # STR: the checks above read headers only, so a file cut short or with an unreadable EXIF block
    # still passes them. The picture itself is incomplete, or "no EXIF" would read as "stripped".
    damage = []
    if not f.ends_with_eoi:
        damage.append("file does not end with the JPEG End Of Image marker: truncated, or data "
                      "appended after the picture")
    if f.exif_segment and not has_exif:
        damage.append(f"an EXIF segment is present ({f.exif_segment}) but could not be read: damaged, "
                      "not removed")
    size = path.stat().st_size
    str_loc = (f.exif_segment if f.exif_segment and not has_exif
               else f"bytes:{max(0, size - 2)}-{size - 1}" if not f.ends_with_eoi else None)
    checks.append(Check("STR", "File structure (complete file, readable EXIF)", "flag" if damage else "pass",
                        "; ".join(damage) if damage else "ends with End Of Image; EXIF readable or absent",
                        str_loc))

    flags = {c.id for c in checks if c.outcome == "flag"}
    locs = [c.locator for c in checks if c.outcome == "flag" and c.locator]
    if "DATE" in flags:
        return Assessment("Anomalous", "PRM-IMG-002", "CONFLICT",
                          "EXIF modification date is earlier than the capture date",
                          next(c.detail for c in checks if c.id == "DATE"), checks, locs)
    if "STR" in flags:
        return Assessment("Anomalous", "PRM-IMG-008", "REVIEW", "Image file is incomplete or damaged",
                          "; ".join(c.detail for c in checks if c.outcome == "flag")
                          + ". The structure checks describe what could be read, not the whole file, so no "
                            "verdict on the camera original is given. Compare with the copy hashed at seizure.",
                          checks, locs)
    if flags:
        return Assessment("Anomalous", "PRM-IMG-003", "REVIEW",
                          "Image structure is inconsistent with the camera it claims",
                          "; ".join(c.detail for c in checks if c.outcome == "flag")
                          + ". Indicates the file was processed after capture; it does not by itself "
                            "show what, if anything, was changed in the picture.", checks, locs)
    if not has_exif:
        if msg:
            return Assessment("Inconclusive", "PRM-IMG-004", "REVIEW",
                              "Not the camera original: re-encoded the way messaging apps do",
                              FALSE_ALARM_TEXT.format(app=msg["name"]), checks,
                              [_seg(f, "DQT")] if _seg(f, "DQT") else [])
        cam = _camera_by_tables(f.qtables)
        if cam:
            return Assessment("Inconclusive", "PRM-IMG-005", "REVIEW",
                              "Metadata removed without re-encoding",
                              f"No EXIF, but the quantisation tables are the {cam['make']} {cam['model']} "
                              f"camera's own, so the image data was not re-compressed. Metadata was "
                              f"removed (sharing apps, cloud services or deliberate stripping all do "
                              f"this). Capture time and device cannot be established from this file.",
                              checks, [_seg(f, "DQT")] if _seg(f, "DQT") else [])
        return Assessment("Inconclusive", "PRM-IMG-006", "INSUFFICIENT_DATA",
                          "No metadata and no recognised encoder",
                          "No EXIF and the tables match no reference profile; nothing to test against.",
                          checks, [])
    if not prof:
        return Assessment("Inconclusive", "PRM-IMG-007", "INSUFFICIENT_DATA",
                          f"No reference profile for {make or '?'} {model or '?'}",
                          "Structure could not be compared with the claimed camera.", checks, [])
    return Assessment("Consistent", "PRM-IMG-001", "HIGH",
                      f"Structure matches a {make} {model} original; no re-save found",
                      "Quantisation tables, segment order, dimensions and EXIF dates all match the "
                      "reference profile. This shows the file is structurally what the camera writes; "
                      "it is not proof the scene is authentic.", checks, [])
