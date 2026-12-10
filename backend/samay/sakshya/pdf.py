"""The two export PDFs: the reviewed timeline, and the Section 63 draft (checklist + Part A / Part B
certificates + hash report). Built with reportlab in invariant mode, so the same case state and
generation time give byte-identical files.

Every page carries the draft notice. Amber classes are marked in words as well as colour.
Nothing here concludes anything: it lays out what the analysis and the reviewer recorded.
"""
from __future__ import annotations

from samay.reporting import SCALE_NOTE, strength

import io
import json
from datetime import datetime, timedelta, timezone
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from samay import review
from samay.sakshya.checklist import CD, DISCLAIMER, FAIL, PASS

IST = timezone(timedelta(hours=5, minutes=30))
BLANK = "[BLANK - to be completed by the signatory]"
DRAFT_LINE = "DRAFT for a qualified signatory - not a legal opinion"

AMBER = colors.HexColor("#fdf1dc")
AMBER_INK = colors.HexColor("#8a5a00")
RED = colors.HexColor("#fbe3e1")
RED_INK = colors.HexColor("#a1261b")
GREY = colors.HexColor("#eceae5")
BLUE = colors.HexColor("#e3ecf7")
LINE = colors.HexColor("#b9bcc2")

CLASS_TEXT = {
    "UTC_EXPLICIT": "UTC stated",
    "OFFSET_EXPLICIT": "offset stated",
    "TZ_INFERRED": "TZ INFERRED - verify",
    "NAIVE_ASSUMED_IST": "ASSUMED IST - verify",
    "UNKNOWN": "ZONE UNKNOWN - verify",
}
AMBER_CLASSES = {"TZ_INFERRED", "NAIVE_ASSUMED_IST", "UNKNOWN"}
RESULT_FILL = {PASS: BLUE, FAIL: RED, CD: AMBER}
RESULT_SHORT = {PASS: "PASS", FAIL: "FAIL", CD: "C-D"}

# Built-in PDF fonts are WinAnsi: map the few non-Latin-1 symbols the analysis uses.
_SUBST = {"−": "-", "→": "->", "←": "<-", "₹": "Rs ", "‖": "||", "≥": ">=",
          "≤": "<=", "◆": "*", "✓": "ok", "✗": "x", "✕": "x", "≈": "~",
          chr(0x2014): "-", chr(0x2013): "-", "‘": "'", "’": "'", "“": '"', "”": '"',
          "…": "...", " ": " "}


def clean(s) -> str:
    s = "" if s is None else str(s)
    for a, b in _SUBST.items():
        s = s.replace(a, b)
    return s.encode("cp1252", "replace").decode("cp1252")


def _st(name, size=8.0, bold=False, lead=None, color=colors.black, space=0):
    return ParagraphStyle(name, fontName="Helvetica-Bold" if bold else "Helvetica", fontSize=size,
                          leading=lead or size * 1.25, textColor=color, alignment=TA_LEFT, spaceAfter=space)


S = {
    "h1": _st("h1", 16, True, space=4), "h2": _st("h2", 12, True, space=3), "h3": _st("h3", 9.5, True, space=2),
    "p": _st("p", 8.5, space=3), "small": _st("small", 7), "cell": _st("cell", 7), "cellb": _st("cellb", 7, True),
    "mono": ParagraphStyle("mono", fontName="Courier", fontSize=6.6, leading=8),
    "draft": _st("draft", 9, True, color=RED_INK),
}


def P(text, style="p") -> Paragraph:
    return Paragraph(escape(clean(text)).replace("\n", "<br/>"), S[style])


def ist(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, IST).strftime("%Y-%m-%d %H:%M:%S")


def utc(ts: str) -> str:
    """Ledger ISO timestamp -> 'YYYY-MM-DD HH:MM:SS UTC'."""
    try:
        return datetime.fromisoformat(ts).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    except (TypeError, ValueError):
        return str(ts)


def half_width(lo: int, hi: int) -> str:
    h = (hi - lo) / 2
    if h == 0:
        return "exact"
    if h >= 3_600_000:
        return f"+/-{h / 3_600_000:.1f} h"
    if h >= 60_000:
        return f"+/-{h / 60_000:.1f} min"
    return f"+/-{h / 1000:.1f} s"


def describe(e: dict) -> str:
    p = e["payload"]
    k = e["kind"]
    if k == "DVR_MOTION":
        return f"DVR motion {p.get('channel', '')} {p.get('zone') or ''}".strip()
    if k == "PHOTO":
        return f"Photo {p.get('file')} taken"
    if k == "FILE_MTIME":
        return f"File modified: {p.get('path') or p.get('file')}"
    if k == "CALL":
        other = p.get("name") or p.get("other_party") or e.get("counterparty") or ""
        return f"Call {p.get('direction') or p.get('call_type') or ''} {other} {p.get('duration_s', '')} s".strip()
    if k == "TXN":
        amt = int(p.get("amount_paise") or 0) / 100
        return f"{e.get('actor')} {p.get('dir')} Rs {amt:,.2f} - {p.get('narration', '')}"
    if k == "SMS":
        return f"SMS {p.get('sender') or e.get('actor')}: {p.get('text', '')}"
    return f"{e.get('actor') or '?'}: {p.get('text', '')}"


class _Doc:
    """A document with the draft notice and page numbers on every page."""

    def __init__(self, title: str, case_id: str, generated: str, pagesize):
        self.buf = io.BytesIO()
        self.title, self.case_id, self.generated = title, case_id, generated
        self.doc = SimpleDocTemplate(self.buf, pagesize=pagesize, leftMargin=14 * mm, rightMargin=14 * mm,
                                     topMargin=16 * mm, bottomMargin=14 * mm, title=title,
                                     author="Samay-Rekha (offline)", subject=DRAFT_LINE,
                                     creator="Samay-Rekha", invariant=1)
        self.width = pagesize[0] - 28 * mm

    def _decorate(self, canv, doc):
        w, h = doc.pagesize
        canv.saveState()
        canv.setFont("Helvetica-Bold", 7.5)
        canv.setFillColor(RED_INK)
        canv.drawString(14 * mm, h - 10 * mm, DRAFT_LINE)
        canv.setFillColor(colors.black)
        canv.setFont("Helvetica", 7)
        canv.drawRightString(w - 14 * mm, h - 10 * mm, clean(f"{self.title} | case {self.case_id}"))
        canv.drawString(14 * mm, 8 * mm, clean(f"Generated {self.generated} | synthetic data | offline"))
        canv.drawRightString(w - 14 * mm, 8 * mm, f"page {doc.page}")
        canv.restoreState()

    def build(self, story) -> bytes:
        self.doc.build(story, onFirstPage=self._decorate, onLaterPages=self._decorate)
        return self.buf.getvalue()


def _table(rows, widths, header=True, fills=()):
    t = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    style = [("GRID", (0, 0), (-1, -1), 0.3, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("LEFTPADDING", (0, 0), (-1, -1), 2.5), ("RIGHTPADDING", (0, 0), (-1, -1), 2.5),
             ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), GREY))
    style += list(fills)
    t.setStyle(TableStyle(style))
    return t


def _notice_box(width) -> Table:
    t = Table([[P(DISCLAIMER, "draft")]], colWidths=[width])
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1, RED_INK), ("BACKGROUND", (0, 0), (-1, -1), RED),
                           ("LEFTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 5),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return t


# ================================================================== case data
EVENT_SQL = """SELECT e.*, d.label AS device_label, r.locator, s.file_name, s.sha256
               FROM events e JOIN source_refs r ON r.id=e.source_ref_id JOIN sources s ON s.id=r.source_id
               LEFT JOIN devices d ON d.id=e.device_id WHERE e.case_id=? ORDER BY e.utc_lower, e.id"""


def load_case(conn, case_id: str) -> dict:
    events = []
    for r in conn.execute(EVENT_SQL, (case_id,)):
        d = dict(r)
        d["payload"] = json.loads(d.pop("payload_json") or "{}")
        events.append(d)
    decided = review.states(conn)
    findings = []
    for f in conn.execute("SELECT * FROM findings WHERE case_id=? ORDER BY id", (case_id,)):
        d = dict(f)
        d["basis"] = json.loads(d.pop("basis_json") or "{}")
        d["decision"] = decided["findings"].get(review.finding_fingerprint(conn, f["id"])["fingerprint"])
        d["refs"] = [dict(x) for x in conn.execute(
            """SELECT s.file_name, r.locator FROM finding_refs fr JOIN source_refs r ON r.id=fr.source_ref_id
               JOIN sources s ON s.id=r.source_id WHERE fr.finding_id=? ORDER BY s.file_name, r.id""", (f["id"],))]
        d["event_ids"] = [x[0] for x in conn.execute("SELECT event_id FROM finding_events WHERE finding_id=?",
                                                     (f["id"],))]
        findings.append(d)
    devices = [dict(d) for d in conn.execute("SELECT * FROM devices WHERE case_id=? ORDER BY label", (case_id,))]
    return {"events": events, "findings": findings, "devices": devices, "decided": decided}


def _fmt_offset(ms) -> str:
    if ms is None:
        return "unknown"
    a = abs(ms) / 1000
    m, s = int(a // 60), a - int(a // 60) * 60
    sign = "-" if ms < 0 else "+"
    return f"{sign}{m} m {s:04.1f} s" if m else f"{sign}{s:.1f} s"


# ================================================================== timeline.pdf
def timeline_pdf(conn, case_id: str, generated: str) -> bytes:
    data = load_case(conn, case_id)
    doc = _Doc("Reviewed timeline", case_id, generated, landscape(A4))
    W = doc.width
    live = [e for e in data["events"] if not review.is_rejected(e["payload"])]
    rejected = [e for e in data["events"] if review.is_rejected(e["payload"])]
    open_f = [f for f in data["findings"] if not (f["decision"] and f["decision"]["action"] == "FINDING_DISMISS")]
    dismissed = [f for f in data["findings"] if f["decision"] and f["decision"]["action"] == "FINDING_DISMISS"]
    unreviewed = [f for f in open_f if not f["decision"]]
    # per-row flags: rule findings only; Pramaan results are about the whole file (see Findings)
    flags: dict[int, list[dict]] = {}
    for f in open_f:
        if f["module"] == "pramaan":
            continue
        for eid in f["event_ids"]:
            flags.setdefault(eid, []).append(f)

    story = [P("Samay-Rekha - reviewed timeline", "h1"),
             P(f"Case {case_id}. {len(live)} events on the timeline, {len(rejected)} rejected by a reviewer; "
               f"{len(open_f)} findings open ({len(unreviewed)} not yet reviewed), {len(dismissed)} dismissed."),
             _notice_box(W), Spacer(1, 4),
             P("How to read this", "h2"),
             P("Times are shown in IST (UTC+05:30) for reading; the analysis stores UTC intervals. 'Time' is the "
               "centre of the interval after clock correction and '+/-' is half its width. A class ending in "
               "'verify' (shaded amber) means the file stated no time zone: the time is usable for ordering only "
               "within its width, and a person should check it. Every row names the file and the exact line, row "
               "or byte range it came from."),
             P("Device clocks", "h2")]
    rows = [[P(h, "cellb") for h in ("Device", "Offset vs reference", "Sigma", "Anchors", "Method")]]
    for d in data["devices"]:
        rows.append([P(d["label"], "cell"), P(_fmt_offset(d["clock_offset_ms"]), "cell"),
                     P("-" if d["clock_sigma_ms"] is None else f"{d['clock_sigma_ms'] / 1000:.1f} s", "cell"),
                     P(str(d["anchor_count"]), "cell"), P(d["method"] or "not solved: INSUFFICIENT_DATA", "cell")])
    story += [_table(rows, [W * .12, W * .14, W * .08, W * .07, W * .59]), Spacer(1, 4)]

    decisions = [e for e in review._ledger(conn) if e["action"].split("_")[0] in ("EVENT", "FINDING", "SOURCE")]
    story.append(P("Reviewer decisions (from the custody ledger)", "h2"))
    if decisions:
        rows = [[P(h, "cellb") for h in ("Ledger #", "Time (UTC)", "Reviewer", "Action", "On", "Reason")]]
        for e in decisions:
            on = e.get("file") or e.get("rule_id") or ""
            if e.get("locator"):
                on += f" {e['locator']}"
            if e.get("offset"):
                on += f" -> UTC{e['offset']}"
            rows.append([P(str(e["ledger_id"]), "cell"), P(utc(e["ts"]), "cell"), P(e["reviewer"], "cell"),
                         P(e["action"], "cell"), P(on, "cell"), P(e.get("text") or "", "cell")])
        story.append(_table(rows, [W * .06, W * .14, W * .09, W * .14, W * .22, W * .35]))
    else:
        story.append(P("No reviewer decisions recorded."))

    story += [PageBreak(), P("Events", "h2")]
    rows = [[P(h, "cellb") for h in ("Time (IST)", "+/-", "Zone class", "Device", "What", "Source", "Open findings")]]
    fills = []
    for i, e in enumerate(live, start=1):
        cls = e["provenance_class"]
        rows.append([P(ist((e["utc_lower"] + e["utc_upper"]) // 2), "cell"),
                     P(half_width(e["utc_lower"], e["utc_upper"]), "cell"),
                     P(CLASS_TEXT[cls], "cellb" if cls in AMBER_CLASSES else "cell"),
                     P(e["device_label"] or "-", "cell"), P(describe(e)[:160], "cell"),
                     P(f"{e['file_name']} {e['locator']}\nraw: {e['raw_timestamp']}", "cell"),
                     P(", ".join(f"{f['rule_id']} ({f['status']})" for f in flags.get(e["id"], [])), "cell")])
        if cls in AMBER_CLASSES:
            fills.append(("BACKGROUND", (2, i), (2, i), AMBER))
        worst = {f["status"] for f in flags.get(e["id"], [])}
        if worst:
            fills.append(("BACKGROUND", (6, i), (6, i),
                          RED if "CONFLICT" in worst else AMBER if "REVIEW" in worst else GREY))
    story.append(_table(rows, [W * .12, W * .06, W * .11, W * .07, W * .34, W * .18, W * .12], fills=fills))

    story += [PageBreak(), P("Findings", "h2"),
              P("Status CONFLICT: the evidence contradicts itself. REVIEW: a lead for a person to check. "
                "INSUFFICIENT_DATA: the tool could not decide. Each finding cites the rows it rests on. "
                + SCALE_NOTE)]
    order = {"CONFLICT": 0, "REVIEW": 1, "INSUFFICIENT_DATA": 2, "HIGH": 3}
    for f in sorted(open_f, key=lambda f: (order.get(f["status"], 9), f["rule_id"], f["id"])):
        story.append(_finding_block(f, W))
    if dismissed:
        story += [P("Dismissed by a reviewer", "h2")]
        for f in dismissed:
            story.append(_finding_block(f, W))
    if rejected:
        story += [P("Rows rejected by a reviewer (left out of the analysis)", "h2")]
        rows = [[P(h, "cellb") for h in ("Source", "Raw", "What", "Rejected by", "Reason")]]
        for e in rejected:
            rv = e["payload"]["review"]
            rows.append([P(f"{e['file_name']} {e['locator']}", "cell"), P(e["raw_timestamp"], "cell"),
                         P(describe(e)[:120], "cell"), P(f"{rv['reviewer']} (ledger #{rv['ledger_id']})", "cell"),
                         P(rv.get("reason") or "", "cell")])
        story.append(_table(rows, [W * .18, W * .12, W * .3, W * .14, W * .26]))
    return doc.build(story)


def _finding_block(f: dict, W) -> KeepTogether:
    fill = {"CONFLICT": RED, "REVIEW": AMBER}.get(f["status"], GREY)
    dec = f["decision"]
    state = "not yet reviewed"
    if dec:
        verb = "dismissed" if dec["action"] == "FINDING_DISMISS" else "accepted"
        state = f"{verb} by {dec['reviewer']} (ledger #{dec['ledger_id']})" + (
            f": \"{dec.get('text')}\"" if dec.get("text") else "")
    refs = f["refs"]
    cites = "; ".join(f"{r['file_name']} {r['locator']}" for r in refs[:8]) + (
        f"; and {len(refs) - 8} more" if len(refs) > 8 else "")
    rows = [[P(f"{f['status']}", "cellb"), P(f"{f['rule_id']} - {f['title']}", "cellb")],
            [P("", "cell"), P(f["detail"] or "", "cell")],
            [P("strength", "cell"), P(" ".join(x for x in (strength(f["status"])["scale"],
                                                              strength(f["status"])["words"]) if x), "cell")],
            [P("cites", "cell"), P(cites, "cell")],
            [P("review", "cell"), P(state, "cell")]]
    t = _table(rows, [W * .12, W * .88], header=False, fills=[("BACKGROUND", (0, 0), (0, 0), fill)])
    return KeepTogether([t, Spacer(1, 3)])


# ================================================================== section63_draft.pdf
SHORT = {"S63-HASH": "Hash", "S63-CUSTODY": "Custody", "S63-DEVICE": "Device", "S63-MANNER": "Manner",
         "S63-REGULAR-USE": "Use", "S63-CLOCK": "Clock", "S63-INTEGRITY": "Integrity", "S63-SIGNATORY": "Signed"}
DEVICE_TYPES = "Computer / Storage media | DVR | Mobile | Flash drive | CD/DVD | Server | Cloud | Other"


def certificate_groups(checklist: dict) -> list[dict]:
    """One draft certificate per device grouping; a file the tool could not attribute stands alone."""
    groups: dict[str, list[dict]] = {}
    for ex in checklist["exhibits"]:
        key = ex["devices"][0] if len(ex["devices"]) == 1 else (" + ".join(ex["devices"]) or f"file {ex['file']}")
        groups.setdefault(key, []).append(ex)
    return [{"label": k, "exhibits": v} for k, v in groups.items()]


def section63_pdf(checklist: dict, case_id: str, generated: str, open_findings: int) -> bytes:
    doc = _Doc("Section 63 BSA draft", case_id, generated, A4)
    W = doc.width
    t = checklist["totals"]
    led = checklist["ledger"]
    story = [P("Draft Section 63 BSA certificate and admissibility checklist", "h1"),
             P(f"Case {case_id}. {checklist['act']}."), _notice_box(W), Spacer(1, 6),
             P("What this draft contains", "h2"),
             P("1. A checklist per exhibit: PASS, FAIL or CANNOT-DETERMINE per item, each citing the clause it "
               "relates to. PASS means only that this tool could show the item from the evidence folder and the "
               "custody ledger. CANNOT-DETERMINE means a person must establish it; the tool does not guess.\n"
               "2. Draft certificates in the Part A / Part B layout of the Schedule, one per device grouping, with "
               "the hash values and algorithm filled in. Every field the tool cannot verify is left blank and "
               "marked for the signatory.\n"
               "3. A hash report of every exhibit, to be enclosed with the certificate."),
             P(f"Checklist totals: PASS {t[PASS]}, FAIL {t[FAIL]}, CANNOT-DETERMINE {t[CD]}. Custody ledger at export: "
               f"{'chain of ' + str(led['entries']) + ' entries verified, and every evidence file re-hashed and matched' if led['ok'] else 'DOES NOT VERIFY: ' + str(led['problem'])}. "
               f"Findings open in the analysis: {open_findings} (see the timeline PDF)."),
             P("Items and clauses", "h2")]
    rows = [[P(h, "cellb") for h in ("Item", "Short", "Clause", "What is checked")]]
    for it in checklist["items"]:
        rows.append([P(it["id"], "cell"), P(SHORT.get(it["id"], ""), "cell"), P(it["clause"], "cell"),
                     P(it["label"], "cell")])
    story += [_table(rows, [W * .17, W * .09, W * .28, W * .46]), PageBreak(),
              P("Checklist summary", "h2"),
              P("C-D = CANNOT-DETERMINE. Shading: blue PASS, red FAIL, amber CANNOT-DETERMINE.", "small"),
              Spacer(1, 3)]
    ids = [it["id"] for it in checklist["items"]]
    rows = [[P("Exhibit", "cellb")] + [P(SHORT.get(i, i), "cellb") for i in ids]]
    fills = []
    for r, ex in enumerate(checklist["exhibits"], start=1):
        row = [P(ex["file"], "cell")]
        for c, i in enumerate(ids, start=1):
            res = ex["results"][i]["result"]
            row.append(P(RESULT_SHORT[res], "cellb" if res == FAIL else "cell"))
            fills.append(("BACKGROUND", (c, r), (c, r), RESULT_FILL[res]))
        rows.append(row)
    story += [_table(rows, [W * .28] + [W * .72 / len(ids)] * len(ids), fills=fills), PageBreak(),
              P("Checklist detail", "h2")]
    clause = {it["id"]: it["clause"] for it in checklist["items"]}
    for ex in checklist["exhibits"]:
        rows = [[P(h, "cellb") for h in ("Item", "Clause", "Result", "Basis")]]
        fills = []
        for r, i in enumerate(ids, start=1):
            res = ex["results"][i]
            rows.append([P(i, "cell"), P(clause[i], "cell"), P(res["result"], "cellb"), P(res["basis"], "cell")])
            fills.append(("BACKGROUND", (2, r), (2, r), RESULT_FILL[res["result"]]))
        story.append(KeepTogether([P(f"{ex['file']}", "h3"),
                                   P(f"SHA-256 {ex['sha256']} | {ex['size_bytes']} bytes", "mono"), Spacer(1, 2),
                                   _table(rows, [W * .15, W * .2, W * .13, W * .52], fills=fills), Spacer(1, 6)]))

    for g in certificate_groups(checklist):
        story += [PageBreak()] + _certificate(g, W)

    story += [PageBreak(), P("Hash report (to be enclosed with the certificate)", "h2"),
              P("Algorithm: SHA-256. Each hash was computed when the file was registered, before any parser read "
                "it, and recorded in the hash-chained custody ledger (entry number shown). The bundle's "
                "verify_ledger.py re-checks the chain."), Spacer(1, 3)]
    rows = [[P(h, "cellb") for h in ("Exhibit", "Bytes", "SHA-256", "Registered (UTC)", "Ledger #")]]
    for ex in checklist["exhibits"]:
        rows.append([P(ex["file"], "cell"), P(str(ex["size_bytes"]), "cell"), P(ex["sha256"], "mono"),
                     P(utc(ex["registered_at"]), "cell"), P(str(ex["intake_ledger_id"] or "-"), "cell")])
    story.append(_table(rows, [W * .19, W * .07, W * .52, W * .15, W * .07]))
    return doc.build(story)


def _cert_part(part: str, who: str, exhibits: list[dict], W) -> list:
    def field(label, value=BLANK):
        return [P(label, "cellb"), P(value, "cell")]

    hashes = Table([[P(e["file"], "cell"), P(e["sha256"], "mono")] for e in exhibits], colWidths=[W * .16, W * .53])
    hashes.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0.5),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 0.5), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    rows = [
        field("Name"), field("Son / daughter / spouse of"), field("Residing / employed at"),
        field("Statement", "do hereby solemnly affirm and sincerely state and submit as follows: [the signatory "
              "states the matters below to the best of their knowledge and belief]"),
        field("Device / digital record source (tick)", f"{DEVICE_TYPES}\n{BLANK}"),
        field("Make & model"), field("Colour"), field("Serial number"),
        field("IMEI / UIN / UID / MAC / Cloud ID"),
        field("Any other relevant information about the device / digital record"),
    ]
    if part == "A":
        rows += [field("Lawful control, regular use, proper operation (s.63(2))",
                       f"To be stated by the signatory. The tool cannot establish these.\n{BLANK}"),
                 field("Device owned / maintained / managed / operated by me (select)", BLANK)]
    else:
        rows += [field("Designation"),
                 field("Examination performed by the expert", BLANK)]
    rows += [field("Hash value(s)", ""), [P("", "cell"), hashes],
             field("Algorithm", "SHA-256  (filled by the tool: the hashes above were computed with SHA-256)"),
             field("Hash report", "Enclosed: see the hash report at the end of this draft."),
             field("Name and signature" + (", designation" if part == "B" else "")),
             field("Date (DD/MM/YYYY)"), field("Time (IST, hh:mm 24-hour)"), field("Place")]
    t = _table(rows, [W * .3, W * .7], header=False)
    return [P(f"Part {part} - to be filled by {who}", "h3"), t, Spacer(1, 6)]


def _certificate(g: dict, W) -> list:
    files = ", ".join(e["file"] for e in g["exhibits"])
    head = [P(f"Draft certificate - records grouped as '{g['label']}'", "h2"),
            P(f"Electronic records: {files}. The grouping is this tool's; the signatory decides what one "
              f"certificate covers.", "small"),
            Spacer(1, 2), _notice_box(W), Spacer(1, 4)]
    return (head + _cert_part("A", "the party producing the record", g["exhibits"], W)
            + [PageBreak()] + _cert_part("B", "the expert", g["exhibits"], W))
