"""FastAPI service. No outbound network calls anywhere in this process.

Cases: the demo case lives in the main database. Each uploaded evidence folder becomes its own case
(id "UP-" + 20 random hex digits) with its own folder, database, exports and signing keys under
SR_UPLOAD_ROOT, so one visitor's upload is never visible from another's. A request names its case
with the X-SR-Case header (or ?case= for links and images); without one it is the demo case. The
random id is the only thing that grants access to an upload, so treat it like a password."""
from __future__ import annotations

import contextvars
import json
import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel

from samay.reporting import strength
from samay import custody, review
from samay.adapters.base import parse_row_locator
from samay.clock.anchors import RULES
from samay.db import store
from samay.ingest import ingest_folder

ROOT = Path(__file__).resolve().parents[3]
DB_PATH = Path(os.environ.get("SR_DB", ROOT / "var" / "samay.db"))
EXPORT_DIR = Path(os.environ.get("SR_EXPORTS", ROOT / "var" / "exports"))
DEMO_FOLDER = Path(os.environ.get("SR_DEMO_FOLDER", ROOT / "data" / "case_DEMO-01" / "exhibits"))
# A client-supplied ingest folder must lie inside this root. Without the limit any caller could make
# the API hash, register and then serve (through the source viewer) any folder the process can read.
EVIDENCE_ROOT = Path(os.environ.get("SR_EVIDENCE_ROOT", ROOT / "data")).resolve()
DEMO_CASE = "SBIC/2026/DEMO-01"
DEMO_TAMPER = os.environ.get("SR_DEMO_TAMPER", "1") == "1"
# Hosting: the demo is shared by every visitor, so a hosted deployment makes it read-only
# (SR_DEMO_READONLY=1) and seeds it on start (SR_SEED_DEMO=1). Uploads get limits and a lifetime.
DEMO_READONLY = os.environ.get("SR_DEMO_READONLY", "0") == "1"
SEED_DEMO = os.environ.get("SR_SEED_DEMO", "0") == "1"
UPLOAD_ROOT = Path(os.environ.get("SR_UPLOAD_ROOT", ROOT / "var" / "uploads")).resolve()
UPLOAD_MAX_MB = float(os.environ.get("SR_UPLOAD_MAX_MB", "100"))
UPLOAD_MAX_FILES = int(os.environ.get("SR_UPLOAD_MAX_FILES", "2000"))
UPLOAD_TTL_H = float(os.environ.get("SR_UPLOAD_TTL_H", "0"))  # 0: kept until deleted
CORS_ORIGINS = [o.strip() for o in os.environ.get(
    "SR_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",") if o.strip()]
UPLOAD_ID = re.compile(r"^UP-[0-9a-f]{20}$")
# write endpoints refused on the demo case when it is read-only
_DEMO_WRITES = ("/api/ingest", "/api/review/", "/api/ledger/seal", "/api/ledger/demo-", "/api/custody/seizure")
_case: contextvars.ContextVar[str] = contextvars.ContextVar("case", default=DEMO_CASE)


def current_case() -> str:
    return _case.get()


def case_param(case_id: str | None = Query(None)) -> str:
    """`?case_id=` if given, else the case the request selected."""
    return case_id or _case.get()


def _upload_dir(cid: str) -> Path:
    if not UPLOAD_ID.match(cid or "") or not (UPLOAD_ROOT / cid).is_dir():
        raise HTTPException(404, "unknown or expired upload")
    return UPLOAD_ROOT / cid

_db_lock = threading.Lock()


def _one_request_at_a_time(request: Request):
    """FastAPI runs these sync endpoints on a thread pool, and they all share one SQLite connection.
    Interleaved, one request's commit or rollback covers another's half-done writes, two ledger
    appends race for the same id, and cursors collide ('bad parameter or other API misuse').
    Each request therefore holds the connection for its whole duration. threading.Lock (not
    RLock) because FastAPI may enter and leave this dependency on different threads.
    A file upload only writes its own file and touches no database, so it does not wait: a slow
    upload must not hold up everyone else."""
    if request.method == "PUT" and request.url.path.startswith("/api/uploads/"):
        yield
        return
    with _db_lock:
        yield


app = FastAPI(title="Samay-Rekha", version="0.2.0", dependencies=[Depends(_one_request_at_a_time)])


@app.middleware("http")
async def _select_case(request: Request, call_next):
    cid = request.headers.get("x-sr-case") or request.query_params.get("case") or DEMO_CASE
    if cid != DEMO_CASE and not (UPLOAD_ID.match(cid) and (UPLOAD_ROOT / cid).is_dir()):
        return JSONResponse({"detail": "unknown or expired case: upload the folder again"}, status_code=404)
    if (DEMO_READONLY and cid == DEMO_CASE and request.method != "GET"
            and request.url.path.startswith(_DEMO_WRITES)):
        return JSONResponse({"detail": "the demo case is read-only on this site; upload your own evidence "
                                       "folder to review, seal or reload"}, status_code=403)
    token = _case.set(cid)
    try:
        return await call_next(request)
    finally:
        _case.reset(token)


# added last, so it is the outermost layer and error responses above carry CORS headers too
app.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])

_conn = None  # the demo case's connection (tests swap it with set_connection)
_conns: dict[str, object] = {}  # uploaded cases
_tampered: dict[str, dict[int, str | None]] = {}  # per case


def conn():
    global _conn
    cid = _case.get()
    if cid == DEMO_CASE:
        if _conn is None:
            _conn = store.connect(DB_PATH)
        return _conn
    if cid not in _conns:
        _conns[cid] = store.connect(_upload_dir(cid) / "samay.db")
    return _conns[cid]


def export_dir() -> Path:
    cid = _case.get()
    return EXPORT_DIR if cid == DEMO_CASE else _upload_dir(cid) / "exports"


def set_connection(c) -> None:  # used by tests
    global _conn
    _conn = c


class SeizureRequest(BaseModel):
    case_id: str | None = None
    device: str
    seized_at: str  # ISO 8601 with offset
    reviewer: str = "IO-demo"
    basis: str = "entered from seizure memo"


class IngestRequest(BaseModel):
    case_id: str | None = None
    folder: str | None = None


@app.get("/api/health")
def health():
    return {"ok": True, "network": "none", "demo_readonly": DEMO_READONLY,
            "upload": {"max_mb": UPLOAD_MAX_MB, "max_files": UPLOAD_MAX_FILES, "ttl_hours": UPLOAD_TTL_H or None}}


def _evidence_folder(raw: str) -> Path:
    """Resolve a requested folder (relative paths are taken from EVIDENCE_ROOT) and refuse anything
    outside the root, including `..` and links that resolve outside it."""
    p = Path(raw)
    folder = (p if p.is_absolute() else EVIDENCE_ROOT / p).resolve()
    root = os.path.normcase(str(EVIDENCE_ROOT))
    try:
        inside = os.path.commonpath([root, os.path.normcase(str(folder))]) == root
    except ValueError:  # different drives on Windows
        inside = False
    if not inside:
        raise HTTPException(403, "folder must be inside the evidence root (SR_EVIDENCE_ROOT)")
    return folder


@app.post("/api/ingest")
def ingest(req: IngestRequest):
    cid = current_case()
    if cid != DEMO_CASE:  # an uploaded case only ever reads its own folder
        folder = _upload_dir(cid) / "exhibits"
    else:
        folder = _evidence_folder(req.folder) if req.folder else DEMO_FOLDER
    try:
        rep = ingest_folder(conn(), folder, case_id=cid if cid != DEMO_CASE else (req.case_id or DEMO_CASE))
    except FileNotFoundError:
        raise HTTPException(404, f"folder not found: {folder}")
    # _tampered is kept: ingest only appends to the ledger, so the saved originals still belong to
    # those rows, and demo-restore must still be able to put them back after a reload.
    return {"case_id": rep.case_id, "events": rep.events, "files": rep.files, "steps": rep.steps,
            "integrity": rep.integrity}


EVENT_SQL = """SELECT e.*, d.label AS device_label, r.locator, r.extractor, r.extractor_version,
                  s.id AS source_id, s.file_name, s.sha256
           FROM events e
           JOIN source_refs r ON r.id = e.source_ref_id
           JOIN sources s ON s.id = r.source_id
           LEFT JOIN devices d ON d.id = e.device_id"""


def _event_dict(r) -> dict:
    d = dict(r)
    d["payload"] = json.loads(d.pop("payload_json") or "{}")
    return d


@app.get("/api/events")
def events(case_id: str = Depends(case_param)):
    rows = conn().execute(EVENT_SQL + " WHERE e.case_id = ? ORDER BY e.utc_lower, e.id",
                          (case_id,)).fetchall()
    out = [_event_dict(r) for r in rows]
    return {"case_id": case_id, "count": len(out), "events": out}


@app.get("/api/events/{event_id}")
def event(event_id: int):
    r = conn().execute(EVENT_SQL + " WHERE e.id = ?", (event_id,)).fetchone()
    if r is None:
        raise HTTPException(404, "no such event")
    d = _event_dict(r)
    d["transforms"] = [dict(t) for t in conn().execute(
        "SELECT op, before, after, reason, ts, actor FROM transforms WHERE event_id=? ORDER BY id",
        (event_id,))]
    return d


@app.get("/api/devices")
def devices(case_id: str = Depends(case_param)):
    devs = [dict(d) for d in conn().execute("SELECT * FROM devices WHERE case_id=? ORDER BY label", (case_id,))]
    anchors = [dict(a) for a in conn().execute(
        """SELECT a.*, da.label AS dev_a, db.label AS dev_b,
                  ea.raw_timestamp AS raw_a, eb.raw_timestamp AS raw_b, ea.kind AS kind_a, eb.kind AS kind_b,
                  ra.locator AS loc_a, rb.locator AS loc_b, sa.file_name AS file_a,
                  sb.file_name AS file_b, ea.source_ref_id AS ref_a, eb.source_ref_id AS ref_b,
                  json_extract(ea.payload_json,'$.reading_ms') -
                  json_extract(eb.payload_json,'$.reading_ms') AS measured_ms
           FROM anchors a
           JOIN events ea ON ea.id = a.event_a JOIN events eb ON eb.id = a.event_b
           JOIN devices da ON da.id = ea.device_id JOIN devices db ON db.id = eb.device_id
           JOIN source_refs ra ON ra.id = ea.source_ref_id JOIN source_refs rb ON rb.id = eb.source_ref_id
           JOIN sources sa ON sa.id = ra.source_id JOIN sources sb ON sb.id = rb.source_id
           WHERE ea.case_id = ? ORDER BY a.id""", (case_id,))]
    for a in anchors:
        rule, _, refused = a["match_rule"].partition("|REFUSED:")
        a["rule"], a["refused"] = rule, refused or None
        r = RULES.get(rule)
        a["rule_sigma_ms"], a["rule_basis"] = (r.sigma_ms, r.basis) if r else (None, None)
        a["expected_lag_ms"] = r.lag_sign(a["kind_a"], a["kind_b"]) * r.lag_mean_ms if r else 0
    return {"devices": devs, "anchors": anchors}


@app.get("/api/findings")
def findings(case_id: str = Depends(case_param)):
    out = []
    decided = review.states(conn())["findings"]
    for f in conn().execute("SELECT * FROM findings WHERE case_id=? ORDER BY id", (case_id,)):
        d = dict(f)
        # Ids are reissued whenever the analysis re-runs; the fingerprint names the same finding across runs.
        d["fingerprint"] = review.finding_fingerprint(conn(), f["id"])["fingerprint"]
        dec = decided.get(d["fingerprint"])
        d["review"] = None if not dec else {
            "state": "DISMISSED" if dec["action"] == "FINDING_DISMISS" else "ACCEPTED",
            "reviewer": dec["reviewer"], "reason": dec.get("text"), "ledger_id": dec["ledger_id"], "ts": dec["ts"]}
        d["basis"] = json.loads(d.pop("basis_json") or "{}")
        d["strength"] = strength(d["status"])
        d["source_refs"] = [dict(r) for r in conn().execute(
            """SELECT fr.source_ref_id, r.locator, s.file_name FROM finding_refs fr
               JOIN source_refs r ON r.id = fr.source_ref_id JOIN sources s ON s.id = r.source_id
               WHERE fr.finding_id=?""", (f["id"],))]
        d["event_ids"] = [r[0] for r in conn().execute(
            "SELECT event_id FROM finding_events WHERE finding_id=?", (f["id"],))]
        out.append(d)
    return {"findings": out}


# ------------------------------------------------------------------ human review
class EventReview(BaseModel):
    event_id: int
    action: str                 # ACCEPT | REJECT | REOPEN
    reviewer: str
    reason: str | None = None


class FindingReview(BaseModel):
    finding_id: int
    action: str                 # ACCEPT | DISMISS | REOPEN
    reviewer: str
    reason: str | None = None


class TzCorrection(BaseModel):
    source_id: int
    offset: str | None          # "+04:00"; null reverts to the file's own reading
    reviewer: str
    reason: str | None = None


def _case_of_event(event_id: int) -> str:
    r = conn().execute("SELECT case_id FROM events WHERE id=?", (event_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such event")
    return r["case_id"]


@app.post("/api/review/event")
def review_event(req: EventReview):
    """Accept leaves the analysis alone. Reject / Reopen change its inputs, so everything is
    re-propagated and the diff is returned."""
    case = _case_of_event(req.event_id)
    try:
        entry = review.record_event(conn(), req.event_id, req.action.upper(), req.reviewer, req.reason)
    except review.ReviewError as e:
        raise HTTPException(422, str(e))
    out = {"ledger_entry": entry}
    if req.action.upper() in ("REJECT", "REOPEN"):
        out["diff"] = _slim(review.repropagate(conn(), case))
    return out


@app.post("/api/review/finding")
def review_finding(req: FindingReview):
    try:
        return {"ledger_entry": review.record_finding(conn(), req.finding_id, req.action.upper(),
                                                      req.reviewer, req.reason)}
    except review.ReviewError as e:
        raise HTTPException(422, str(e))


class ClockOffset(BaseModel):
    device: str
    offset_ms: int | None       # device reading minus true time; null removes the manual value
    sigma_ms: int | None = None
    reviewer: str
    reason: str | None = None


@app.post("/api/review/clock")
def review_clock(req: ClockOffset, case_id: str = Depends(case_param)):
    """Set a device's clock offset by hand (or remove it), then re-run everything on it."""
    try:
        entry = review.record_clock(conn(), case_id, req.device, req.offset_ms, req.sigma_ms,
                                    req.reviewer, req.reason)
    except review.ReviewError as e:
        raise HTTPException(422, str(e))
    return {"ledger_entry": entry, "diff": _slim(review.repropagate(conn(), case_id))}


@app.post("/api/review/source-tz")
def review_source_tz(req: TzCorrection, case_id: str = Depends(case_param)):
    try:
        entry = review.record_tz(conn(), req.source_id, req.offset, req.reviewer, req.reason)
    except review.ReviewError as e:
        raise HTTPException(422, str(e))
    return {"ledger_entry": entry, "diff": _slim(review.repropagate(conn(), case_id))}


def _slim(d: dict) -> dict:
    d = dict(d)
    d.pop("steps", None)
    return d


# ------------------------------------------------------------------ source viewer
def _source_row(ref_id: int):
    r = conn().execute(
        """SELECT r.*, s.file_name, s.sha256, s.mime, s.size_bytes, s.tech_profile_json
           FROM source_refs r JOIN sources s ON s.id = r.source_id WHERE r.id = ?""",
        (ref_id,)).fetchone()
    if r is None:
        raise HTTPException(404, "no such source_ref")
    return r


@app.get("/api/source-refs/{ref_id}")
def source_ref(ref_id: int, context: int = Query(40, ge=0, le=500)):
    r = _source_row(ref_id)
    path = Path(json.loads(r["tech_profile_json"])["path"])
    if not path.is_file():  # moved or deleted since ingest (CUST-003): say so instead of a bare 500
        raise HTTPException(404, f"{r['file_name']} is no longer at its registered path {path}")
    base = {"source_ref_id": ref_id, "file_name": r["file_name"], "sha256": r["sha256"],
            "mime": r["mime"], "size_bytes": r["size_bytes"], "locator": r["locator"],
            "extractor": r["extractor"], "extractor_version": r["extractor_version"]}
    span = parse_row_locator(r["locator"])
    if span is not None:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        first, last = span
        lo, hi = max(1, first - context), min(len(lines), last + context)
        return {**base, "view": "text", "highlight": [first, last], "total_lines": len(lines),
                "lines": [{"n": n, "text": lines[n - 1]} for n in range(lo, hi + 1)]}
    if r["locator"].startswith("bytes:"):
        a, b = (int(x) for x in r["locator"][6:].split("-"))
        data = path.read_bytes()
        start = max(0, (a // 16 - 6) * 16)
        end = min(len(data), (b // 16 + 7) * 16)
        rows = []
        for off in range(start, end, 16):
            chunk = data[off:off + 16]
            rows.append({"n": off, "hex": chunk.hex(" "),
                         "ascii": "".join(chr(c) if 32 <= c < 127 else "." for c in chunk)})
        return {**base, "view": "hex", "highlight": [a, b], "total_bytes": len(data),
                "value": data[a:b + 1].decode("latin-1"), "rows": rows}
    if r["locator"].startswith("page:"):  # statement table row (Dhan-Jaal)
        from samay.dhanjaal.statement import locate
        try:
            lines, i = locate(path, r["locator"])
        except (LookupError, ValueError) as e:
            raise HTTPException(409, f"cannot show statement row: {e}")
        lo, hi = max(0, i - context), min(len(lines), i + context + 1)
        return {**base, "view": "text", "highlight": [i + 1, i + 1], "total_lines": len(lines),
                "unit": "page line", "lines": [{"n": n + 1, "text": lines[n]} for n in range(lo, hi)]}
    if r["locator"].startswith("ocr:"):  # scanned page, read by Tesseract
        from samay.seizure import ocr
        try:
            lines, i, ln = ocr.locate(path, r["locator"])
        except (LookupError, IndexError, ValueError) as e:
            raise HTTPException(409, f"cannot show OCR line: {e}")
        lo, hi = max(0, i - context), min(len(lines), i + context + 1)
        return {**base, "view": "text", "highlight": [i + 1, i + 1], "total_lines": len(lines),
                "unit": "OCR line", "ocr": {"conf": ln.conf, "bbox": list(ln.bbox),
                                            "image": f"/api/source-refs/{ref_id}/scan"},
                "lines": [{"n": n + 1, "text": lines[n]} for n in range(lo, hi)]}
    raise HTTPException(501, f"viewer for locator {r['locator']!r} not built yet")


@app.get("/api/source-refs/{ref_id}/scan")
def source_ref_scan(ref_id: int):
    """The scanned line itself, cut from the page image, so OCR text can be checked by eye."""
    import io

    from PIL import Image

    from samay.seizure import ocr
    r = _source_row(ref_id)
    if not r["locator"].startswith("ocr:"):
        raise HTTPException(404, "not an OCR locator")
    path = Path(json.loads(r["tech_profile_json"])["path"])
    try:
        _lines, _i, ln = ocr.locate(path, r["locator"])
    except (LookupError, IndexError, ValueError) as e:
        raise HTTPException(409, str(e))
    img = Image.open(io.BytesIO(ocr.page_images(path)[ln.page - 1]))
    l_, t_, r_, b_ = ln.bbox
    pad = 18
    crop = img.crop((max(0, l_ - pad), max(0, t_ - pad), min(img.width, r_ + pad), min(img.height, b_ + pad)))
    buf = io.BytesIO()
    crop.save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png")


@app.get("/api/seizure-memo")
def seizure_memo(case_id: str = Depends(case_param)):
    from samay.seizure import llm, memo
    return {"memos": memo.summary(conn(), case_id), "llm": {"enabled": llm.enabled(), "model": llm.model()}}


# ------------------------------------------------------------------ custody ledger
@app.get("/api/ledger")
def ledger():
    return {"entries": [dict(r) for r in conn().execute("SELECT * FROM reviews ORDER BY id")]}


class VerifyRequest(BaseModel):
    checkpoint: str | None = None  # "N:HASH" written down earlier


@app.post("/api/ledger/verify")
def ledger_verify(req: VerifyRequest | None = None):
    try:
        return custody.verify(conn(), checkpoint=(req.checkpoint or None) if req else None).as_dict()
    except ValueError as e:
        raise HTTPException(422, str(e))


class SealRequest(BaseModel):
    signer: str
    case_id: str | None = None


@app.post("/api/ledger/seal")
def ledger_seal(req: SealRequest):
    """Sign a checkpoint of the ledger as it stands, with the signer's own offline Ed25519 key."""
    from samay.sakshya import seal
    try:
        cid = current_case()
        keys = None if cid == DEMO_CASE else _upload_dir(cid) / "keys"  # an upload's keys stay with it
        return seal.sign_checkpoint(conn(), req.signer, req.case_id or cid, key_dir=keys)
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.get("/api/ledger/seals")
def ledger_seals():
    from samay.sakshya import seal
    return {"checkpoints": seal.checkpoints(conn())}


@app.post("/api/ledger/demo-tamper")
def ledger_tamper():
    """Demo only: silently edit one ledger row in the database to show verification failing."""
    if not DEMO_TAMPER:
        raise HTTPException(403, "demo tamper disabled")
    row = conn().execute("SELECT id, reason FROM reviews WHERE action='INTAKE_REGISTERED'"
                         " ORDER BY id LIMIT 1 OFFSET 2").fetchone()
    if row is None:
        raise HTTPException(409, "ingest first")
    _tampered.setdefault(current_case(), {}).setdefault(row["id"], row["reason"])
    forged = (row["reason"] or "").replace('"size_bytes": ', '"size_bytes": 1')
    with conn():
        conn().execute("UPDATE reviews SET reason=? WHERE id=?", (forged, row["id"]))
    return {"tampered_entry": row["id"], "note": "edited directly in SQLite, bypassing the app"}


@app.post("/api/ledger/demo-restore")
def ledger_restore():
    with conn():
        mine = _tampered.pop(current_case(), {})
        for rid, reason in mine.items():
            conn().execute("UPDATE reviews SET reason=? WHERE id=?", (reason, rid))
    restored = list(mine)
    return {"restored": restored}


@app.post("/api/custody/seizure")
def record_seizure(req: SeizureRequest):
    from samay.rules import engine as rule_bank
    try:
        entry = custody.record_seizure(conn(), case_id=req.case_id or current_case(), device=req.device, seized_at=req.seized_at,
                                       reviewer=req.reviewer, basis=req.basis)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"ledger_entry": entry["id"], "rules": rule_bank.run(conn(), req.case_id or current_case())}


@app.get("/api/money")
def money(case_id: str = Depends(case_param)):
    """Money trail: accounts, transfers (each with every statement row that shows it), statements."""
    try:
        from samay.dhanjaal import run as dj
    except ImportError:
        raise HTTPException(404, "Dhan-Jaal module not installed")
    c = conn()
    txns, entities, (res,) = dj.load(c, case_id)
    trs = dj.transfers(txns)
    ev = {r["id"]: dict(r) for r in c.execute(
        "SELECT id, raw_timestamp, utc_lower, utc_upper, tz_declaration, provenance_class, payload_json"
        " FROM events WHERE case_id=? AND kind='TXN'", (case_id,))}
    edge_ids = {r["event_id"]: r["id"] for r in c.execute("SELECT id, event_id FROM edges")}
    # The hash of the file each row was read from. By file name it could be another case's file of the
    # same name, or an earlier version of this one.
    sha = {r["id"]: r["sha256"] for r in c.execute(
        """SELECT r.id, s.sha256 FROM events e JOIN source_refs r ON r.id = e.source_ref_id
           JOIN sources s ON s.id = r.source_id WHERE e.case_id=? AND e.kind='TXN'""", (case_id,))}
    statements = {}
    for t in txns:
        p = json.loads(ev[t.event_id]["payload_json"])
        statements.setdefault(t.file, {"file": t.file, "sha256": sha.get(t.ref_id), "owner": t.owner,
                                       "owner_name": t.owner_name, "reliable": t.reliable,
                                       "reconcile_break": p.get("reconcile_break"), "rows": 0})
        statements[t.file]["rows"] += 1
    return {
        "entities": list(entities.values()),
        "statements": list(statements.values()),
        "resolutions": res["resolutions"],
        "transfers": [{
            "src": tr.src, "dst": tr.dst, "amount_paise": tr.amount, "ref": tr.ref,
            "utc_lower": tr.lower, "utc_upper": tr.upper, "reliable": tr.reliable,
            "sightings": [{"edge_id": edge_ids.get(x.event_id), "event_id": x.event_id,
                           "source_ref_id": x.ref_id, "file": x.file, "sha256": sha.get(x.ref_id),
                           "locator": x.locator, "reliable": x.reliable, "dir": x.dir,
                           "raw_timestamp": ev[x.event_id]["raw_timestamp"],
                           "tz_declaration": ev[x.event_id]["tz_declaration"]} for x in tr.sightings],
        } for tr in trs],
    }


@app.get("/api/money/trace")
def money_trace(source: str, dst: str | None = None, since: int | None = None, case_id: str = Depends(case_param)):
    """Layered, time-ordered trace of money leaving `source` (optionally only what it paid `dst`)."""
    try:
        from samay.dhanjaal import run as dj
        from samay.dhanjaal.trace import trace
    except ImportError:
        raise HTTPException(404, "Dhan-Jaal module not installed")
    txns, entities, _ = dj.load(conn(), case_id)
    for k in (source, dst):
        if k is not None and k not in entities:
            raise HTTPException(404, f"no account {k} in this case")
    return trace(dj.transfers(txns), entities, source, dst, since)


@app.get("/api/rules")
def rules_list():
    from samay.rules.engine import load_rules
    return {"rules": load_rules()}


# ------------------------------------------------------------------ Section 63 + export
class ExportRequest(BaseModel):
    reviewer: str


@app.get("/api/section63")
def section63(case_id: str = Depends(case_param)):
    from samay.sakshya import checklist
    return checklist.evaluate(conn(), case_id)


@app.post("/api/export")
def export_bundle(req: ExportRequest, case_id: str = Depends(case_param)):
    from samay.sakshya import export
    try:
        return export.build(conn(), case_id, export_dir(), req.reviewer)
    except export.ExportRefused as e:
        raise HTTPException(409, str(e))


EXPORT_NAME = re.compile(r"^[A-Za-z0-9_.-]+_export_\d{8}T\d{6}Z\.zip$")


@app.get("/api/export/{name}")
def export_download(name: str):
    path = export_dir() / name
    if not EXPORT_NAME.match(name) or not path.is_file():
        raise HTTPException(404, "no such export")
    return FileResponse(path, media_type="application/zip", filename=name)


# ------------------------------------------------------------------ uploaded evidence folders
def _sweep_expired() -> None:
    """Delete uploads older than SR_UPLOAD_TTL_H (hosted deployments keep them for a day or so)."""
    if UPLOAD_TTL_H <= 0 or not UPLOAD_ROOT.is_dir():
        return
    cutoff = time.time() - UPLOAD_TTL_H * 3600
    for d in UPLOAD_ROOT.iterdir():
        if UPLOAD_ID.match(d.name) and d.stat().st_mtime < cutoff:
            _drop(d.name)


def _drop(cid: str) -> None:
    c = _conns.pop(cid, None)
    if c is not None:
        c.close()
    shutil.rmtree(UPLOAD_ROOT / cid, ignore_errors=True)


def _safe_rel(raw: str) -> Path:
    """A relative path inside the upload. Anything that could climb out (.., absolute paths,
    drive letters, empty parts) is refused rather than cleaned up."""
    parts = [x for x in re.split(r"[\\/]+", raw or "")]
    if not raw or raw.startswith(("/", "\\")) or any(x in ("", ".", "..") or ":" in x for x in parts):
        raise HTTPException(422, f"not an acceptable relative path: {raw!r}")
    return Path(*parts)


def _usage(root: Path) -> tuple[int, int]:
    files = [p for p in root.rglob("*") if p.is_file()]
    return len(files), sum(p.stat().st_size for p in files)


@app.post("/api/uploads")
def upload_create():
    """Start a new case for an uploaded folder. The returned id is the key to it."""
    _sweep_expired()
    cid = "UP-" + secrets.token_hex(10)
    (UPLOAD_ROOT / cid / "exhibits").mkdir(parents=True)
    return {"case_id": cid, "max_mb": UPLOAD_MAX_MB, "max_files": UPLOAD_MAX_FILES,
            "ttl_hours": UPLOAD_TTL_H or None}


@app.put("/api/uploads/{cid}/files")
async def upload_file(cid: str, request: Request, path: str = Query(...)):
    """One file per request, the body is its raw bytes. Stored exactly as received: the hash taken
    at ingest is of these bytes."""
    root = _upload_dir(cid) / "exhibits"
    rel = _safe_rel(path)
    body = await request.body()
    n, size = _usage(root)
    target = root / rel
    replacing = target.stat().st_size if target.is_file() else 0
    if not target.is_file() and n + 1 > UPLOAD_MAX_FILES:
        raise HTTPException(413, f"too many files: the limit is {UPLOAD_MAX_FILES}")
    if size - replacing + len(body) > UPLOAD_MAX_MB * 1024 * 1024:
        raise HTTPException(413, f"the folder is larger than the {UPLOAD_MAX_MB:g} MB limit")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(body)
    return {"path": rel.as_posix(), "bytes": len(body)}


@app.post("/api/uploads/{cid}/ingest")
def upload_ingest(cid: str):
    folder = _upload_dir(cid) / "exhibits"
    n, size = _usage(folder)
    if n == 0:
        raise HTTPException(422, "no files were uploaded")
    token = _case.set(cid)
    try:
        rep = ingest_folder(conn(), folder, case_id=cid)
    finally:
        _case.reset(token)
    return {"case_id": rep.case_id, "events": rep.events, "files": rep.files, "steps": rep.steps,
            "integrity": rep.integrity, "bytes": size}


@app.delete("/api/uploads/{cid}")
def upload_delete(cid: str):
    _upload_dir(cid)
    _drop(cid)
    return {"deleted": cid}


@app.on_event("startup")
def _seed_demo() -> None:
    """Hosted deployments start with an empty disk: read the demo folder once so the site opens on it."""
    if not SEED_DEMO:
        return
    with _db_lock:
        c = conn()
        if c.execute("SELECT COUNT(*) FROM events WHERE case_id=?", (DEMO_CASE,)).fetchone()[0] == 0:
            ingest_folder(c, DEMO_FOLDER, case_id=DEMO_CASE)
