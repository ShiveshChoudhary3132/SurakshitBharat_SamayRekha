"""Dhan-Jaal: statement parsing, reconciliation, SMS anchors, account resolution and each
detection (positive + negative), then the demo case against ground truth."""
import json
from itertools import count
from pathlib import Path

import pytest

from samay.adapters.sms import parse_bank_sms
from samay.db import store
from samay.dhanjaal import run as dj
from samay.dhanjaal.statement import Row, Statement, LAYOUTS, _reconcile, locate, money, parse_statement
from samay.ingest import ingest_folder

ROOT = Path(__file__).resolve().parents[2]
EXHIBITS = ROOT / "data" / "case_DEMO-01" / "exhibits"
TRUTH = json.loads((ROOT / "data" / "case_DEMO-01" / "ground_truth.json").read_text(encoding="utf-8"))
EXP = TRUTH["dhanjaal"]
S = 1000
MIN = 60 * S
_ids = count(1)


def tx(owner, d, cp, amount_inr, t_s, *, res_s=1, file="f.pdf", ref=None, reliable=True):
    n = next(_ids)
    t = dj.Txn(n, n, file, f"page:1/table:1/row:{n}", owner, owner, d, int(amount_inr * 100), ref,
               {"kind": "account", "name": cp}, cp, t_s * S, (t_s + res_s) * S, reliable)
    t.src, t.dst = (owner, cp) if d == "DR" else (cp, owner)
    return t


def ents(*keys):
    return {k: {"kind": "account", "name": k} for k in keys}


# ------------------------------------------------------------------ parsing
def test_money_parses_indian_grouping_and_ocr_confusions():
    assert money("2,50,000.00") == (25_000_000, [])
    assert money("47,000.00") == (4_700_000, [])
    assert money("-") == (0, [])
    assert money("2,5O,OOO.0O") == (25_000_000, ["O->0"])
    assert money("l,5OO.0O")[0] == 150_000
    with pytest.raises(ValueError):
        money("12,ab.00")


@pytest.mark.parametrize("name,key,rows", [("statement_victim.pdf", "CUBK:4821", 7),
                                           ("statement_mule1.pdf", "NGCB:7310", 7),
                                           ("statement_mule2.pdf", "DPBK:0963", 6)])
def test_three_layouts_parse(name, key, rows):
    st = parse_statement(EXHIBITS / name)
    assert st.owner_key == key and len(st.rows) == rows and st.tz is not None
    truth = TRUTH["statements"][name]["rows"]
    for r, t in zip(st.rows, truth):
        assert (r.page, r.row) == (t["page"], t["row"])
        assert (r.dr or r.cr) == t["amount_paise"] and ("DR" if r.dr else "CR") == t["dir"]


def test_reconciliation_flags_victim_statement_only():
    victim = parse_statement(EXHIBITS / "statement_victim.pdf")
    assert victim.reliable is False
    assert victim.reconcile_break["locator"] == EXP["reconcile_break"]["at"]
    for f in ("statement_mule1.pdf", "statement_mule2.pdf"):
        assert parse_statement(EXHIBITS / f).reliable is True


def test_reconciliation_rebases_after_one_misread():
    st = Statement(LAYOUTS[0], "X", "0000", "CUBK", None, None, 1000, [])
    for i, (dr, cr, bal) in enumerate([(100, 0, 900), (0, 50, 955), (5, 0, 950)], start=1):
        st.rows.append(Row(1, 1, i, "", {}, dr=dr, cr=cr, balance=bal))
    _reconcile(st)
    assert not st.reliable and st.reconcile_break["locator"] == "page:1/table:1/row:2"


def test_locator_dereferences_to_the_printed_row():
    lines, i = locate(EXHIBITS / "statement_mule1.pdf", "page:1/table:1/row:5")
    assert lines[i].startswith("2026-11-07 12:57:40") and "2,50,000.00" in lines[i]


# ------------------------------------------------------------------ SMS
def test_bank_sms_fields():
    b = parse_bank_sms("Rs.2,50,000.00 debited from A/c XX4821 on 07-11-26. UPI Ref 631112907764. Not you?")
    assert b == {"amount_paise": 25_000_000, "dir": "DR", "last4": "4821", "ref": "631112907764"}
    assert parse_bank_sms("Your parcel is out for delivery") is None


@pytest.fixture(scope="module")
def demo():
    conn = store.connect(":memory:")
    ingest_folder(conn, EXHIBITS, case_id="T")
    return conn


def test_forwarded_sms_in_chat_is_an_sms_event_but_never_an_anchor(demo):
    fwd = demo.execute("SELECT id, payload_json FROM events WHERE kind='SMS' AND payload_json LIKE"
                       " '%\"forwarded\": true%'").fetchall()
    assert len(fwd) == 2
    for r in fwd:
        rules = [a[0] for a in demo.execute("SELECT match_rule FROM anchors WHERE event_a=?", (r["id"],))]
        assert rules and all("REFUSED:forwarded" in x for x in rules)


def test_sms_statement_anchors_match_ground_truth(demo):
    got = set()
    for a in demo.execute(
            """SELECT ra.locator AS sms, rb.locator AS stmt FROM anchors an
               JOIN events ea ON ea.id=an.event_a JOIN source_refs ra ON ra.id=ea.source_ref_id
               JOIN events eb ON eb.id=an.event_b JOIN source_refs rb ON rb.id=eb.source_ref_id
               WHERE an.match_rule='sms_statement' AND an.used_in_solve=1"""):
        got.add((a["sms"], a["stmt"]))
    want = {(f"row:{x['sms_row']}", x["locator"]) for x in TRUTH["anchors"]["sms_statement"]}
    assert got == want and len(want) >= 4


# ------------------------------------------------------------------ detections
def test_pass_through_positive():
    i = tx("M", "CR", "V", 250_000, 0)
    o = tx("M", "DR", "N", 235_000, 230)
    (h,) = dj.pass_through([i, o])
    assert h["in"] is i and h["out"] is o and round(h["ratio"], 2) == 0.94


@pytest.mark.parametrize("gap_s,ratio,res_s", [(250, 0.94, 1),     # too slow
                                               (100, 0.85, 1),     # too little passed on
                                               (200, 0.94, 60)])   # could be > 4 min at the wide end
def test_pass_through_negative(gap_s, ratio, res_s):
    i = tx("M", "CR", "V", 100_000, 0, res_s=res_s)
    o = tx("M", "DR", "N", 100_000 * ratio, gap_s, res_s=res_s)
    assert dj.pass_through([i, o]) == []


def test_pass_through_needs_same_statement_order():
    o = tx("M", "DR", "N", 94_000, 0)
    i = tx("M", "CR", "V", 100_000, 100)  # credit after the debit
    assert dj.pass_through([o, i]) == []


def test_fan_in_and_fan_out():
    ins = [tx("M", "CR", f"A{k}", 10_000, k * 3600) for k in range(3)]
    assert dj.fan(dj.transfers(ins), ents("M", "A0", "A1", "A2"), "in")[0]["n"] == 3
    outs = [tx("M", "DR", f"B{k}", 10_000, k * 3600) for k in range(3)]
    assert dj.fan(dj.transfers(outs), ents("M", "B0", "B1", "B2"), "out")[0]["n"] == 3


def test_fan_negative_two_parties_or_too_spread():
    two = [tx("M", "CR", "A0", 1, 0), tx("M", "CR", "A1", 1, 60), tx("M", "CR", "A0", 1, 120)]
    assert dj.fan(dj.transfers(two), ents("M", "A0", "A1"), "in") == []
    spread = [tx("M", "CR", f"A{k}", 1, k * 13 * 3600) for k in range(3)]  # 26 h span
    assert dj.fan(dj.transfers(spread), ents("M", "A0", "A1", "A2"), "in") == []


def test_structuring_positive_and_negative():
    pos = [tx("M", "DR", f"B{k}", a, k * 600) for k, a in enumerate([49_500, 49_000, 48_800])]
    assert len(dj.structuring(dj.transfers(pos), ents("M", "B0", "B1", "B2"))) == 1
    neg = [tx("M", "DR", f"B{k}", a, k * 600) for k, a in enumerate([49_500, 50_000, 44_000])]
    assert dj.structuring(dj.transfers(neg), ents("M", "B0", "B1", "B2")) == []


def test_cycle_found_in_time_order_only():
    fwd = [tx("A", "DR", "B", 100, 0), tx("B", "DR", "C", 90, 600), tx("C", "DR", "A", 80, 1200)]
    (c,) = dj.cycles(dj.transfers(fwd), ents("A", "B", "C"))
    assert [t.src for t in c["path"]] in (["A", "B", "C"], ["B", "C", "A"], ["C", "A", "B"])
    back = [tx("A", "DR", "B", 100, 1200), tx("B", "DR", "C", 90, 600), tx("C", "DR", "A", 80, 0)]
    assert dj.cycles(dj.transfers(back), ents("A", "B", "C")) == []


def test_same_transfer_in_two_statements_is_one_transfer():
    a = tx("V", "DR", "M", 50_000, 0, file="v.pdf", ref="R1", reliable=False)
    b = tx("M", "CR", "V", 50_000, 2, file="m.pdf", ref="R1")
    (t,) = dj.transfers([a, b])
    assert len(t.sightings) == 2 and t.reliable and t.best is b


def test_names_must_agree_to_merge():
    assert dj._names_agree("SHREE GANESH TRA", "SHREE GANESH TRADERS", 0.5)
    assert not dj._names_agree("P YADAV", "SHREE GANESH TRADERS", 0.5)


def test_name_conflict_keeps_accounts_apart(demo, monkeypatch):
    # every statement owner's name now "disagrees" with how other statements write it
    monkeypatch.setattr(dj, "_names_agree", lambda a, b, m: False)
    rep = dj.run(demo, "T")
    assert rep["detections"]["DJ-RES-001"] >= 4
    assert rep["detections"]["DJ-005"] == 0  # the cycle needs NGCB <-> DPBK resolved across statements
    assert rep["detections"]["DJ-001"] == 2  # pass-through lives inside one statement: unaffected
    monkeypatch.undo()
    dj.run(demo, "T")


# ------------------------------------------------------------------ demo case
def _finding_locators(conn, rule):
    out = []
    for f in conn.execute("SELECT id, basis_json FROM findings WHERE module='dhanjaal' AND rule_id=?", (rule,)):
        out.append({(r["file"], r["locator"]) for r in json.loads(f["basis_json"])["rows"]})
    return out


def test_demo_detections_match_ground_truth(demo):
    pt = _finding_locators(demo, "DJ-001")
    want = [{(p["statement"], p["in"]), (p["statement"], p["out"])} for p in EXP["pass_through"]]
    assert sorted(map(sorted, pt)) == sorted(map(sorted, want))
    ents_ = lambda rule: [json.loads(f[0])["entity"] for f in demo.execute(  # noqa: E731
        "SELECT basis_json FROM findings WHERE module='dhanjaal' AND rule_id=?", (rule,))]
    assert ents_("DJ-002") == EXP["fan_in"]
    assert ents_("DJ-003") == EXP["fan_out"]
    assert ents_("DJ-004") == EXP["structuring"]
    cyc = [sorted(json.loads(f[0])["cycle"]) for f in demo.execute(
        "SELECT basis_json FROM findings WHERE module='dhanjaal' AND rule_id='DJ-005'")]
    assert cyc == [sorted(c) for c in EXP["cycles"]]
    (rec,) = _finding_locators(demo, "DJ-REC-001")
    assert (EXP["reconcile_break"]["statement"], EXP["reconcile_break"]["at"]) in rec


def test_every_edge_dereferences_to_statement_row(demo):
    rows = demo.execute(
        """SELECT s.sha256, r.locator, ea.value AS src, eb.value AS dst FROM edges g
           JOIN events e ON e.id=g.event_id JOIN source_refs r ON r.id=e.source_ref_id
           JOIN sources s ON s.id=r.source_id
           JOIN entities ea ON ea.id=g.src_entity JOIN entities eb ON eb.id=g.dst_entity""").fetchall()
    assert len(rows) == 20
    for r in rows:
        assert len(r["sha256"]) == 64 and r["locator"].startswith("page:")


def test_resolution_alias_points_at_statement_owner(demo):
    row = demo.execute("""SELECT c.value FROM entities a JOIN entities c ON c.id=a.canonical_id
                          WHERE a.value LIKE '%SHREE GANESH TRA''%'""").fetchone()
    assert row["value"] == "NGCB:7310"


def test_dhanjaal_findings_are_review_and_cited(demo):
    for f in demo.execute("SELECT id, status FROM findings WHERE module='dhanjaal'"):
        assert f["status"] == "REVIEW"
        assert demo.execute("SELECT count(*) FROM finding_refs WHERE finding_id=?", (f["id"],)).fetchone()[0]


def test_money_api_and_page_viewer(demo):
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from samay.api import main

    main.set_connection(demo)
    main.DEMO_CASE = "T"
    try:
        cl = TestClient(main.app)
        m = cl.get("/api/money", params={"case_id": "T"}).json()
        assert len(m["transfers"]) == 16 and len(m["statements"]) == 3
        both = [t for t in m["transfers"] if len(t["sightings"]) == 2]
        assert len(both) == 4  # victim->mule1 x2, mule1->mule2 x2
        dashed = [t for t in m["transfers"] if not t["reliable"]]
        assert dashed and all(s["file"] == "statement_victim.pdf" for t in dashed for s in t["sightings"])
        s = both[0]["sightings"][0]
        v = cl.get(f"/api/source-refs/{s['source_ref_id']}", params={"context": 2}).json()
        hl = next(ln for ln in v["lines"] if ln["n"] == v["highlight"][0])
        assert s["raw_timestamp"].split()[-1] in hl["text"]
    finally:
        main.set_connection(None)
        main.DEMO_CASE = "SBIC/2026/DEMO-01"


def _wrap_narration(lines: list[str], needle: str, head: str) -> list[str]:
    """A long narration wrapped onto a second line, as real statements print long names."""
    out = list(lines)
    i = next(k for k, ln in enumerate(out) if needle in ln)
    out[i] = out[i].replace(needle, head)
    out.insert(i + 1, " " * 21 + needle[len(head):].strip())
    return out


def test_rows_lost_after_a_wrapped_narration_make_the_statement_unreliable(monkeypatch):
    """The table parser stops at the first line it cannot split. The rows it read still reconcile
    among themselves, so only the printed closing balance shows that later rows were lost."""
    from samay.dhanjaal import statement as stmt

    f = EXHIBITS / "statement_mule1.pdf"
    page = stmt.page_lines(f)[0]
    wrapped = _wrap_narration(page, "TO IMPS DR R KULKARNI ENTERPRISES DPBK ..0963", "TO IMPS DR R KULKARNI")
    monkeypatch.setattr(stmt, "page_lines", lambda p: [wrapped])
    st = parse_statement(f)
    assert len(st.rows) < 7  # rows after the wrapped line were not read...
    assert st.reliable is False  # ...and the statement says so instead of reconciling quietly
    assert st.reconcile_break["locator"] == "closing balance"
    assert st.reconcile_break["stated_paise"] == 33531000


def test_a_complete_statement_matches_its_closing_balance():
    for name in ("statement_mule1.pdf", "statement_mule2.pdf"):
        st = parse_statement(EXHIBITS / name)
        assert st.closing is not None and st.reliable and st.rows[-1].balance == st.closing
