"""OCR of scanned PDF pages with Tesseract (eng+hin), run as a local program.

Output is a list of text lines, each with its page, line number and pixel box, so a locator
`ocr:page:P/line:L` can be shown again later. Results are cached under var/cache/ocr keyed by
the file's SHA-256, the Tesseract version and the languages, because OCR of one A4 page takes a
few seconds and the same file is read on every re-ingest.

Tesseract is found on PATH, at SR_TESSERACT, or at the default Windows install path. Without it
nothing is read and the caller reports that, it never guesses.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

LANGS = "eng+hin"
PSM = "4"  # a single column of text of variable sizes: one memo field per line
CACHE = Path(os.environ.get("SR_OCR_CACHE", Path(__file__).resolve().parents[3] / "var" / "cache" / "ocr"))
WINDOWS_DEFAULT = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")


@dataclass(frozen=True)
class Line:
    page: int
    line: int
    text: str
    bbox: tuple[int, int, int, int]  # left, top, right, bottom in page-image pixels
    conf: float                      # mean word confidence, 0-100


def tesseract_path() -> str | None:
    env = os.environ.get("SR_TESSERACT")
    if env:
        return env if Path(env).is_file() else None
    found = shutil.which("tesseract")
    if found:
        return found
    return str(WINDOWS_DEFAULT) if WINDOWS_DEFAULT.is_file() else None


def tesseract_version(exe: str) -> str:
    out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=30)
    return (out.stdout or out.stderr).splitlines()[0].strip()


def page_images(pdf: Path) -> list[bytes]:
    """The one scanned image of each page, as stored in the PDF (no re-rendering)."""
    from pypdf import PdfReader

    out = []
    for page in PdfReader(str(pdf)).pages:
        imgs = list(page.images)
        if len(imgs) != 1:
            raise ValueError("not a one-image-per-page scan")
        out.append(imgs[0].data)
    return out


def is_scan(pdf: Path) -> bool:
    """Image-only PDF: every page has exactly one image and no text layer."""
    try:
        from pypdf import PdfReader

        r = PdfReader(str(pdf))
        return bool(r.pages) and all(len(p.images) == 1 and not (p.extract_text() or "").strip()
                                     for p in r.pages)
    except Exception:  # noqa: BLE001 - anything unreadable is simply not a scan we handle
        return False


def _lines_from_tsv(tsv: str, page: int) -> list[Line]:
    groups: dict[tuple, list[dict]] = {}
    for r in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        if r.get("level") != "5" or not (r.get("text") or "").strip():
            continue
        groups.setdefault((int(r["block_num"]), int(r["par_num"]), int(r["line_num"])), []).append(r)
    lines = []
    for key in sorted(groups, key=lambda k: (min(int(w["top"]) for w in groups[k]), k)):
        ws = sorted(groups[key], key=lambda w: int(w["left"]))
        l_, t_ = min(int(w["left"]) for w in ws), min(int(w["top"]) for w in ws)
        r_ = max(int(w["left"]) + int(w["width"]) for w in ws)
        b_ = max(int(w["top"]) + int(w["height"]) for w in ws)
        lines.append(Line(page, len(lines) + 1, " ".join(w["text"] for w in ws), (l_, t_, r_, b_),
                          round(sum(float(w["conf"]) for w in ws) / len(ws), 1)))
    return lines


def read(pdf: Path, sha256: str | None = None) -> dict:
    """{'ok': bool, 'engine': str, 'lines': [Line...], 'problem': str|None}."""
    exe = tesseract_path()
    if exe is None:
        return {"ok": False, "engine": None, "lines": [],
                "problem": "Tesseract not found (install it with the Hindi language pack, "
                           "or set SR_TESSERACT); the memo was not read"}
    sha = sha256 or hashlib.sha256(pdf.read_bytes()).hexdigest()
    engine = f"{tesseract_version(exe)} -l {LANGS} --psm {PSM}"
    key = hashlib.sha256(f"{sha}|{engine}".encode()).hexdigest()[:32]
    cached = CACHE / f"{key}.json"
    if cached.is_file():
        d = json.loads(cached.read_text(encoding="utf-8"))
        return {"ok": True, "engine": engine, "problem": None,
                "lines": [Line(**{**x, "bbox": tuple(x["bbox"])}) for x in d["lines"]]}
    lines: list[Line] = []
    with tempfile.TemporaryDirectory() as td:
        for p, data in enumerate(page_images(pdf), start=1):
            img = Path(td) / f"p{p}.img"
            img.write_bytes(data)
            run = subprocess.run([exe, str(img), "stdout", "-l", LANGS, "--psm", PSM, "tsv"],
                                 capture_output=True, timeout=300)
            if run.returncode != 0:
                return {"ok": False, "engine": engine, "lines": [],
                        "problem": f"Tesseract failed: {run.stderr.decode('utf-8', 'replace')[-300:]}"}
            lines += _lines_from_tsv(run.stdout.decode("utf-8", "replace"), p)
    CACHE.mkdir(parents=True, exist_ok=True)
    cached.write_text(json.dumps({"engine": engine, "lines": [asdict(x) for x in lines]},
                                 ensure_ascii=False), encoding="utf-8")
    return {"ok": True, "engine": engine, "lines": lines, "problem": None}


def locate(pdf: Path, locator: str) -> tuple[list[str], int, "Line"]:
    """`ocr:page:P/line:L` -> (all OCR lines of that page as text, 0-based index, the Line)."""
    if not locator.startswith("ocr:page:"):
        raise ValueError(locator)
    page_s, line_s = locator[len("ocr:page:"):].split("/line:")
    res = read(pdf)
    if not res["ok"]:
        raise LookupError(res["problem"])
    page = [x for x in res["lines"] if x.page == int(page_s)]
    i = int(line_s) - 1
    if not 0 <= i < len(page):
        raise IndexError(locator)
    return [x.text for x in page], i, page[i]


def reread_line(pdf: Path, line: "Line", whitelist: str, sha256: str | None = None) -> str | None:
    """Second, constrained reading of one line (crop + --psm 7 + character whitelist), as the
    Tesseract docs advise for fields of known alphabet. None when Tesseract is unavailable."""
    from PIL import Image

    exe = tesseract_path()
    if exe is None:
        return None
    sha = sha256 or hashlib.sha256(pdf.read_bytes()).hexdigest()
    engine = f"{tesseract_version(exe)} -l eng --psm 7 wl={whitelist}"
    key = hashlib.sha256(f"{sha}|{engine}|{line.page}|{line.bbox}".encode()).hexdigest()[:32]
    cached = CACHE / f"re_{key}.txt"
    if cached.is_file():
        return cached.read_text(encoding="utf-8")
    img = Image.open(io.BytesIO(page_images(pdf)[line.page - 1]))
    l_, t_, r_, b_ = line.bbox
    pad = 12
    crop = img.crop((max(0, l_ - pad), max(0, t_ - pad), min(img.width, r_ + pad), min(img.height, b_ + pad)))
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "line.png"
        crop.save(f)
        run = subprocess.run([exe, str(f), "stdout", "-l", "eng", "--psm", "7",
                              "-c", f"tessedit_char_whitelist={whitelist}"], capture_output=True, timeout=120)
    text = run.stdout.decode("utf-8", "replace").strip() if run.returncode == 0 else ""
    CACHE.mkdir(parents=True, exist_ok=True)
    cached.write_text(text, encoding="utf-8")
    return text
