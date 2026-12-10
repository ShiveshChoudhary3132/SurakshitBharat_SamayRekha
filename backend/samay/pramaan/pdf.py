"""Pramaan-Check for PDFs: revision history, signature coverage, producer and date metadata.

Checks
  REV  incremental-update count (each update appends a revision to the file)
  SIG  signature /ByteRange coverage: does the signed range reach the end of the file?
       (structure only: the cryptographic signature and certificate are NOT validated)
  PRD  DocInfo Producer/Creator vs XMP pdf:Producer / xmp:CreatorTool
  DTS  DocInfo ModDate vs XMP xmp:ModifyDate
  DIF  text of the signed revision vs the current file (when a signed revision exists)
  OBJ  what the bytes after the signature define (and DocMDP permission, if certified)
  SHD  shadow-attack traces (Mainka, Mladenov & Rohlmann, NDSS 2021): an object whose type changes
       after signing, the same object defined twice inside one signed revision, or the permanent
       document /ID changing between revisions
"""
from __future__ import annotations

import difflib
import io
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from samay.pramaan.jpeg import Assessment, Check

DATE_TOLERANCE = timedelta(seconds=60)


def pdf_date(s: str | None) -> datetime | None:
    if not s:
        return None
    m = re.match(r"D:(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?([Zz+\-])?(\d{2})?'?(\d{2})?'?", str(s))
    if not m:
        return None
    y, mo, d, h, mi, se = (int(g) if g else dflt for g, dflt in zip(m.groups()[:6], (0, 1, 1, 0, 0, 0)))
    tz = timezone.utc
    if m.group(7) in ("+", "-"):
        off = timedelta(hours=int(m.group(8) or 0), minutes=int(m.group(9) or 0))
        tz = timezone(off if m.group(7) == "+" else -off)
    return datetime(y, mo, d, h, mi, se, tzinfo=tz)


def xmp_date(s: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(s) if s else None
    except ValueError:
        return None


def _xmp_fields(xml: bytes) -> dict:
    out = {}
    for tag in ("xmp:ModifyDate", "xmp:CreateDate", "xmp:CreatorTool", "pdf:Producer"):
        m = re.search(rf"<{tag}>([^<]*)</{tag}>".encode(), xml) or \
            re.search(rf'{tag}="([^"]*)"'.encode(), xml)
        if m:
            out[tag] = m.group(1).decode("utf-8", "replace").strip()
    return out


def _text(data: bytes) -> list[str]:
    import pypdf

    reader = pypdf.PdfReader(io.BytesIO(data))
    return [ln for p in reader.pages for ln in (p.extract_text() or "").splitlines()]


OBJ_RE = re.compile(rb"(?<![0-9])(\d{1,7})\s+(\d{1,5})\s+obj\b")
# DocMDP /P: 1 = no changes allowed; 2 = form filling and signing; 3 = also annotations.
MDP_ALLOWS = {1: set(), 2: {"form field", "signature", "document catalog"},
              3: {"form field", "signature", "document catalog", "annotation", "page"}}  # page: its /Annots list


def _classify(pdf, num: int, gen: int, content_ids: set) -> str:
    if (num, gen) in content_ids:
        return "page content"
    o = pdf.get_object((num, gen))
    t = str(o.get("/Type", "")) if hasattr(o, "get") else ""
    if t == "/Annot" or (hasattr(o, "get") and "/Subtype" in o and "/Rect" in o and "/FT" not in o):
        return "annotation" if str(o.get("/Subtype", "")) != "/Widget" else "form field"
    if hasattr(o, "get") and ("/FT" in o or str(o.get("/Subtype", "")) == "/Widget"):
        return "form field"
    if t == "/Sig" or (hasattr(o, "get") and "/ByteRange" in o):
        return "signature"
    if t in ("/Page", "/Pages", "/Catalog", "/XObject", "/Font", "/Metadata"):
        return {"/Page": "page", "/Pages": "page tree", "/Catalog": "document catalog", "/XObject": "image or form XObject",
                "/Font": "font", "/Metadata": "XMP metadata"}[t]
    if hasattr(o, "get") and ("/Producer" in o or "/ModDate" in o or "/Title" in o):
        return "document info"
    return "other object"


def _post_sign_objects(data: bytes, covered_end: int) -> Check:
    """What the bytes appended after the signature define (cf. Mladenov et al. 2019; Mainka et al.
    2021; Rohlmann et al. 2021): page content, annotations, form fields, metadata; added or replaced."""
    import pikepdf

    before = {(int(n), int(g)) for n, g in OBJ_RE.findall(data[:covered_end])}
    after = [(int(n), int(g)) for n, g in OBJ_RE.findall(data[covered_end:])]
    with pikepdf.open(io.BytesIO(data)) as pdf:
        content_ids = set()
        for page in pdf.pages:
            c = page.obj.get("/Contents")
            for x in (c if isinstance(c, pikepdf.Array) else [c] if c is not None else []):
                if getattr(x, "objgen", (0, 0)) != (0, 0):
                    content_ids.add(x.objgen)
        kinds = [(o, _classify(pdf, *o, content_ids), "replaced" if o in before else "added")
                 for o in dict.fromkeys(after)]
        perm = None
        perms = pdf.Root.get("/Perms")
        sig = perms.get("/DocMDP") if perms is not None else None
        for r in (sig.get("/Reference") or []) if sig is not None else []:
            if str(r.get("/TransformMethod", "")) == "/DocMDP":
                params = r.get("/TransformParams")
                perm = int(params.get("/P", 2)) if params is not None else 2  # absent /P means 2
    summary = "; ".join(f"{k} obj {n} {how}" for (n, _g), k, how in kinds) or "no object definitions"
    if perm is not None:
        bad = [k for _o, k, _h in kinds if k not in MDP_ALLOWS.get(perm, set()) | {"document info", "XMP metadata"}]
        return Check("OBJ", "Objects written after signing", "flag" if bad else "pass",
                     f"certified with DocMDP P={perm}; after signing: {summary}"
                     + (f". Not permitted by P={perm}: {', '.join(sorted(set(bad)))}" if bad else ""))
    visible = [k for _o, k, _h in kinds if k in ("page content", "annotation", "form field", "page",
                                                   "image or form XObject", "font")]
    return Check("OBJ", "Objects written after signing", "flag" if visible else "info",
                 f"after signing: {summary}" + (". These change what a reader sees." if visible else ""))


def _type_of(o) -> str:
    if o is None or not hasattr(o, "get"):
        return ""
    return "/".join(str(o.get(k)).lstrip("/") for k in ("/Type", "/Subtype", "/FT") if o.get(k) is not None)


def _shadow(data: bytes, covered_end: int, eofs: list[int]) -> Check:
    import pikepdf

    notes = []
    # 1. duplicate definitions inside one signed revision (prepared hide-and-replace)
    start = 0
    for end in [e for e in eofs if e <= covered_end] or [covered_end]:
        seen: dict = {}
        for n, g in OBJ_RE.findall(data[start:end]):
            seen[(int(n), int(g))] = seen.get((int(n), int(g)), 0) + 1
        dup = sorted(k for k, v in seen.items() if v > 1)
        if dup:
            notes.append(f"object(s) {', '.join(str(n) for n, _ in dup)} defined twice inside one signed revision")
        start = end
    # 2. type changed after signing (hide: a redefined object becomes something else)
    after = {(int(n), int(g)) for n, g in OBJ_RE.findall(data[covered_end:])}
    try:
        with pikepdf.open(io.BytesIO(data[:covered_end])) as old, pikepdf.open(io.BytesIO(data)) as new:
            for og in sorted(after):
                try:
                    a, b = _type_of(old.get_object(og)), _type_of(new.get_object(og))
                except Exception:  # noqa: BLE001 - absent before signing: an added object, not a change
                    continue
                if a and b and a != b:
                    notes.append(f"obj {og[0]} was {a} when signed, is {b} now")
            ida = [bytes(x) for x in old.trailer.get("/ID", [])] if "/ID" in old.trailer else []
            idb = [bytes(x) for x in new.trailer.get("/ID", [])] if "/ID" in new.trailer else []
            if ida and idb and ida[0] != idb[0]:
                notes.append("the document's permanent /ID (first element) changed after signing")
    except Exception as e:  # noqa: BLE001 - reported, not raised
        if not notes:
            return Check("SHD", "Shadow-attack traces", "na", f"could not compare revisions: {e}")
        notes.append("the signed revision could not be opened on its own to compare object types")
    return Check("SHD", "Shadow-attack traces", "flag" if notes else "pass",
                 "; ".join(notes) if notes else "no type changes, duplicate definitions or /ID change around the signature")


def assess(path: Path) -> Assessment:
    import pikepdf

    data = path.read_bytes()
    checks: list[Check] = []
    eofs = [m.end() for m in re.finditer(rb"%%EOF\r?\n?", data)]
    revisions = len(eofs)
    checks.append(Check("REV", "Incremental updates", "info" if revisions > 1 else "pass",
                        f"{revisions} revision(s): {revisions - 1} incremental update(s) appended"
                        + (" after the original" if revisions > 1 else ""),
                        f"bytes:{eofs[0]}-{len(data) - 1}" if revisions > 1 else None))

    with pikepdf.open(io.BytesIO(data)) as pdf:
        info = {str(k): str(v) for k, v in pdf.docinfo.items()} if pdf.docinfo else {}
        xmp = _xmp_fields(pdf.Root.Metadata.read_bytes()) if "/Metadata" in pdf.Root else {}
        sigs = []
        if "/AcroForm" in pdf.Root and "/Fields" in pdf.Root.AcroForm:
            for fld in pdf.Root.AcroForm.Fields:
                v = fld.get("/V")
                if fld.get("/FT") == "/Sig" and v is not None and "/ByteRange" in v:
                    sigs.append({"name": str(fld.get("/T", "")), "byte_range": [int(x) for x in v.ByteRange],
                                 "signed_at": str(v.get("/M", "")), "signer": str(v.get("/Name", ""))})
        # qpdf quietly repairs a damaged file (broken xref, wrong startxref, bad offsets) and every
        # later check then reads its reconstruction, not the bytes as written. Its warnings say so.
        repairs = [re.sub(r"^stream <[^>]*>:\s*", "", w) for w in pdf.get_warnings()]
    checks.append(Check("XRF", "File structure (cross-reference table)", "flag" if repairs else "pass",
                        f"the PDF reader had to repair the file: {'; '.join(dict.fromkeys(repairs[:3]))}"
                        if repairs else "cross-reference table read without repair"))

    # SIG
    post_sign = None
    if not sigs:
        checks.append(Check("SIG", "Signature byte-range coverage", "na", "no signature dictionary"))
    for s in sigs:
        a, b, c, d = s["byte_range"]
        covered_end = c + d
        if a != 0:
            checks.append(Check("SIG", "Signature byte-range coverage", "flag",
                                f"{s['name']}: signed range does not start at byte 0"))
        elif covered_end < len(data):
            extra = len(data) - covered_end
            later = sum(1 for e in eofs if e > covered_end)
            post_sign = (covered_end, s)
            checks.append(Check("SIG", "Signature byte-range coverage", "flag",
                                f"{s['name']} (signed {s['signed_at']} by {s['signer']}) covers bytes "
                                f"0–{covered_end - 1}; {extra} bytes ({later} revision(s)) were appended "
                                f"after signing and are NOT covered by the signature",
                                f"bytes:{covered_end}-{len(data) - 1}"))
        else:
            checks.append(Check("SIG", "Signature byte-range coverage", "pass",
                                f"{s['name']} covers the whole file except its own /Contents "
                                f"(cryptographic validity not checked)"))

    # PRD
    pairs = [("/Producer", "pdf:Producer"), ("/Creator", "xmp:CreatorTool")]
    diffs = [f"DocInfo {k[1:]} '{info[k]}' vs XMP {x} '{xmp[x]}'" for k, x in pairs
             if k in info and x in xmp and info[k] != xmp[x]]
    checks.append(Check("PRD", "Producer / creator agreement", "flag" if diffs else
                        ("pass" if xmp else "na"),
                        "; ".join(diffs) if diffs else ("DocInfo and XMP agree" if xmp else "no XMP metadata")))

    # DTS
    di, xd = pdf_date(info.get("/ModDate")), xmp_date(xmp.get("xmp:ModifyDate"))
    if di and xd:
        gap = abs(di - xd)
        checks.append(Check("DTS", "DocInfo vs XMP modification date",
                            "flag" if gap > DATE_TOLERANCE else "pass",
                            f"DocInfo ModDate {di.isoformat()} vs XMP ModifyDate {xd.isoformat()}"
                            + (f"; {gap} apart: one metadata block was updated without the other"
                               if gap > DATE_TOLERANCE else "")))
    else:
        checks.append(Check("DTS", "DocInfo vs XMP modification date", "na", "one of the dates is absent"))

    # DIF
    changed = []
    if post_sign:
        try:
            before, after = _text(data[:post_sign[0]]), _text(data)
            for ln in difflib.unified_diff(before, after, lineterm="", n=0):
                if ln[:1] in "+-" and not ln.startswith(("+++", "---")):
                    changed.append(ln)
            checks.append(Check("DIF", "Signed revision vs current text", "flag" if changed else "pass",
                                ("text changed after signing: " + " | ".join(changed)) if changed
                                else "visible text identical to the signed revision"))
        except Exception as e:  # noqa: BLE001 - reported, not raised
            checks.append(Check("DIF", "Signed revision vs current text", "na", f"could not compare: {e}"))

    if post_sign:
        try:
            checks.append(_post_sign_objects(data, post_sign[0]))
        except Exception as e:  # noqa: BLE001 - reported, not raised
            checks.append(Check("OBJ", "Objects written after signing", "na", f"could not classify: {e}"))
        checks.append(_shadow(data, post_sign[0], eofs))

    flags = {c.id for c in checks if c.outcome == "flag"}
    locs = [c.locator for c in checks if c.outcome == "flag" and c.locator]
    if "SIG" in flags:
        return Assessment("Anomalous", "PRM-PDF-002", "CONFLICT", "Document modified after it was signed",
                          "; ".join(c.detail for c in checks if c.outcome == "flag")
                          + ". The signature attests only to the earlier revision. Obtain the signed "
                            "original and compare.", checks, locs)
    if "XRF" in flags:
        return Assessment("Anomalous", "PRM-PDF-005", "REVIEW", "PDF structure is damaged and had to be repaired to read",
                          "; ".join(c.detail for c in checks if c.outcome == "flag")
                          + ". The other checks describe the reader's reconstruction, not necessarily the file as "
                            "written, so no verdict on the signature or history is given. Obtain an undamaged "
                            "copy (for example the one hashed at seizure) and compare.", checks, locs)
    if flags:
        return Assessment("Anomalous", "PRM-PDF-003", "REVIEW", "PDF metadata is internally inconsistent",
                          "; ".join(c.detail for c in checks if c.outcome == "flag")
                          + ". Common after re-saving in another tool; verify the document's history.",
                          checks, locs)
    if sigs and revisions == 1:
        return Assessment("Consistent", "PRM-PDF-001", "HIGH",
                          "Signed PDF with no changes after signing",
                          "Single revision; signature range covers the whole file; DocInfo and XMP agree. "
                          "Certificate and cryptographic validity were not checked (offline tool).",
                          checks, [])
    return Assessment("Inconclusive", "PRM-PDF-004", "INSUFFICIENT_DATA" if revisions == 1 else "REVIEW",
                      "No signature to test the document against" if revisions == 1
                      else f"Unsigned PDF with {revisions - 1} incremental update(s)",
                      "Without a signature or earlier copy there is no reference for what the document "
                      "said originally.", checks, [])
