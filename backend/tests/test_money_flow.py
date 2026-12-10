"""Scatter-gather (DJ-006) and the layered, time-ordered money trace."""
from samay.dhanjaal import run as dj
from samay.dhanjaal.trace import trace
from tests.test_dhanjaal import EXP, ents, tx

H = 3600


def _sg(back_times, ratio=0.95, mids=("M1", "M2", "M3")):
    out = [tx("S", "DR", m, 10_000, k * 60) for k, m in enumerate(mids)]
    back = [tx(m, "DR", "T", 10_000 * ratio, t) for m, t in zip(mids, back_times)]
    return dj.transfers(out + back), ents("S", "T", *mids)


def test_scatter_gather_positive():
    (h,) = dj.scatter_gather(*_sg([H, 2 * H, 3 * H]))
    assert h["entity"] == "S" and h["target"] == "T" and len(h["legs"]) == 3


def test_scatter_gather_needs_time_order_ratio_window_and_three_paths():
    assert dj.scatter_gather(*_sg([H, 2 * H, 30])) == []               # one forward before its receipt
    assert dj.scatter_gather(*_sg([H, 2 * H, 3 * H], ratio=0.3)) == []  # forwards too little
    assert dj.scatter_gather(*_sg([H, 2 * H, 80 * H])) == []            # outside 72 h
    assert dj.scatter_gather(*_sg([H, 2 * H], mids=("M1", "M2"))) == []


def test_scatter_gather_ground_truth_is_empty_for_both_cases():
    assert EXP.get("scatter_gather", []) == []


def _chain():
    return [tx("V", "DR", "A", 1000, 0), tx("X", "DR", "A", 5000, -600),   # A already held 5000 of its own
            tx("A", "DR", "B", 3000, 600), tx("B", "DR", "C", 2000, 1200),
            tx("B", "DR", "D", 500, -300)]                                  # B paid D before any traced money came


def test_trace_layers_and_upper_bounds():
    r = trace(dj.transfers(_chain()), {**ents("V", "A", "B", "C", "D", "X"), "A": {"kind": "account", "name": "A",
                                                                                     "statement": "a.pdf"}}, "V")
    acc = {a["key"]: a for a in r["accounts"]}
    assert [acc[k]["layer"] for k in "ABC"] == [1, 2, 3]
    assert acc["B"]["received_max_paise"] == 1000_00      # A sent 3000, but only 1000 was ever traced
    assert acc["C"]["received_max_paise"] == 1000_00
    assert "D" not in acc                                 # paid before the traced money arrived
    # A had 5000 of its own: its 3000 payment may have been all own money, so all 1000 may still be there
    assert acc["A"]["held_max_paise"] == 1000_00 and acc["C"]["held_max_paise"] is None
    assert "unknown" in acc["C"]["note"]
    assert all(h["rows"] and h["rows"][0]["locator"].startswith("page:") for h in r["hops"])


def test_trace_dst_limits_the_seed():
    trs = dj.transfers([tx("V", "DR", "A", 100, 0), tx("V", "DR", "E", 100, 10)])
    r = trace(trs, ents("V", "A", "E"), "V", dst="A")
    assert [a["key"] for a in r["accounts"]] == ["A"] and r["seeded_paise"] == 100_00


def test_libr_lower_bound_from_balances():
    # A holds 100 of its own, receives 1000 traced, then pays 900 and 150 on; balances printed after each row
    rows = [tx("V", "DR", "A", 1000, 0),
            tx("A", "DR", "B", 900, 60), tx("A", "DR", "C", 150, 120)]
    rows[1].balance, rows[2].balance = 200_00, 50_00   # after 900 out: 200 left; after 150: 50 left
    e = {**ents("V", "A", "B", "C"), "A": {"kind": "account", "name": "A", "statement": "a.pdf"}}
    for r in rows[1:]:
        r.owner = "A"
    h = {x["dst"]: x for x in trace(dj.transfers(rows), e, "V")["hops"]}
    assert h["B"]["carried_min_paise"] == 800_00   # 1000 traced, balance 200 after: at least 800 left
    assert h["C"]["carried_min_paise"] == 150_00   # 200 traced at most still held, balance 50: 150 forced out
    assert all(x["carried_min_paise"] <= x["carried_max_paise"] for x in h.values())


def test_libr_gives_nothing_without_a_reliable_statement():
    rows = [tx("V", "DR", "A", 1000, 0), tx("A", "DR", "B", 900, 60, reliable=False)]
    rows[1].balance = 0
    e = {**ents("V", "A", "B"), "A": {"kind": "account", "name": "A", "statement": "a.pdf"}}
    (_, hb) = trace(dj.transfers(rows), e, "V")["hops"]
    assert hb["carried_min_paise"] == 0 and hb["carried_max_paise"] == 900_00


def _gs(out_at=7200, n_out=3, ratio=0.9):
    ins = [tx(f"A{k}", "DR", "M", 10_000, k * 60) for k in range(3)]
    outs = [tx("M", "DR", f"B{k}", 10_000 * ratio, out_at + k * 60) for k in range(n_out)]
    return dj.transfers(ins + outs), ents("M", *(f"A{k}" for k in range(3)), *(f"B{k}" for k in range(n_out)))


def test_gather_scatter_positive_and_negative():
    (h,) = dj.gather_scatter(*_gs())
    assert h["entity"] == "M" and h["n_in"] == 3 and h["n_out"] == 3
    assert dj.gather_scatter(*_gs(out_at=-3600)) == []      # paid out before anything came in
    assert dj.gather_scatter(*_gs(n_out=2)) == []
    assert dj.gather_scatter(*_gs(ratio=0.3)) == []         # most of the money stayed
    assert dj.gather_scatter(*_gs(out_at=30 * 3600)) == []  # outside 24 h
    assert EXP.get("gather_scatter", []) == []
