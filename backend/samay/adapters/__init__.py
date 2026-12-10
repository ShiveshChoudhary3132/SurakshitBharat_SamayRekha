"""Adapter registry. One line per adapter; remove a line to remove that module from the run."""
from samay.adapters.calllog import CallLogAdapter
from samay.adapters.cdr import CdrAdapter
from samay.adapters.dvr import DvrAdapter
from samay.adapters.fsmeta import FsMetaAdapter
from samay.adapters.photo_exif import PhotoExifAdapter
from samay.adapters.sms import SmsInboxAdapter
from samay.adapters.whatsapp import WhatsAppAdapter
from samay.dhanjaal.statement import StatementAdapter  # Dhan-Jaal
from samay.seizure.memo import SeizureMemoAdapter  # seizure memo OCR

REGISTRY = [
    WhatsAppAdapter(),
    DvrAdapter(),
    CallLogAdapter(),
    CdrAdapter(),
    FsMetaAdapter(),
    PhotoExifAdapter(),
    SmsInboxAdapter(),
    StatementAdapter(),  # Dhan-Jaal
    SeizureMemoAdapter(),  # seizure memo OCR
]


def trusted_device_labels(conn, case_id: str) -> set[str]:
    """Devices of this case whose clocks are authoritative (server-side): fixed at offset 0."""
    trusted_extractors = {a.name for a in REGISTRY if getattr(a, "trusted_clock", False)}
    rows = conn.execute(
        "SELECT DISTINCT d.label, r.extractor FROM events e JOIN devices d ON d.id = e.device_id"
        " JOIN source_refs r ON r.id = e.source_ref_id WHERE e.case_id = ?", (case_id,)).fetchall()
    return {r["label"] for r in rows if r["extractor"] in trusted_extractors}
