"""Human review: every decision lands in the ledger, survives re-ingest, and re-propagates."""
import json
from pathlib import Path

import pytest

from samay import custody, review
from samay.db import store
from samay.ingest import ingest_folder

ROOT = Path(__file__).resolve().parents[2]
EXHIBITS = ROOT / "data" / "case_DEMO-01" / "exhibits"
TRUTH = json.loads((ROOT / "data" / "case_DEMO-01" / "ground_truth.json").read_text(encoding="utf-8"))
C = "T"
WHY = "phone settings screenshot shows another zone"


@pytest.fixture
def conn():
    c = store.connect(":memory:")
    ingest_folder(c, EXHIBITS, case_id=C)
    return c


def src(c, name):
    return c.execute("SELECT id FROM sources WHERE file_name=?", (name,)).fetchone()[0]


def ev_at(c, name, locator):
    return c.execute("""SELECT e.id FROM events e JOIN source_refs r ON r.id=e.source_ref_id
                        JOIN sources s ON s.id=r.source_id WHERE s.file_name=? AND r.locator=?""",
                     (name, locator)).fetchone()[0]


def rule_ids(c, module=None):
    q = "SELECT rule_id FROM findings WHERE case_id=?" + (" AND module=?" if module else "")
    return sorted(r[0] for r in c.execute(q, (C, module) if module else (C,)))


# ------------------------------------------------------------------ re-propagation
def test_repropagate_without_decisions_changes_nothing(conn):
    before = rule_ids(conn)
    d = review.repropagate(conn, C)
    assert d["moved"] == [] and d["devices"] == [] and d["reclassified"] == 0
    assert d["findings_added"] == [] and d["findings_removed"] == []
    assert rule_ids(conn) == before


def test_tz_correction_moves_that_file_and_shows_consequences(conn):
    sid = src(conn, "WA_chat_export.txt")
    review.record_tz(conn, sid, "+07:00", "IO-demo", WHY)
    d = review.repropagate(conn, C)
    (g,) = d["moved_groups"]
    assert g["file"] == "WA_chat_export.txt" and g["count"] == 40 and g["delta_ms"] == -90 * 60_000
    assert d["reclassified"] == 40
    # still amber: a reviewer's zone is TZ_INFERRED, never an explicit offset
    classes = {r[0] for r in conn.execute(
        "SELECT e.provenance_class FROM events e JOIN source_refs r ON r.id=e.source_ref_id WHERE r.source_id=?",
        (sid,))}
    assert classes == {"TZ_INFERRED"}
    # the wrong zone makes photos 'sent before taken': the diff surfaces that as new conflicts
    # pattern leads that depend on the chat's times may change too; the conflict added is ORD-003
    assert {f["rule_id"] for f in d["findings_added"] if not f["rule_id"].startswith("PAT-")} == {"ORD-003"}
    # handset clock is held by call + SMS anchors; WA<->camera anchors drop out as outliers
    hs = next(x for x in d["devices"] if x["label"] == "handset")
    assert hs["after"]["offset_ms"] == hs["before"]["offset_ms"] and hs["after"]["anchors"] < hs["before"]["anchors"]
    tr = conn.execute("SELECT actor FROM transforms WHERE op='TZ_CORRECT' LIMIT 1").fetchone()
    assert tr["actor"] == "reviewer:IO-demo"


def test_tz_revert_restores_exactly(conn):
    sid = src(conn, "WA_chat_export.txt")
    start = review.snapshot(conn, C)
    review.record_tz(conn, sid, "+07:00", "IO-demo", WHY)
    review.repropagate(conn, C)
    review.record_tz(conn, sid, None, "IO-demo")
    review.repropagate(conn, C)
    d = review.diff(start, review.snapshot(conn, C))
    assert d["moved"] == [] and d["findings_added"] == [] and d["findings_removed"] == []


def test_stated_offset_cannot_be_overridden(conn):
    for name in ("cdr_operator_A.csv", "statement_mule1.pdf"):
        with pytest.raises(review.ReviewError, match="states its own offset"):
            review.record_tz(conn, src(conn, name), "+04:00", "IO-demo", WHY)


@pytest.mark.parametrize("offset", ["Mars/Base", "+15:00", "abc"])
def test_bad_offsets_refused(conn, offset):
    with pytest.raises(review.ReviewError):
        review.record_tz(conn, src(conn, "WA_chat_export.txt"), offset, "IO-demo", WHY)


# ------------------------------------------------------------------ reasons and reviewers
def test_reject_dismiss_and_correct_need_a_typed_reason(conn):
    e = ev_at(conn, "call_log.csv", "row:2")
    f = conn.execute("SELECT id FROM findings LIMIT 1").fetchone()[0]
    with pytest.raises(review.ReviewError, match="typed reason"):
        review.record_event(conn, e, "REJECT", "IO-demo", "short")
    with pytest.raises(review.ReviewError, match="typed reason"):
        review.record_finding(conn, f, "DISMISS", "IO-demo", "")
    with pytest.raises(review.ReviewError, match="typed reason"):
        review.record_tz(conn, src(conn, "WA_chat_export.txt"), "+04:00", "IO-demo", None)
    with pytest.raises(review.ReviewError, match="reviewer"):
        review.record_event(conn, e, "ACCEPT", "  ")
    with pytest.raises(review.ReviewError, match="unknown"):
        review.record_event(conn, e, "DELETE", "IO-demo", WHY)
    # accept needs no reason
    review.record_event(conn, e, "ACCEPT", "IO-demo")


# ------------------------------------------------------------------ rejection
def test_rejecting_a_row_removes_it_from_rules_and_reopen_brings_it_back(conn):
    caus = next(p for p in TRUTH["planted_conflicts"] if p["rule_id"] == "CAUS-001")
    e = ev_at(conn, "WA_chat_export.txt", f"row:{caus['reply_row']}")
    review.record_event(conn, e, "REJECT", "IO-demo", "export line known to be reordered by the tool")
    d = review.repropagate(conn, C)
    assert "CAUS-001" in {f["rule_id"] for f in d["findings_removed"]}
    assert "CAUS-001" not in rule_ids(conn)
    p = json.loads(conn.execute("SELECT payload_json FROM events WHERE id=?", (e,)).fetchone()[0])
    assert p["review"]["state"] == "REJECTED" and p["review"]["reviewer"] == "IO-demo"
    review.record_event(conn, e, "REOPEN", "IO-demo")
    d = review.repropagate(conn, C)
    assert "CAUS-001" in {f["rule_id"] for f in d["findings_added"]}


def test_rejected_anchor_row_leaves_the_clock_solve(conn):
    before = conn.execute("SELECT anchor_count FROM devices WHERE label='handset'").fetchone()[0]
    pair = next(p for p in TRUTH["anchors"]["calllog_cdr"] if not p["ambiguous"])
    e = ev_at(conn, "call_log.csv", f"row:{pair['call_log_row']}")
    review.record_event(conn, e, "REJECT", "IO-demo", "row edited by the extraction tool")
    review.repropagate(conn, C)
    after = conn.execute("SELECT anchor_count FROM devices WHERE label='handset'").fetchone()[0]
    assert after == before - 1
    assert not conn.execute("SELECT 1 FROM anchors WHERE event_a=? OR event_b=?", (e, e)).fetchone()


def test_accept_changes_no_analysis(conn):
    e = ev_at(conn, "call_log.csv", "row:2")
    snap = review.snapshot(conn, C)
    review.record_event(conn, e, "ACCEPT", "IO-demo", "matches the operator CDR")
    review.repropagate(conn, C)
    d = review.diff(snap, review.snapshot(conn, C))
    assert d["moved"] == [] and d["findings_added"] == [] and d["findings_removed"] == []
    p = json.loads(conn.execute("SELECT payload_json FROM events WHERE id=?", (e,)).fetchone()[0])
    assert p["review"]["state"] == "ACCEPTED"


# ------------------------------------------------------------------ false alarm + persistence
def _false_alarm(c):
    return c.execute("SELECT id FROM findings WHERE rule_id='PRM-IMG-004'").fetchone()[0]


def test_false_alarm_dismissal_lands_in_ledger_and_survives_reingest(conn):
    fid = _false_alarm(conn)
    entry = review.record_finding(conn, fid, "DISMISS", "IO-demo",
                                  "Received from the advisor over WhatsApp; re-encode explains it")
    row = conn.execute("SELECT * FROM reviews WHERE id=?", (entry["id"],)).fetchone()
    body = json.loads(row["reason"])
    assert row["action"] == "FINDING_DISMISS" and "re-encode explains it" in body["text"]
    assert custody.verify(conn, rehash_files=False).ok
    ingest_folder(conn, EXHIBITS, case_id=C)  # finding ids change; the fingerprint does not
    fid2 = _false_alarm(conn)
    fp = review.finding_fingerprint(conn, fid2)["fingerprint"]
    assert review.states(conn)["findings"][fp]["action"] == "FINDING_DISMISS"


def test_decisions_survive_reingest(conn):
    sid = src(conn, "WA_chat_export.txt")
    review.record_tz(conn, sid, "+07:00", "IO-demo", WHY)
    e = ev_at(conn, "call_log.csv", "row:3")
    review.record_event(conn, e, "REJECT", "IO-demo", "row edited by the extraction tool")
    ingest_folder(conn, EXHIBITS, case_id=C)
    e2 = ev_at(conn, "call_log.csv", "row:3")
    p = json.loads(conn.execute("SELECT payload_json FROM events WHERE id=?", (e2,)).fetchone()[0])
    assert p["review"]["state"] == "REJECTED"
    assert conn.execute("SELECT count(*) FROM events e JOIN source_refs r ON r.id=e.source_ref_id"
                        " WHERE r.source_id=? AND e.provenance_class='TZ_INFERRED'", (sid,)).fetchone()[0] == 40


def test_tampering_with_a_decision_breaks_the_ledger(conn):
    entry = review.record_finding(conn, _false_alarm(conn), "DISMISS", "IO-demo", "explained by the re-encode")
    conn.execute("UPDATE reviews SET reason=replace(reason, 're-encode', 'xx') WHERE id=?", (entry["id"],))
    v = custody.verify(conn, rehash_files=False)
    assert not v.ok and v.first_bad_id == entry["id"]


# ------------------------------------------------------------------ API
def test_review_api(conn):
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from samay.api import main

    main.set_connection(conn)
    try:
        cl = TestClient(main.app)
        bad = cl.post("/api/review/event", json={"event_id": ev_at(conn, "call_log.csv", "row:2"),
                                                 "action": "REJECT", "reviewer": "IO", "reason": ""})
        assert bad.status_code == 422 and "typed reason" in bad.json()["detail"]
        r = cl.post("/api/review/source-tz", params={"case_id": C},
                    json={"source_id": src(conn, "WA_chat_export.txt"), "offset": "+07:00",
                          "reviewer": "IO", "reason": WHY}).json()
        assert r["ledger_entry"]["action"] == "SOURCE_TZ_CORRECT" and len(r["diff"]["moved"]) == 40
        fid = _false_alarm(conn)
        cl.post("/api/review/finding", json={"finding_id": fid, "action": "DISMISS", "reviewer": "IO",
                                             "reason": "messaging-app re-encode, sender known"})
        f = next(x for x in cl.get("/api/findings", params={"case_id": C}).json()["findings"] if x["id"] == fid)
        assert f["review"]["state"] == "DISMISSED"
    finally:
        main.set_connection(None)


def test_clock_diff_ignores_float_noise():
    same = {"offset_ms": -862100.0, "sigma_ms": 1400.0, "anchors": 4}
    noisy = {"offset_ms": -862100.0000001, "sigma_ms": 1400.00002, "anchors": 4}
    assert not review._clock_changed(same, noisy)
    assert review._clock_changed(same, {**same, "anchors": 3})
    assert review._clock_changed(None, same)


def test_reopen_or_revert_with_nothing_to_undo_is_refused(conn):
    rows = conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
    e = ev_at(conn, "call_log.csv", "row:2")
    fid = conn.execute("SELECT id FROM findings WHERE case_id=? LIMIT 1", (C,)).fetchone()[0]
    with pytest.raises(review.ReviewError, match="no review decision to reopen"):
        review.record_event(conn, e, "REOPEN", "IO-demo")
    with pytest.raises(review.ReviewError, match="no review decision to reopen"):
        review.record_finding(conn, fid, "REOPEN", "IO-demo")
    with pytest.raises(review.ReviewError, match="no time-zone correction to revert"):
        review.record_tz(conn, src(conn, "call_log.csv"), None, "IO-demo")
    assert conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == rows  # nothing written
    review.record_finding(conn, fid, "ACCEPT", "IO-demo")
    review.record_finding(conn, fid, "REOPEN", "IO-demo")  # with a decision behind it, allowed
    with pytest.raises(review.ReviewError):
        review.record_finding(conn, fid, "REOPEN", "IO-demo")  # and only once
