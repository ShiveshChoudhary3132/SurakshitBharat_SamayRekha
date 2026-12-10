"""Synthetic bank statements + handset SMS inbox for the Dhan-Jaal module (build step 8).

Three fictional banks, three different statement layouts, one money trail:

  victim  ARJUN MEHRA            Coastal Union Bank (CUBK)        ..4821
    -> mule1  SHREE GANESH TRADERS   Northgate Co-operative (NGCB)  ..7310   rapid pass-through x2 (94 %)
    -> mule2  R KULKARNI ENTERPRISES Deccan Pioneer Bank (DPBK)     ..0963   fan-out, structuring < 50,000
    -> M TRADERS (KVRB ..4418) -> back to mule1                             circularity

Planted defects:
  * statement_victim.pdf page 2 is an OCR text layer: O/0 and l/1 confusions in amounts, and one
    balance digit misread, so the running balance no longer reconciles -> "unreliable, verify manually".
  * Each bank's server clock is authoritative (offset 0). The handset receives the bank SMS 1-3 s after
    posting, on its own clock (+3 m 10 s) -> SMS <-> statement anchors.

All names, account numbers, bank codes and reference numbers are invented.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))


def T(d, h, m, s=0):
    return datetime(2026, 11, d, h, m, s, tzinfo=IST)


VIC = {"name": "ARJUN MEHRA", "bank": "CUBK", "acct": "301200454821", "ifsc": "CUBK0000412"}
M1 = {"name": "SHREE GANESH TRADERS", "bank": "NGCB", "acct": "770019027310", "ifsc": "NGCB0001093"}
M2 = {"name": "R KULKARNI ENTERPRISES", "bank": "DPBK", "acct": "552100880963", "ifsc": "DPBK0000261"}
EXT = {
    "EMP": ("ORBIT SOFTLABS PVT LTD", "ORBK", "0057"),
    "SP": ("S PILLAI", "ORBK", "6602"),
    "VN": ("V NAIR", "PLMB", "9154"),
    "MT": ("M TRADERS", "KVRB", "4418"),
    "OSM": ("OM SAI MOBILES", "ORBK", "1187"),
    "PY": ("P YADAV", "PLMB", "2290"),
    "KR": ("K RAO", "KVRB", "3345"),
    "RS": ("RAHUL SETHI", "ORBK", "5520"),
}
PARTY = {"VIC": (VIC["name"], VIC["bank"], VIC["acct"][-4:]), "M1": (M1["name"], M1["bank"], M1["acct"][-4:]),
         "M2": (M2["name"], M2["bank"], M2["acct"][-4:]), **EXT}

# Transfers: (tag, true posting time at sender bank, from, to, amount paise, channel, ref)
# Receiver bank posts 2 s later. None as an endpoint = non-account (POS, biller, ATM).
TRANSFERS = [
    ("salary", T(1, 9, 30, 12), "EMP", "VIC", 105_000_00, "NEFT", "N306110457712"),
    ("power", T(3, 19, 2, 40), "VIC", "BILL:CITY POWER", 3_420_00, "BILLPAY", "630319024411"),
    ("grocery", T(5, 18, 44, 5), "VIC", "POS:FRESH MART", 2_186_50, "POS", "630518440927"),
    ("atm", T(6, 11, 15, 30), "VIC", "CASH:ATM", 10_000_00, "ATM", "630611153318"),
    ("sp_in", T(7, 9, 40, 20), "SP", "M1", 75_000_00, "UPI", "631109402236"),
    ("txn_1", T(7, 10, 7, 41), "VIC", "M1", 50_000_00, "UPI", "631104582217"),
    ("pass_1", T(7, 10, 11, 28), "M1", "M2", 47_000_00, "IMPS", "631110113390"),
    ("vn_in", T(7, 11, 31, 58), "VN", "M1", 120_000_00, "UPI", "631111315840"),
    ("txn_2", T(7, 12, 57, 38), "VIC", "M1", 250_000_00, "UPI", "631112907764"),
    ("pass_2", T(7, 13, 1, 30), "M1", "M2", 235_000_00, "IMPS", "631113012855"),
    ("s_1", T(7, 13, 18, 2), "M2", "OSM", 49_500_00, "IMPS", "631113180671"),
    ("s_2", T(7, 13, 22, 47), "M2", "PY", 49_000_00, "IMPS", "631113224409"),
    ("s_3", T(7, 13, 27, 15), "M2", "KR", 48_800_00, "IMPS", "631113271185"),
    ("s_4", T(7, 13, 33, 40), "M2", "MT", 49_900_00, "IMPS", "631113335562"),
    ("circle", T(7, 17, 30, 3), "MT", "M1", 20_000_00, "UPI", "631117302290"),
    ("friend", T(8, 10, 5, 0), "VIC", "RS", 1_500_00, "UPI", "631210050018"),
]
RECEIVE_LAG = timedelta(seconds=2)


def inr(paise: int) -> str:
    rupees, p = divmod(paise, 100)
    s = str(rupees)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups) + "," + tail
    return f"{s}.{p:02d}"


def _rows_for(owner: str):
    """Statement rows for one account, in posting order: (time, tag, dr/cr, amount, counterparty, ch, ref)."""
    out = []
    for tag, when, src, dst, amt, ch, ref in TRANSFERS:
        if src == owner:
            out.append((when, tag, "DR", amt, dst, ch, ref))
        if dst == owner:
            out.append((when + RECEIVE_LAG, tag, "CR", amt, src, ch, ref))
    return sorted(out, key=lambda r: r[0])


def _cp(key):
    return PARTY.get(key)


# ------------------------------------------------------------------ three layouts
def _fmt_victim(r):
    when, _tag, d, amt, cp, ch, ref = r
    p = _cp(cp)
    if p:
        narr = f"{ch}/{d}/{ref}/{p[0][:16]}/{p[1]}/XXXX{p[2]}"
    else:
        narr = f"{ch}/{d}/{ref}/{cp.split(':', 1)[1]}"
    return [when.strftime("%d-%m-%Y"), when.strftime("%H:%M:%S"), narr, ref,
            inr(amt) if d == "DR" else "-", inr(amt) if d == "CR" else "-"]


def _fmt_m1(r):
    when, _tag, d, amt, cp, ch, ref = r
    name, bank, last4 = _cp(cp)
    desc = (f"BY {ch} CR {name} {bank} ..{last4}" if d == "CR" else f"TO {ch} DR {name} {bank} ..{last4}")
    return [when.strftime("%Y-%m-%d %H:%M:%S"), desc, inr(amt) if d == "DR" else "-",
            inr(amt) if d == "CR" else "-"]


def _fmt_m2(r):
    when, _tag, d, amt, cp, ch, ref = r
    name, bank, last4 = _cp(cp)
    return [when.strftime("%d/%m/%Y"), when.strftime("%H:%M:%S"), f"{ch}-{ref}-{name}-{bank}-XX{last4}", ref,
            inr(amt), d]


def _pad(cells, widths):
    return "  ".join(c.ljust(w) if i < len(cells) - 1 else c for i, (c, w) in enumerate(zip(cells, widths)))


OCR_MAP = str.maketrans({"0": "O", "1": "l"})


def _ocr(s: str, rng: random.Random) -> str:
    """Corrupt some digits the way a poor OCR pass does (only O/0 and l/1 confusions)."""
    return "".join(ch.translate(OCR_MAP) if ch in "01" and rng.random() < 0.35 else ch for ch in s)


def statements(rng: random.Random, clean: bool = False) -> dict:
    """Return {file name: {"pages": [[lines]], "rows": [...truth...], ...}}.

    clean=True (control case): page 2 is a clean text layer, no OCR confusions, balance correct."""
    out = {}

    # ---- victim: Coastal Union Bank, 2 pages; page 2 is an OCR text layer with a misread balance
    bal = 412_560_00
    rows = _rows_for("VIC")
    head = ["COASTAL UNION BANK  -  Statement of Account   (synthetic exhibit, fictional bank)",
            f"Account holder: {VIC['name']}",
            f"Account no: {VIC['acct']}    IFSC: {VIC['ifsc']}",
            "Period: 01-11-2026 to 08-11-2026",
            "All times IST (UTC+05:30)",
            f"Opening balance: {inr(bal)}", ""]
    widths = [10, 8, 54, 13, 12, 12, 13]
    hdr = _pad(["Date", "Time", "Narration", "Ref No", "Debit", "Credit", "Balance"], widths)
    pages, truth = [head + [hdr]], []
    for i, r in enumerate(rows):
        bal += r[3] if r[2] == "CR" else -r[3]
        if i == 4:  # page break before the 07-11 rows
            pages.append(["COASTAL UNION BANK  -  Statement of Account  (contd.)",
                          "[page 2: scanned copy, text layer produced by OCR]", "", hdr])
        cells = _fmt_victim(r) + [inr(bal)]
        page_no = len(pages)
        shown = list(cells)
        defect = None
        if page_no == 2 and not clean:
            shown = [shown[0], shown[1], shown[2], shown[3]] + [_ocr(c, rng) for c in shown[4:]]
            if r[1] == "txn_2":  # misread balance digit: 3 -> 8
                good = inr(bal)
                shown[6] = _ocr(good.replace("3", "8", 1), rng)
                defect = {"printed": shown[6], "true_balance": good}
        pages[-1].append(_pad(shown, widths))
        truth.append({"tag": r[1], "page": page_no, "table": 1,
                      "row": len(pages[-1]) - pages[-1].index(hdr) - 1, "dir": r[2], "amount_paise": r[3],
                      "true_ist": r[0].isoformat(), "ref": r[6], "balance_defect": defect})
    pages[-1] += ["", f"Closing balance: {inr(bal) if clean else _ocr(inr(bal), rng)}"]
    if clean:
        pages[1][1] = "[page 2]"
    out["statement_victim.pdf"] = {"pages": pages, "rows": truth, "owner": VIC, "bank_device": "bank_CUBK",
                                   "reliable": clean}

    # ---- mule1: Northgate Co-operative Bank, one page, ISO date-time, Withdrawal/Deposit columns
    bal = 102_310_00
    head = ["NORTHGATE CO-OPERATIVE BANK LTD.   (synthetic exhibit, fictional bank)",
            f"Customer: {M1['name']} (Current A/c)",
            f"A/c {M1['acct']}   Branch IFSC {M1['ifsc']}",
            "Statement from 06 Nov 2026 to 08 Nov 2026 | Time zone: UTC+05:30",
            f"Opening Balance  {inr(bal)}", ""]
    widths = [19, 50, 15, 15, 14, 12]
    hdr = _pad(["Txn Date-Time", "Description", "Withdrawal(Dr)", "Deposit(Cr)", "Balance", "UTR/Ref"], widths)
    page, truth = head + [hdr], []
    for r in _rows_for("M1"):
        bal += r[3] if r[2] == "CR" else -r[3]
        page.append(_pad(_fmt_m1(r) + [inr(bal), r[6]], widths))
        truth.append({"tag": r[1], "page": 1, "table": 1, "row": len(page) - page.index(hdr) - 1,
                      "dir": r[2], "amount_paise": r[3], "true_ist": r[0].isoformat(), "ref": r[6]})
    page += ["", f"Closing Balance  {inr(bal)}"]
    out["statement_mule1.pdf"] = {"pages": [page], "rows": truth, "owner": M1, "bank_device": "bank_NGCB",
                                  "reliable": True}

    # ---- mule2: Deccan Pioneer Bank, one page, dd/mm/yyyy + single Amount column with Dr/Cr flag
    bal = 6_880_00
    head = ["Deccan Pioneer Bank  -  e-Statement   (synthetic exhibit, fictional bank)",
            f"Name: {M2['name']}    Account Number: {M2['acct']}    IFSC: {M2['ifsc']}",
            "Times in Indian Standard Time, UTC+05:30",
            f"Balance B/F: {inr(bal)}", ""]
    widths = [10, 8, 52, 13, 12, 5, 13]
    hdr = _pad(["Value Dt", "Posted", "Particulars", "Chq/Ref No", "Amount", "Dr/Cr", "Balance"], widths)
    page, truth = head + [hdr], []
    for r in _rows_for("M2"):
        bal += r[3] if r[2] == "CR" else -r[3]
        page.append(_pad(_fmt_m2(r) + [inr(bal)], widths))
        truth.append({"tag": r[1], "page": 1, "table": 1, "row": len(page) - page.index(hdr) - 1,
                      "dir": r[2], "amount_paise": r[3], "true_ist": r[0].isoformat(), "ref": r[6]})
    page += ["", f"Balance C/F: {inr(bal)}"]
    out["statement_mule2.pdf"] = {"pages": [page], "rows": truth, "owner": M2, "bank_device": "bank_DPBK",
                                  "reliable": True}
    return out


def render_statement_pdf(pages: list[list[str]], title: str) -> bytes:
    import pdfgen

    objs = {1: b"<< /Type /Catalog /Pages 2 0 R >>",
            3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
            4: (f"<< /Title ({title}) /Producer (Synthetic statement generator 1.0)"
                f" /CreationDate (D:20261109100000+05'30') >>").encode()}
    kids = []
    n = 5
    for lines in pages:
        ops = ["BT", "/F1 7.5 Tf", "10 TL", "28 560 Td"] + \
              [f"({pdfgen._esc(ln)}) Tj T*" for ln in lines] + ["ET"]
        objs[n + 1] = pdfgen.stream_obj("\n".join(ops).encode("latin-1"))
        objs[n] = (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] /Contents {n + 1} 0 R"
                   f" /Resources << /Font << /F1 3 0 R >> >> >>").encode()
        kids.append(f"{n} 0 R")
        n += 2
    objs[2] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode()
    return pdfgen.build(objs, root=1, info=4)


# ------------------------------------------------------------------ handset SMS inbox
def sms_inbox(skew: timedelta, rng: random.Random) -> tuple[list[list[str]], list[dict]]:
    """Bank SMS for every victim-account posting, received 1-3 s later on the handset clock."""
    rows, truth = [], []
    for when, tag, d, amt, cp, ch, ref in _rows_for("VIC"):
        delay = timedelta(seconds=rng.randint(1, 3))
        verb = {"DR": "debited from", "CR": "credited to"}[d]
        if ch == "ATM":
            verb = "withdrawn from"
        body = (f"Rs.{inr(amt)} {verb} A/c XX{VIC['acct'][-4:]} on {when:%d-%m-%y}. {ch} Ref {ref}. "
                f"Not you? Call 1800XXXXXXX -CUBANK")
        rows.append([(when + delay + skew).replace(tzinfo=None), "AD-CUBANK", body])
        truth.append({"tag": tag, "true_ist": (when + delay).isoformat(), "delay_s": delay.seconds,
                      "ref": ref, "amount_paise": amt})
    rows.append([datetime(2026, 11, 7, 11, 40, 12) + skew, "VM-SHPKRT",
                 "Your parcel is out for delivery today. Track in app."])
    rows.append([datetime(2026, 11, 7, 16, 25, 3) + skew, "+91 55501 37731",
                 "Sir server maintenance, will call back. Do not visit office."])
    order = sorted(range(len(rows)), key=lambda i: rows[i][0])
    out, line_of = [], {}
    for line, i in enumerate(order, start=2):
        when, sender, body = rows[i]
        out.append([str(line - 1), sender, when.strftime("%d-%m-%Y %H:%M:%S"), body])
        line_of[i] = line
    for i, t in enumerate(truth):
        t["sms_row"] = line_of[i]
    return out, truth


def expected(stmts: dict, clean: bool = False) -> dict:
    def loc(fname, tag, d):
        r = next(r for r in stmts[fname]["rows"] if r["tag"] == tag and r["dir"] == d)
        return f"page:{r['page']}/table:{r['table']}/row:{r['row']}"

    m1, m2 = "statement_mule1.pdf", "statement_mule2.pdf"
    return {
        "accounts": {"victim": "CUBK:4821", "mule1": "NGCB:7310", "mule2": "DPBK:0963"},
        "pass_through": [
            {"statement": m1, "in": loc(m1, "txn_1", "CR"), "out": loc(m1, "pass_1", "DR"), "ratio": 0.94},
            {"statement": m1, "in": loc(m1, "txn_2", "CR"), "out": loc(m1, "pass_2", "DR"), "ratio": 0.94},
        ],
        "fan_in": ["NGCB:7310"],
        "fan_out": ["DPBK:0963"],
        "structuring": ["DPBK:0963"],
        "cycles": [["NGCB:7310", "DPBK:0963", "KVRB:4418"]],
        "unreliable_statements": [] if clean else ["statement_victim.pdf"],
        "reconcile_break": None if clean else {"statement": "statement_victim.pdf",
                                               "at": loc("statement_victim.pdf", "txn_2", "DR")},
    }
