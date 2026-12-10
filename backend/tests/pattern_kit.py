"""Build small synthetic cases for the pattern rules: events at given local (IST) times."""
from datetime import datetime, timedelta, timezone

from samay.db import store
from samay.model import Event, SourceRef

IST = timezone(timedelta(hours=5, minutes=30))
C = "P"


class Kit:
    def __init__(self, case=C):
        self.conn = store.connect(":memory:")
        self.case = case
        self.sources = {}
        self.rows = {}

    def source(self, name):
        if name not in self.sources:
            self.sources[name] = store.insert_source(self.conn, sha256=f"{name}-{self.case}".ljust(64, "0")[:64],
                                                     file_name=name, mime="text/plain", size_bytes=1,
                                                     registered_by="t", tech_profile={"path": name, "case_id": self.case})
        return self.sources[name]

    def add(self, kind, when, actor=None, other=None, file="log.csv", device="handset", width_s=60, **payload):
        """`when` is 'YYYY-MM-DD HH:MM' local time; the event is [when, when + width_s]."""
        t = datetime.strptime(when, "%Y-%m-%d %H:%M").replace(tzinfo=IST)
        lo = int(t.timestamp() * 1000)
        self.rows[file] = self.rows.get(file, 0) + 1
        ev = Event(case_id=self.case, raw_timestamp=when, tz_declaration="+05:30", provenance_class="OFFSET_EXPLICIT",
                   utc_lower=lo, utc_upper=lo + width_s * 1000, kind=kind,
                   source_ref=SourceRef(self.source(file), f"row:{self.rows[file]}", "test", "1"),
                   device_label=device, actor=actor, counterparty=other, payload=payload)
        with self.conn:
            return store.insert_event(self.conn, ev)

    def run(self, only=None):
        from samay.patterns import run
        out = run.run(self.conn, self.case)
        assert not out["errors"], out["errors"]
        return [dict(f) for f in self.conn.execute(
            "SELECT * FROM findings WHERE module='patterns'" + (" AND rule_id=?" if only else "") + " ORDER BY id",
            (only,) if only else ())]

    def cited(self, finding_id):
        return {(r[0], r[1]) for r in self.conn.execute(
            """SELECT s.file_name, r.locator FROM finding_refs fr JOIN source_refs r ON r.id=fr.source_ref_id
               JOIN sources s ON s.id=r.source_id WHERE fr.finding_id=?""", (finding_id,))}
