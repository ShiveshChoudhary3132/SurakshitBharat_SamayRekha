"""The only write path into the database.

Citation rules enforced here and in schema.sql:
* events.source_ref_id is NOT NULL + FK -> an uncited event cannot be stored (DB layer).
* store_finding() writes a finding and its refs in one transaction and refuses zero refs,
  so a finding row never exists without at least one finding_refs row.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from samay.model import Event, Finding, SourceRef

SCHEMA = Path(__file__).with_name("schema.sql")


class UncitedFindingError(ValueError):
    pass


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def connect(path: str | Path = ":memory:") -> sqlite3.Connection:
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    _migrate_event_kinds(conn)
    _migrate_devices_per_case(conn)
    return conn


def _migrate_event_kinds(conn) -> None:
    """Databases created before the SEIZURE kind existed carry the old CHECK list. SQLite cannot
    alter a CHECK, so the events table is rebuilt from the current schema with every row kept."""
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='events'").fetchone()[0]
    if "'SEIZURE'" in sql:
        return
    new = SCHEMA.read_text(encoding="utf-8").split("CREATE TABLE IF NOT EXISTS events(", 1)[1]
    new = "CREATE TABLE events_new(" + new.split(");", 1)[0] + ");"
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        with conn:
            conn.execute(new)
            conn.execute("INSERT INTO events_new SELECT * FROM events")
            conn.execute("DROP TABLE events")
            conn.execute("ALTER TABLE events_new RENAME TO events")
            conn.execute("CREATE INDEX IF NOT EXISTS ix_events_case_time ON events(case_id, utc_lower)")
            bad = conn.execute("PRAGMA foreign_key_check").fetchall()
            if bad:
                raise sqlite3.IntegrityError(f"migration left dangling references: {bad[:3]}")
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def _migrate_devices_per_case(conn) -> None:
    """Databases from before devices were per case have one row per label shared by every case.
    Each (device, case) pair in use becomes its own row and the events are re-pointed. A clock
    that more than one case shared is reset to unknown: its stored offset was solved for whichever
    case ran last, so it is not trusted for any of them until that case is analysed again."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(devices)")}
    if "case_id" in cols:
        return
    new = SCHEMA.read_text(encoding="utf-8").split("CREATE TABLE IF NOT EXISTS devices(", 1)[1]
    new = "CREATE TABLE devices_new(" + new.split(");", 1)[0] + ");"
    pairs = conn.execute("SELECT DISTINCT device_id, case_id FROM events WHERE device_id IS NOT NULL"
                         " ORDER BY device_id, case_id").fetchall()
    shared = {r[0] for r in conn.execute("SELECT device_id FROM events WHERE device_id IS NOT NULL"
                                         " GROUP BY device_id HAVING COUNT(DISTINCT case_id) > 1")}
    old = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM devices")}
    next_id = max(old, default=0) + 1  # new ids never collide with ids still being re-pointed
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        with conn:
            conn.execute(new)
            for dev, case in pairs:
                d = old[dev]
                vals = ((None, None, 0, "migrated: this clock was shared between cases; re-ingest the "
                         "case to solve it from its own anchors") if dev in shared
                        else (d["clock_offset_ms"], d["clock_sigma_ms"], d["anchor_count"], d["method"]))
                conn.execute("INSERT INTO devices_new(id, case_id, label, clock_offset_ms, clock_sigma_ms,"
                             " anchor_count, method) VALUES (?,?,?,?,?,?,?)", (next_id, case, d["label"], *vals))
                conn.execute("UPDATE events SET device_id=? WHERE device_id=? AND case_id=?", (next_id, dev, case))
                next_id += 1
            conn.execute("DROP TABLE devices")
            conn.execute("ALTER TABLE devices_new RENAME TO devices")
            bad = conn.execute("PRAGMA foreign_key_check").fetchall()
            if bad:
                raise sqlite3.IntegrityError(f"migration left dangling references: {bad[:3]}")
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def insert_source(conn, *, sha256: str, file_name: str, mime: str | None, size_bytes: int,
                  registered_by: str, tech_profile: dict) -> int:
    row = conn.execute("SELECT id FROM sources WHERE sha256 = ?", (sha256,)).fetchone()
    if row:
        return row["id"]
    cur = conn.execute(
        "INSERT INTO sources(sha256, file_name, mime, size_bytes, registered_at, registered_by,"
        " tech_profile_json) VALUES (?,?,?,?,?,?,?)",
        (sha256, file_name, mime, size_bytes, utcnow_iso(), registered_by,
         json.dumps(tech_profile, sort_keys=True)),
    )
    return cur.lastrowid


def insert_source_ref(conn, ref: SourceRef) -> int:
    cur = conn.execute(
        "INSERT INTO source_refs(source_id, locator, extractor, extractor_version) VALUES (?,?,?,?)",
        (ref.source_id, ref.locator, ref.extractor, ref.extractor_version),
    )
    return cur.lastrowid


def device_id(conn, case_id: str, label: str) -> int:
    row = conn.execute("SELECT id FROM devices WHERE case_id = ? AND label = ?", (case_id, label)).fetchone()
    if row:
        return row["id"]
    # offset deliberately NULL: unknown until the skew solver has >= 2 anchors.
    return conn.execute("INSERT INTO devices(case_id, label) VALUES (?, ?)", (case_id, label)).lastrowid


def in_case(profile: dict, case_id: str) -> bool:
    """Was this source registered for this case? The same file (same SHA-256) may be evidence in
    several cases; each ingest adds its case to case_ids instead of replacing the last one."""
    return case_id in profile.get("case_ids", []) or profile.get("case_id") == case_id


def case_sources(conn, case_id: str) -> list[dict]:
    """Sources registered for this case, with their profile's relative_path."""
    out = []
    for s in conn.execute("SELECT * FROM sources ORDER BY id"):
        prof = json.loads(s["tech_profile_json"] or "{}")
        if in_case(prof, case_id):
            out.append({**dict(s), "relative_path": prof.get("relative_path", s["file_name"]), "profile": prof})
    return out


def insert_event(conn, ev: Event) -> int:
    ref_id = insert_source_ref(conn, ev.source_ref)
    dev = device_id(conn, ev.case_id, ev.device_label) if ev.device_label else None
    # parse-time snapshot: re-propagation after a review decision always restarts from here
    payload = {**ev.payload, "parsed": {"utc_lower": ev.utc_lower, "utc_upper": ev.utc_upper,
                                        "provenance_class": ev.provenance_class,
                                        "tz_declaration": ev.tz_declaration,
                                        "reading_ms": ev.payload.get("reading_ms")}}
    cur = conn.execute(
        "INSERT INTO events(case_id, raw_timestamp, tz_declaration, provenance_class, utc_lower,"
        " utc_upper, device_id, kind, actor, counterparty, payload_json, source_ref_id)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (ev.case_id, ev.raw_timestamp, ev.tz_declaration, ev.provenance_class, ev.utc_lower,
         ev.utc_upper, dev, ev.kind, ev.actor, ev.counterparty,
         json.dumps(payload, ensure_ascii=False, sort_keys=True), ref_id),
    )
    return cur.lastrowid


def store_finding(conn, f: Finding) -> int:
    if not f.source_ref_ids:
        raise UncitedFindingError(f"finding {f.rule_id!r} cites no source; refusing to store")
    with conn:  # one transaction: finding + refs land together or not at all
        fid = conn.execute(
            "INSERT INTO findings(case_id, rule_id, module, severity, title, detail, confidence,"
            " status, basis_json) VALUES (?,?,?,?,?,?,?,?,?)",
            (f.case_id, f.rule_id, f.module, f.severity, f.title, f.detail, f.confidence,
             f.status, json.dumps(f.basis, sort_keys=True)),
        ).lastrowid
        conn.executemany("INSERT INTO finding_refs(finding_id, source_ref_id) VALUES (?,?)",
                         [(fid, r) for r in f.source_ref_ids])
        conn.executemany("INSERT INTO finding_events(finding_id, event_id) VALUES (?,?)",
                         [(fid, e) for e in f.event_ids])
    return fid


def clear_case(conn, case_id: str) -> None:
    """Remove a case's derived rows so ingest is re-runnable. Sources (hashes) are kept."""
    with conn:
        conn.execute("DELETE FROM finding_events WHERE finding_id IN"
                     " (SELECT id FROM findings WHERE case_id = ?)", (case_id,))
        conn.execute("DELETE FROM finding_refs WHERE finding_id IN"
                     " (SELECT id FROM findings WHERE case_id = ?)", (case_id,))
        conn.execute("DELETE FROM findings WHERE case_id = ?", (case_id,))
        case_events = "(SELECT id FROM events WHERE case_id = ?)"
        conn.execute(f"DELETE FROM anchors WHERE event_a IN {case_events}"
                     f" OR event_b IN {case_events}", (case_id, case_id))
        conn.execute(f"DELETE FROM transforms WHERE event_id IN {case_events}", (case_id,))
        conn.execute(f"DELETE FROM edges WHERE event_id IN {case_events}", (case_id,))
        ref_ids = [r[0] for r in conn.execute(
            "SELECT source_ref_id FROM events WHERE case_id = ?", (case_id,))]
        conn.execute("DELETE FROM events WHERE case_id = ?", (case_id,))
        conn.executemany("DELETE FROM source_refs WHERE id = ?", [(r,) for r in ref_ids])
        conn.execute("DELETE FROM devices WHERE id NOT IN"
                     " (SELECT DISTINCT device_id FROM events WHERE device_id IS NOT NULL)")
