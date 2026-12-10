-- Samay-Rekha schema. Column set follows the build brief exactly; this file only adds
-- types, keys and CHECK constraints. Foreign keys are switched on per connection in store.py.

CREATE TABLE IF NOT EXISTS sources(
  id                INTEGER PRIMARY KEY,
  sha256            TEXT    NOT NULL UNIQUE CHECK (length(sha256) = 64),
  file_name         TEXT    NOT NULL,
  mime              TEXT,
  size_bytes        INTEGER NOT NULL,
  registered_at     TEXT    NOT NULL,
  registered_by     TEXT    NOT NULL,
  tech_profile_json TEXT
);

CREATE TABLE IF NOT EXISTS source_refs(
  id                INTEGER PRIMARY KEY,
  source_id         INTEGER NOT NULL REFERENCES sources(id),
  locator           TEXT    NOT NULL,   -- "row:1423" | "page:7,bbox:[..]" | "bytes:3391-3450"
  extractor         TEXT    NOT NULL,
  extractor_version TEXT    NOT NULL
);

-- One row per device per case: every case has its own "handset", whose clock is solved from that
-- case's anchors only. (Before this, label alone was unique and cases overwrote each other.)
CREATE TABLE IF NOT EXISTS devices(
  id              INTEGER PRIMARY KEY,
  case_id         TEXT NOT NULL,
  label           TEXT NOT NULL,
  clock_offset_ms INTEGER,               -- NULL = unknown (never silently 0)
  clock_sigma_ms  INTEGER,
  anchor_count    INTEGER NOT NULL DEFAULT 0,
  method          TEXT,
  UNIQUE(case_id, label)
);

CREATE TABLE IF NOT EXISTS events(
  id               INTEGER PRIMARY KEY,
  case_id          TEXT    NOT NULL,
  raw_timestamp    TEXT    NOT NULL,     -- exactly as it appeared in the file
  tz_declaration   TEXT,                 -- what the file claimed, or NULL
  provenance_class TEXT    NOT NULL CHECK (provenance_class IN
                     ('UTC_EXPLICIT','OFFSET_EXPLICIT','TZ_INFERRED','NAIVE_ASSUMED_IST','UNKNOWN')),
  utc_lower        INTEGER NOT NULL,
  utc_upper        INTEGER NOT NULL,
  device_id        INTEGER REFERENCES devices(id),
  kind             TEXT    NOT NULL CHECK (kind IN
                     ('MESSAGE','CALL','PHOTO','TXN','SMS','FILE_MTIME','DVR_MOTION','SEIZURE')),
  actor            TEXT,
  counterparty     TEXT,
  payload_json     TEXT,
  source_ref_id    INTEGER NOT NULL REFERENCES source_refs(id),
  CHECK (utc_lower <= utc_upper)
);
CREATE INDEX IF NOT EXISTS ix_events_case_time ON events(case_id, utc_lower);

CREATE TABLE IF NOT EXISTS findings(
  id         INTEGER PRIMARY KEY,
  case_id    TEXT NOT NULL,
  rule_id    TEXT NOT NULL,
  module     TEXT NOT NULL,
  severity   TEXT,
  title      TEXT NOT NULL,
  detail     TEXT,
  confidence REAL,
  status     TEXT NOT NULL CHECK (status IN ('HIGH','REVIEW','INSUFFICIENT_DATA','CONFLICT')),
  basis_json TEXT
);
CREATE TABLE IF NOT EXISTS finding_refs(
  finding_id    INTEGER NOT NULL REFERENCES findings(id),
  source_ref_id INTEGER NOT NULL REFERENCES source_refs(id),
  PRIMARY KEY (finding_id, source_ref_id)
);
CREATE TABLE IF NOT EXISTS finding_events(
  finding_id INTEGER NOT NULL REFERENCES findings(id),
  event_id   INTEGER NOT NULL REFERENCES events(id),
  PRIMARY KEY (finding_id, event_id)
);

CREATE TABLE IF NOT EXISTS anchors(
  id            INTEGER PRIMARY KEY,
  event_a       INTEGER NOT NULL REFERENCES events(id),
  event_b       INTEGER NOT NULL REFERENCES events(id),
  match_rule    TEXT    NOT NULL,
  residual_ms   INTEGER,
  used_in_solve INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS entities(
  id           INTEGER PRIMARY KEY,
  kind         TEXT NOT NULL CHECK (kind IN ('ACCOUNT','PHONE','IMEI','PERSON')),
  value        TEXT NOT NULL,
  canonical_id INTEGER REFERENCES entities(id)
);
CREATE TABLE IF NOT EXISTS edges(
  id         INTEGER PRIMARY KEY,
  kind       TEXT    NOT NULL,
  src_entity INTEGER NOT NULL REFERENCES entities(id),
  dst_entity INTEGER NOT NULL REFERENCES entities(id),
  event_id   INTEGER NOT NULL REFERENCES events(id),
  weight     REAL
);

CREATE TABLE IF NOT EXISTS transforms(
  id       INTEGER PRIMARY KEY,
  event_id INTEGER NOT NULL REFERENCES events(id),
  op       TEXT NOT NULL,
  before   TEXT,
  after    TEXT,
  reason   TEXT,
  ts       TEXT NOT NULL,
  actor    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reviews(
  id          INTEGER PRIMARY KEY,
  target_type TEXT NOT NULL,
  target_id   INTEGER NOT NULL,
  reviewer    TEXT NOT NULL,
  action      TEXT NOT NULL,
  reason      TEXT,
  ts          TEXT NOT NULL,
  prev_hash   TEXT NOT NULL,
  entry_hash  TEXT NOT NULL              -- entry_hash = H(prev_hash || row)
);
