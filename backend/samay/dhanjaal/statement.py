"""Bank / UPI statement PDFs -> TXN events (Dhan-Jaal).

Each supported bank layout is declared in LAYOUTS: how to recognise it, where the owner and
the time zone are stated, the column order of its transaction table, and how its narration
names the counterparty. Rows are split on runs of 2+ spaces (the table is text, not cells).

Every event's locator is  page:P/table:T/row:R  -> (file sha256, page, table index, row index),
row 1 being the first row under the table header on that page.

Balance reconciliation: opening balance + credits - debits must equal the stated running balance
on every row. The first row where it does not is recorded, and every event from that statement
is marked statement_reliable = false ("unreliable, verify manually").

OCR text layers confuse O/0 and l/1; inside numeric cells only, those are normalised and the
fix-up is recorded on the event. Nothing else is guessed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

from samay.model import Event, SourceRef
from samay.tz.resolver import resolve

SPLIT = re.compile(r"\s{2,}")
OFFSET = re.compile(r"UTC\s?([+-])(\d{2}):?(\d{2})")


@dataclass
class Layout:
    bank: str
    signature: str
    header_starts: str
    columns: list[str]            # field names in table order
    time_format: str
    owner_name: str               # regex, group 1
    owner_acct: str               # regex, group 1
    ifsc: str                     # regex, group 1
    opening: str                  # regex, group 1
    narration: str                # regex with named groups (name, bank, last4 optional)
    closing: str                  # regex, group 1: the printed closing balance
    narration_field: str = "narration"


LAYOUTS = [
    Layout("CUBK", "COASTAL UNION BANK", "Date ",
           ["date", "time", "narration", "ref", "debit", "credit", "balance"], "%d-%m-%Y %H:%M:%S",
           r"Account holder:\s*(.+)", r"Account no:\s*(\d+)", r"IFSC:\s*(\w+)", r"Opening balance:\s*([\d,.Ol]+)",
           r"^(?P<ch>[A-Z]+)/(?P<dir>DR|CR)/(?P<ref>\w+)/(?P<name>[^/]+?)(?:/(?P<bank>[A-Z]{4})/X+(?P<last4>\d{4}))?$",
           r"Closing balance:\s*([\d,.Ol]+)"),
    Layout("NGCB", "NORTHGATE CO-OPERATIVE BANK", "Txn Date-Time",
           ["datetime", "narration", "debit", "credit", "balance", "ref"], "%Y-%m-%d %H:%M:%S",
           r"Customer:\s*(.+?)\s*\(", r"A/c\s+(\d+)", r"IFSC\s+(\w+)", r"Opening Balance\s+([\d,.Ol]+)",
           r"^(?:BY|TO) (?P<ch>\w+) (?P<dir>CR|DR) (?P<name>.+) (?P<bank>[A-Z]{4}) \.\.(?P<last4>\d{4})$",
           r"Closing Balance\s+([\d,.Ol]+)"),
    Layout("DPBK", "Deccan Pioneer Bank", "Value Dt",
           ["date", "time", "narration", "ref", "amount", "drcr", "balance"], "%d/%m/%Y %H:%M:%S",
           r"Name:\s*(.+?)\s{2,}", r"Account Number:\s*(\d+)", r"IFSC:\s*(\w+)", r"Balance B/F:\s*([\d,.Ol]+)",
           r"^(?P<ch>\w+)-(?P<ref>\w+)-(?P<name>.+)-(?P<bank>[A-Z]{4})-XX(?P<last4>\d{4})$",
           r"Balance C/F:\s*([\d,.Ol]+)"),
]


def money(cell: str) -> tuple[int, list[str]]:
    """'2,5O,OOO.0O' -> (25000000 paise, ['O->0']). '-' or '' -> 0."""
    cell = cell.strip()
    if cell in ("", "-"):
        return 0, []
    fixes = []
    fixed = cell
    for bad, good in (("O", "0"), ("o", "0"), ("l", "1"), ("I", "1")):
        if bad in fixed:
            fixes.append(f"{bad}->{good}")
            fixed = fixed.replace(bad, good)
    if not re.fullmatch(r"\d{1,3}(,\d{2})*(,\d{3})?\.\d{2}|\d+\.\d{2}", fixed):
        raise ValueError(f"not an amount: {cell!r}")
    return int(fixed.replace(",", "").replace(".", "")), fixes


@dataclass
class Row:
    page: int
    table: int
    row: int
    line: str
    cells: dict
    when: datetime | None = None
    dr: int = 0
    cr: int = 0
    balance: int = 0
    fixes: list[str] = field(default_factory=list)
    cp: dict = field(default_factory=dict)

    @property
    def locator(self) -> str:
        return f"page:{self.page}/table:{self.table}/row:{self.row}"


@dataclass
class Statement:
    layout: Layout
    owner_name: str
    owner_acct: str
    owner_bank: str
    tz_text: str | None
    tz: timezone | None
    opening: int
    rows: list[Row]
    reliable: bool = True
    reconcile_break: dict | None = None
    closing: int | None = None      # printed closing balance, if the statement has one
    closing_line: str | None = None

    @property
    def owner_key(self) -> str:
        return f"{self.owner_bank}:{self.owner_acct[-4:]}"


def page_lines(path: Path) -> list[list[str]]:
    import pypdf

    return [(p.extract_text() or "").splitlines() for p in pypdf.PdfReader(str(path)).pages]


def detect(text: str) -> Layout | None:
    return next((lay for lay in LAYOUTS if lay.signature in text), None)


def parse_statement(path: Path) -> Statement:
    pages = page_lines(path)
    full = "\n".join("\n".join(p) for p in pages)
    lay = detect(full)
    if lay is None:
        raise ValueError("unrecognised statement layout")

    def find(rx):
        m = re.search(rx, full)
        return m.group(1).strip() if m else None

    tz_line = next((ln for p in pages for ln in p if OFFSET.search(ln)), None)
    tz = None
    if tz_line:
        sign, hh, mm = OFFSET.search(tz_line).groups()
        off = timedelta(hours=int(hh), minutes=int(mm))
        tz = timezone(off if sign == "+" else -off)
    opening, _ = money(find(lay.opening) or "0.00")
    st = Statement(lay, find(lay.owner_name) or "?", find(lay.owner_acct) or "????",
                   (find(lay.ifsc) or lay.bank)[:4], tz_line.strip() if tz_line else None, tz, opening, [])
    closing_line = next((ln for p in pages for ln in p if re.search(lay.closing, ln)), None)
    if closing_line:
        st.closing, _ = money(re.search(lay.closing, closing_line).group(1))
        st.closing_line = closing_line.strip()

    for pno, lines in enumerate(pages, start=1):
        hdr = next((i for i, ln in enumerate(lines) if ln.startswith(lay.header_starts)), None)
        if hdr is None:
            continue
        r = 0
        for ln in lines[hdr + 1:]:
            cells = SPLIT.split(ln.strip())
            if len(cells) != len(lay.columns):
                break  # end of table (closing-balance line etc.)
            r += 1
            st.rows.append(_row(lay, pno, r, ln, dict(zip(lay.columns, cells))))
    _reconcile(st)
    return st


def _row(lay: Layout, page: int, r: int, line: str, c: dict) -> Row:
    row = Row(page, 1, r, line, c)
    stamp = c["datetime"] if "datetime" in c else f"{c['date']} {c['time']}"
    row.when = datetime.strptime(stamp, lay.time_format)
    if "amount" in c:
        amt, f1 = money(c["amount"])
        row.dr, row.cr = (amt, 0) if c["drcr"].upper() == "DR" else (0, amt)
    else:
        row.dr, f1 = money(c["debit"])
        row.cr, f2 = money(c["credit"])
        f1 = f1 + f2
    row.balance, f3 = money(c["balance"])
    row.fixes = sorted(set(f1 + f3))
    m = re.match(lay.narration, c[lay.narration_field])
    if m and m.groupdict().get("last4"):
        row.cp = {"kind": "account", "name": m["name"].strip(), "bank": m["bank"], "last4": m["last4"],
                  "channel": m["ch"]}
    elif m:
        name = m["name"].strip()
        row.cp = {"kind": "cash" if m["ch"] == "ATM" else "external", "name": name, "channel": m["ch"]}
    else:
        row.cp = {"kind": "unparsed", "name": c[lay.narration_field]}
    return row


def _reconcile(st: Statement) -> None:
    running = st.opening
    for row in st.rows:
        running += row.cr - row.dr
        if running != row.balance:
            if st.reliable:
                st.reliable = False
                st.reconcile_break = {"locator": row.locator, "expected_paise": running,
                                      "stated_paise": row.balance, "line": row.line}
            running = row.balance  # re-base so one misread does not cascade
    # A table that ends early (a narration wrapped onto a second line, a row split into too many
    # cells) drops every later row on the page, and the rows that were read still reconcile among
    # themselves. The printed closing balance is the check that every row was read.
    if st.closing is not None and running != st.closing and st.reliable:
        st.reliable = False
        st.reconcile_break = {"locator": "closing balance", "expected_paise": running,
                              "stated_paise": st.closing, "line": st.closing_line,
                              "problem": "rows read do not add up to the printed closing balance: "
                                         "rows may be missing or misread"}


def entity_key(cp: dict) -> str:
    if cp.get("kind") == "account":
        return f"{cp['bank']}:{cp['last4']}"
    return f"{cp.get('kind', 'external')}:{cp.get('name', '?')}"


class StatementAdapter:
    name = "bank_statement_pdf"
    version = "0.1.0"
    trusted_clock = True

    def sniff(self, path: Path, head: str) -> bool:
        if path.suffix.lower() != ".pdf":
            return False
        try:
            return detect("\n".join(page_lines(path)[0])) is not None
        except Exception:  # noqa: BLE001 - not a readable statement
            return False

    def parse(self, path: Path, *, source_id: int, case_id: str) -> Iterator[Event]:
        st = parse_statement(path)
        device = f"bank_{st.owner_bank}"
        for row in st.rows:
            if st.tz is not None:
                res = resolve(row.when.replace(tzinfo=st.tz), resolution_ms=1000)
                decl = f"statement header: '{st.tz_text}'"
            else:
                res = resolve(row.when, resolution_ms=1000, declared_zone=None)
                decl = res.tz_declaration
            cp_key = entity_key(row.cp)
            yield Event(
                case_id=case_id, raw_timestamp=row.cells.get("datetime") or f"{row.cells['date']} {row.cells['time']}",
                tz_declaration=decl, provenance_class=res.provenance_class,
                utc_lower=res.interval.lower, utc_upper=res.interval.upper,
                kind="TXN", device_label=device, actor=st.owner_key, counterparty=cp_key,
                payload={"dir": "DR" if row.dr else "CR", "amount_paise": row.dr or row.cr,
                         "balance_paise": row.balance, "ref": row.cells.get("ref"),
                         "narration": row.cells[st.layout.narration_field], "counterparty": row.cp,
                         "owner_key": st.owner_key, "owner_name": st.owner_name,
                         "owner_last4": st.owner_acct[-4:], "bank_layout": st.layout.bank,
                         "statement_reliable": st.reliable, "reconcile_break": st.reconcile_break,
                         "ocr_fixups": row.fixes, "page": row.page, "table": row.table, "row": row.row,
                         **res.payload()},
                source_ref=SourceRef(source_id, row.locator, self.name, self.version),
            )


LOC = re.compile(r"^page:(\d+)/table:(\d+)/row:(\d+)$")


def locate(path: Path, locator: str) -> tuple[list[str], int]:
    """(lines of that page, 0-based index of the row's line) for the source viewer."""
    m = LOC.match(locator)
    if not m:
        raise ValueError(locator)
    page, _table, row = (int(x) for x in m.groups())
    # The file is read again here, after ingest; if it has since been damaged or replaced, say
    # what no longer matches instead of failing with a bare error.
    try:
        pages = page_lines(path)
    except Exception as e:  # noqa: BLE001 - pypdf raises many types; re-raised with the reason
        raise LookupError(f"cannot read {path.name} as a PDF any more: {e}") from e
    if not 1 <= page <= len(pages):
        raise LookupError(f"{path.name} has {len(pages)} page(s); page {page} is gone")
    lines = pages[page - 1]
    lay = detect("\n".join("\n".join(p) for p in pages))
    if lay is None:
        raise LookupError(f"{path.name} is no longer a recognised statement layout")
    hdr = next((i for i, ln in enumerate(lines) if ln.startswith(lay.header_starts)), None)
    if hdr is None or hdr + row >= len(lines):
        raise LookupError(f"row {row} of the table on page {page} is no longer in {path.name}")
    return lines, hdr + row
