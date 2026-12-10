"""Seizure memo: a scanned, bilingual (Hindi + English) form, written as an image-only PDF.

The demo copy has two adjacent digits of IMEI 1 swapped, the commonest hand-copying slip.
A swap of two adjacent digits changes the IMEI's Luhn check digit result unless the pair is
0/9, so the pair chosen here is one the check catches. The control copy is written correctly.

Everything is fictional: police station, officers, witnesses, FIR number, TAC.
Rendering needs a font with Devanagari. Nirmala UI (Windows) or Noto Sans Devanagari / Lohit
(Linux) are looked up; the shipped data/ was rendered with Nirmala UI.
"""
from __future__ import annotations

import io
import random
import calendar
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS = [
    "C:/Windows/Fonts/Nirmala.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansDevanagari-Regular.ttf",
    "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf",
]

TAC = "35917406"      # 8-digit type allocation code (invented)
SERIALS = ("218843", "218851")
SWAP_AT = 9           # IMEI 1: digits at 0-based positions 9 and 10 are written swapped
SEIZED_AT = "09-11-2026 11:30"


def luhn_digit(body14: str) -> str:
    total = 0
    for i, ch in enumerate(reversed(body14)):
        d = int(ch)
        if i % 2 == 0:  # rightmost body digit is doubled (it sits next to the check digit)
            d *= 2
            d -= 9 if d > 9 else 0
        total += d
    return str((10 - total % 10) % 10)


def imeis() -> list[str]:
    return [TAC + s + luhn_digit(TAC + s) for s in SERIALS]


def written_imei1(true: str) -> str:
    a, b = true[SWAP_AT], true[SWAP_AT + 1]
    assert a != b and {a, b} != {"0", "9"}, "pick a pair the check digit catches"
    return true[:SWAP_AT] + b + a + true[SWAP_AT + 2:]


def _font(size: int) -> tuple[ImageFont.FreeTypeFont, bool]:
    for f in FONTS:
        if Path(f).is_file():
            return ImageFont.truetype(f, size), True
    return ImageFont.load_default(size), False


def memo_lines(imei1: str, imei2: str) -> list[tuple[str, str]]:
    """(style, text). Styles: h = heading, b = body, s = small."""
    return [
        ("h", "साइबर अपराध पुलिस थाना, उत्तर क्षेत्र"),
        ("s", "Cyber Crime Police Station, North Zone (fictional)"),
        ("h", "जब्ती ज्ञापन / SEIZURE MEMO"),
        ("b", "प्राथमिकी सं. / FIR No.: 0412/2026     Case Ref: SBIC/2026/DEMO-01"),
        ("b", f"जब्ती का दिनांक व समय / Date & time of seizure: {SEIZED_AT} hrs"),
        ("b", "जब्ती का स्थान / Place of seizure: Shop No. 14, Station Road, Navapur"),
        ("b", "किससे जब्त / Seized from: Arjun Mehra (complainant), produced voluntarily"),
        ("b", "वस्तु 1 / Article 1: Mobile handset, Kestrel K7 Pro, colour black"),
        ("b", f"IMEI 1: {imei1}"),
        ("b", f"IMEI 2: {imei2}"),
        ("b", "Condition: switched on, flight mode enabled at seizure. Sealed in envelope A-1."),
        ("b", "वस्तु 2 / Article 2: DVR unit, Vantage HX-4, serial VHX4-20931"),
        ("b", "Condition: running, removed with power adaptor. Sealed in carton A-2."),
        ("b", "गवाह / Witnesses: 1. Ramesh Kulkarni  2. Sunita Rao"),
        ("b", "जब्ती अधिकारी / Seizing officer: SI Kavita Deshmukh, No. 4471"),
        ("s", "हस्ताक्षर / Signature: ____________________"),
    ]


def render(control: bool, seed: int) -> tuple[bytes, dict]:
    true1, true2 = imeis()
    shown1 = true1 if control else written_imei1(true1)
    W, H = 1654, 2339  # A4 at 200 dpi
    img = Image.new("L", (W, H), 246)
    d = ImageDraw.Draw(img)
    fonts = {"h": _font(46)[0], "b": _font(36)[0], "s": _font(30)[0]}
    has_deva = _font(10)[1]
    y = 170
    for style, text in memo_lines(shown1, true2):
        if not has_deva:  # keep the English half only; never draw boxes for missing glyphs
            text = text.split(" / ", 1)[-1] if " / " in text else (
                text if text.isascii() else "Cyber Crime Police Station")
        d.text((150, y), text, fill=28, font=fonts[style])
        y += {"h": 86, "b": 74, "s": 64}[style] + (24 if style == "h" else 0)
    rng = random.Random(seed)
    for _ in range(2600):  # scanner speckle
        x, yy = rng.randrange(W), rng.randrange(H)
        img.putpixel((x, yy), rng.choice((150, 190, 215)))
    img = img.rotate(0.35, resample=Image.BICUBIC, fillcolor=246).filter(ImageFilter.GaussianBlur(0.6))
    buf = io.BytesIO()
    scanned = time.gmtime(calendar.timegm((2026, 11, 9, 10, 35, 0)))  # UTC; Pillow would stamp "now"
    img.save(buf, "PDF", resolution=200.0, quality=85, creationDate=scanned, modDate=scanned)
    truth = {"exhibit": "seizure_memo.pdf", "seized_at_ist": SEIZED_AT, "imei_true": [true1, true2],
             "imei_written": [shown1, true2], "devanagari_font": has_deva,
             "imei_transposed": [] if control else [
                 {"field": "IMEI 1", "written": shown1, "true": true1,
                  "swapped_positions": [SWAP_AT + 1, SWAP_AT + 2]}]}
    return buf.getvalue(), truth
