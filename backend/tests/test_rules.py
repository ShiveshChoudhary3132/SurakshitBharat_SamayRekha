"""One test (positive + negative) per rule check, on tiny hand-built fixtures, plus the
YAML loader and an integration run against the demo case's ground truth."""
import json
from pathlib import Path

import pytest

from samay import custody
from samay.db import store
from samay.ingest import ingest_folder
from samay.model import Event, SourceRef
from samay.rules import checks, engine

ROOT = Path(__file__).resolve().parents[2]
EXHIBITS = ROOT / "data" / "case_DEMO-01" / "exhibits"
TRUTH = json.loads((ROOT / "data" / "case_DEMO-01" / "ground_truth.json").read_text(encoding="utf-8"))
C = "T"
MIN = 60_000


class Fx:
    """Tiny fixture builder: sources + events with explicit intervals."""

    def __init__(self):
        self.conn = store.connect(":memory:")
        self.n = 0

    def source(self, name, sha=None, aliases=()):
        self.n += 1
        return store.insert_source(self.conn, sha256=(sha or f"{self.n:064x}"), file_name=name,
                                   mime=None, size_bytes=10, registered_by="t",
                                   tech_profile={"path": name, "relative_path": name, "case_id": C,
                                                 "aliases": list(aliases)})

    def ev(self, sid, extractor, kind, lo, hi=None, *, line=1, device="handset", actor=None,
           counterparty=None, **payload):
        hi = lo if hi is None else hi
        e = Event(case_id=C, raw_timestamp=f"t{lo}", tz_declaration=None,
                  provenance_class="NAIVE_ASSUMED_IST", utc_lower=lo, utc_upper=hi, kind=kind,
                  device_label=device, actor=actor, counterparty=counterparty,
                  payload={"reading_ms": (lo + hi) // 2, **payload},
                  source_ref=SourceRef(sid, f"row:{line}", extractor, "1"))
        with self.conn:
            return store.insert_event(self.conn, e)


# ------------------------------------------------------------------ CAUS-001
def test_reply_before_message_fires_only_when_strictly_before():
    f = Fx()
    s = f.source("chat.txt")
    f.ev(s, "whatsapp_txt", "MESSAGE", 100 * MIN, 101 * MIN, line=1, actor="A")
    f.ev(s, "whatsapp_txt", "MESSAGE", 90 * MIN, 91 * MIN, line=2, actor="B")   # reply 9 min early
    f.ev(s, "whatsapp_txt", "MESSAGE", 110 * MIN, 111 * MIN, line=3, actor="A")
    f.ev(s, "whatsapp_txt", "MESSAGE", 110 * MIN + 30_000, 112 * MIN, line=4, actor="B")  # overlaps
    hits = checks.reply_before_message(f.conn, C, {"extractors": ["whatsapp_txt"]})
    assert len(hits) == 1 and hits[0].basis["min_gap_s"] == 540.0


def test_reply_rule_ignores_same_sender_and_touching_intervals():
    f = Fx()
    s = f.source("chat.txt")
    f.ev(s, "whatsapp_txt", "MESSAGE", 100 * MIN, line=1, actor="A")
    f.ev(s, "whatsapp_txt", "MESSAGE", 90 * MIN, line=2, actor="A")              # same sender
    f.ev(s, "whatsapp_txt", "MESSAGE", 90 * MIN, 95 * MIN, line=3, actor="B")
    f.ev(s, "whatsapp_txt", "MESSAGE", 95 * MIN, line=4, actor="A")              # touching
    assert checks.reply_before_message(f.conn, C, {"extractors": ["whatsapp_txt"]}) == []


# ------------------------------------------------------------------ ORD-001
def test_append_only_order():
    f = Fx()
    s = f.source("dvr.log")
    f.ev(s, "dvr_log", "DVR_MOTION", 100 * MIN, line=1, device="dvr")
    f.ev(s, "dvr_log", "DVR_MOTION", 120 * MIN, line=2, device="dvr")
    f.ev(s, "dvr_log", "DVR_MOTION", 110 * MIN, line=3, device="dvr")  # goes backwards
    hits = checks.append_only_order(f.conn, C, {"extractors": ["dvr_log"]})
    assert len(hits) == 1 and hits[0].basis["min_gap_s"] == 600.0


# ------------------------------------------------------------------ ORD-002 / ORD-003
def test_mtime_before_capture():
    f = Fx()
    photo = f.source("IMG_1.jpg", sha="a" * 64)
    listing = f.source("listing.csv")
    f.ev(photo, "photo_exif", "PHOTO", 100 * MIN, 100 * MIN + 5000, device="camera", file="IMG_1.jpg")
    f.ev(listing, "fs_listing_csv", "FILE_MTIME", 90 * MIN, line=2, sha256="a" * 64, file="IMG_1.jpg")
    f.ev(listing, "fs_listing_csv", "FILE_MTIME", 100 * MIN + 1000, line=3, sha256="a" * 64)  # fine
    hits = checks.copy_before_capture(f.conn, C, {"via": "mtime"})
    assert len(hits) == 1 and hits[0].basis["photo"] == "IMG_1.jpg"


def test_attachment_before_capture_and_skip_without_photos():
    f = Fx()
    assert isinstance(checks.copy_before_capture(f.conn, C, {"via": "attachment"}), str)
    photo = f.source("IMG_2.jpg", sha="b" * 64, aliases=["WA_media/IMG_2.jpg"])
    chat = f.source("chat.txt")
    f.ev(photo, "photo_exif", "PHOTO", 100 * MIN, device="camera", file="IMG_2.jpg")
    f.ev(chat, "whatsapp_txt", "MESSAGE", 80 * MIN, 81 * MIN, actor="A", attachment="IMG_2.jpg")
    hits = checks.copy_before_capture(f.conn, C, {"via": "attachment"})
    assert len(hits) == 1


# ------------------------------------------------------------------ CUST-001
def test_after_seizure_skips_without_seizure_then_fires():
    f = Fx()
    s = f.source("chat.txt")
    f.ev(s, "whatsapp_txt", "MESSAGE", 100 * MIN, line=1, actor="A")
    f.ev(s, "whatsapp_txt", "MESSAGE", 200 * MIN, 201 * MIN, line=2, actor="A")
    f.ev(s, "whatsapp_txt", "MESSAGE", 149 * MIN, 151 * MIN, line=3, actor="A")  # straddles: no
    assert isinstance(checks.after_seizure(f.conn, C, {}), str)
    custody.record_seizure(f.conn, case_id=C, device="handset", reviewer="t", basis="test",
                           seized_at="1970-01-01T08:00:00+05:30")  # = 150 min after epoch
    hits = checks.after_seizure(f.conn, C, {})
    assert len(hits) == 1 and hits[0].basis["count"] == 1


def test_seizure_time_must_carry_offset():
    f = Fx()
    with pytest.raises(ValueError):
        custody.record_seizure(f.conn, case_id=C, device="handset", seized_at="2026-11-08T11:30:00",
                               reviewer="t", basis="t")


@pytest.mark.parametrize("device, reviewer, why", [
    ("handsett", "t", "no device 'handsett'"),   # misspelt: would match no events, silently
    ("handset", "   ", "reviewer name is required"),
    ("telco_A", "t", "server clock"),               # the operator's records: nothing was seized
])
def test_seizure_needs_a_known_device_and_a_reviewer(device, reviewer, why):
    f = Fx()
    f.ev(f.source("chat.txt"), "whatsapp_txt", "MESSAGE", 100 * MIN, line=1, actor="A")
    f.ev(f.source("cdr.csv"), "telco_cdr_csv", "CALL", 100 * MIN, line=2, device="telco_A")
    before = f.conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
    with pytest.raises(ValueError, match=why):
        custody.record_seizure(f.conn, case_id=C, device=device, seized_at="2026-11-08T11:30:00+05:30",
                               reviewer=reviewer, basis="t")
    assert f.conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == before


# ------------------------------------------------------------------ GAP-001
def test_counterpart_missing():
    f = Fx()
    cdr, log = f.source("cdr.csv"), f.source("log.csv")
    params = {"reference_extractor": "telco_cdr_csv", "local_extractor": "handset_calllog_csv",
              "anchor_rule": "calllog_cdr", "min_duration_s": 1}
    a = f.ev(cdr, "telco_cdr_csv", "CALL", 100 * MIN, line=2, device="telco_A", duration_s=60)
    f.ev(cdr, "telco_cdr_csv", "CALL", 200 * MIN, line=3, device="telco_A", duration_s=45)
    f.ev(cdr, "telco_cdr_csv", "CALL", 300 * MIN, line=4, device="telco_A", duration_s=0)  # unbilled
    assert isinstance(checks.counterpart_missing(f.conn, C, params), str)  # no handset log yet
    b = f.ev(log, "handset_calllog_csv", "CALL", 100 * MIN, line=2, duration_s=60)
    f.conn.execute("INSERT INTO anchors(event_a, event_b, match_rule, used_in_solve)"
                   " VALUES (?,?,'calllog_cdr',1)", (b, a))
    hits = checks.counterpart_missing(f.conn, C, params)
    assert len(hits) == 1 and hits[0].basis["duration_s"] == 45


# ------------------------------------------------------------------ GAP-002
def test_activity_gap():
    f = Fx()
    s = f.source("dvr.log")
    for i, t in enumerate([0, 60, 400, 420]):
        f.ev(s, "dvr_log", "DVR_MOTION", t * MIN, line=i + 1, device="dvr")
    hits = checks.activity_gap(f.conn, C, {"device": "dvr", "kinds": ["DVR_MOTION"],
                                           "max_gap_minutes": 180})
    assert len(hits) == 1 and hits[0].basis["min_gap_min"] == 340.0


# ------------------------------------------------------------------ META-001 / META-002
def test_listing_hash_mismatch_cites_both_files():
    f = Fx()
    f.source("IMG_3.jpg", sha="c" * 64)
    listing = f.source("listing.csv")
    f.ev(listing, "fs_listing_csv", "FILE_MTIME", MIN, line=2, sha256="d" * 64, file="IMG_3.jpg")
    hits = checks.listing_hash_mismatch(f.conn, C, {})
    assert len(hits) == 1 and len(hits[0].extra_ref_ids) == 1


def test_attachment_not_supplied():
    f = Fx()
    s = f.source("chat.txt")
    f.source("IMG_4.jpg", aliases=["WA_media/IMG_4.jpg"])
    f.ev(s, "whatsapp_txt", "MESSAGE", MIN, line=1, actor="A", attachment="IMG_4.jpg")
    f.ev(s, "whatsapp_txt", "MESSAGE", MIN, line=2, actor="A", attachment="missing.pdf")
    hits = checks.attachment_not_supplied(f.conn, C, {})
    assert [h.basis["attachment"] for h in hits] == ["missing.pdf"]


# ------------------------------------------------------------------ engine
def test_rule_bank_loads_and_every_check_is_covered():
    rules = engine.load_rules()
    assert {r["family"] for r in rules} == {"causality", "ordering", "custody", "gaps", "metadata", "timezone"}
    assert {r["check"] for r in rules} == set(checks.CHECKS)


def test_bad_rule_file_rejected(tmp_path):
    (tmp_path / "x.yaml").write_text("rules:\n  - {id: X, check: nope, status: HIGH, title: t}\n")
    with pytest.raises(ValueError, match="unknown check"):
        engine.load_rules(tmp_path)


def test_demo_findings_match_ground_truth():
    conn = store.connect(":memory:")
    ingest_folder(conn, EXHIBITS, case_id=C)
    got = {}
    for f in conn.execute("SELECT id, rule_id FROM findings WHERE module='rules'"):
        locs = [r[0] for r in conn.execute(
            "SELECT r.locator FROM finding_events fe JOIN events e ON e.id=fe.event_id"
            " JOIN source_refs r ON r.id=e.source_ref_id WHERE fe.finding_id=?", (f["id"],))]
        got.setdefault(f["rule_id"], []).append(sorted(locs))
    planted = {p["rule_id"]: p for p in TRUTH["planted_conflicts"]}
    caus = planted["CAUS-001"]
    assert got["CAUS-001"] == [sorted([f"row:{caus['message_row']}", f"row:{caus['reply_row']}"])]
    assert got["GAP-001"] == [[f"row:{planted['GAP-001']['cdr_row']}"]]
    # nothing else fires (agreement.pdf is supplied, so META-002 stays quiet)
    assert set(got) == {"CAUS-001", "GAP-001"}
    # every finding cites at least one source
    assert conn.execute("SELECT count(*) FROM findings f WHERE NOT EXISTS"
                        " (SELECT 1 FROM finding_refs r WHERE r.finding_id=f.id)").fetchone()[0] == 0
