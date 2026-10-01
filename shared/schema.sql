-- Chicago Vehicle Atlas — shared SQLite schema (schema version 1).
-- Applied identically by server/db.ts (node:sqlite) and ingestion/db.py (python sqlite3).
-- Privacy: this file defines exactly one place where sensitive source identity may live
-- (events.source_row_key, event_case_keys.case_key). Neither is ever serialized publicly.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_meta (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

INSERT OR IGNORE INTO schema_meta (key, value) VALUES ('schema_version', '1');

-- Source registry. Status is NOT stored: it is derived at read time from import_runs
-- so that a crashed collector can never leave a permanently "importing" source.
CREATE TABLE IF NOT EXISTS sources (
  id                    TEXT PRIMARY KEY,
  name                  TEXT NOT NULL,
  url                   TEXT,
  coverage              TEXT NOT NULL DEFAULT '',
  -- Operational observation TTL in seconds; NULL means freshness is not applicable
  -- (historical incident archives have no "still held / still missing" semantics).
  freshness_ttl_seconds INTEGER
);

-- Seeded once: INSERT OR IGNORE never rewrites an existing row, so an edit here reaches new
-- databases only; a live database keeps the text it was first seeded with.
INSERT OR IGNORE INTO sources (id, name, url, coverage, freshness_ttl_seconds) VALUES
  ('chicago-crimes',
   'Chicago crime reports (Crimes — 2001 to Present)',
   'https://data.cityofchicago.org/Public-Safety/Crimes-2001-to-Present/ijzp-q8t2',
   'Official reported motor vehicle theft incidents, block-level geography. The publisher describes a daily refresh that withholds the most recent seven days; this copy is only as current as its last load. Preliminary reports; the category can include attempts. City of Chicago only, not surrounding suburbs.',
   NULL),
  ('cpd-find-my-car',
   'Chicago Police Find My Car vehicle search',
   'https://publicsearch2.chicagopolice.org/FindMyCar/Vehicle/Search',
   'Operational tow / stolen-vehicle search results collected in bounded page budgets. Offset pagination shifts during collection, retention is unverified, and almost only tows carry a tow date, so the other record types are usually undated. Never a complete historical tow archive.',
   172800);

-- One row per distinct source record. Source rows are preserved; cross-source links
-- never delete a row.
CREATE TABLE IF NOT EXISTS events (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  -- Opaque public identifier: salted hash, safe to publish, never decodes to source identity.
  public_id        TEXT NOT NULL UNIQUE,
  source_id        TEXT NOT NULL REFERENCES sources(id),
  -- PRIVATE. Deterministic within-source identity (may be a hash of sensitive fields).
  source_row_key   TEXT NOT NULL,
  record_type      TEXT NOT NULL,
  -- Chicago local event time: 'YYYY-MM-DD' or 'YYYY-MM-DDTHH:MM:SS'. NULL when unknown.
  -- An import timestamp is never written here.
  occurred_at      TEXT,
  occurred_date    TEXT,
  -- Public hundred-block text, e.g. '022XX N NATCHEZ AVE'. Never a precise street number,
  -- never a pound / storage address.
  block            TEXT,
  -- Canonical join key for block centroids (normalized directionals and street suffixes).
  block_key        TEXT,
  latitude         REAL,
  longitude        REAL,
  location_method  TEXT NOT NULL DEFAULT 'unmapped'
                   CHECK (location_method IN ('source', 'block-centroid', 'unmapped')),
  description      TEXT,
  vehicle_make     TEXT,
  vehicle_year     INTEGER,
  first_seen_at    TEXT NOT NULL,
  last_seen_at     TEXT NOT NULL,
  UNIQUE (source_id, source_row_key)
);

CREATE INDEX IF NOT EXISTS idx_events_source       ON events (source_id);
CREATE INDEX IF NOT EXISTS idx_events_type_date    ON events (record_type, occurred_date);
CREATE INDEX IF NOT EXISTS idx_events_date         ON events (occurred_date);
CREATE INDEX IF NOT EXISTS idx_events_block_key    ON events (block_key);
CREATE INDEX IF NOT EXISTS idx_events_mapped       ON events (latitude, longitude);
CREATE INDEX IF NOT EXISTS idx_events_last_seen    ON events (source_id, last_seen_at);

-- PRIVATE cross-source matching material (normalized RD / case number).
-- Kept out of `events` so that no public projection can accidentally select it.
CREATE TABLE IF NOT EXISTS event_case_keys (
  event_id INTEGER PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
  case_key TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_event_case_keys_key ON event_case_keys (case_key);

-- Block centroids derived locally from official crime coordinates only.
-- No bulk external geocoding.
CREATE TABLE IF NOT EXISTS block_centroids (
  block_key    TEXT PRIMARY KEY,
  block        TEXT NOT NULL,
  latitude     REAL NOT NULL,
  longitude    REAL NOT NULL,
  sample_count INTEGER NOT NULL,
  updated_at   TEXT NOT NULL
);

-- Import run ledger. One row per attempt; replay parameters and cursors stay private.
CREATE TABLE IF NOT EXISTS import_runs (
  id               TEXT PRIMARY KEY,
  source_id        TEXT NOT NULL REFERENCES sources(id),
  status           TEXT NOT NULL
                   CHECK (status IN ('running', 'partial', 'complete', 'failed', 'unavailable')),
  started_at       TEXT NOT NULL,
  heartbeat_at     TEXT NOT NULL,
  finished_at      TEXT,
  requested_from   TEXT,
  requested_to     TEXT,
  page_budget      INTEGER,
  pages_committed  INTEGER NOT NULL DEFAULT 0,
  rows_seen        INTEGER NOT NULL DEFAULT 0,
  rows_written     INTEGER NOT NULL DEFAULT 0,
  -- Safe short code only. Collection runs: budget_reached, schema_changed, access_denied,
  -- interrupted, request_failed, source_fault, no_results, traversal_complete. Targeted re-read
  -- runs also write dates_unverified; those runs are never published as runs.
  reason           TEXT,
  schema_version   TEXT NOT NULL DEFAULT '1',
  -- PRIVATE replay material (JSON): query signature and pagination cursor. The API derives
  -- aggregates from a few cursor values (frontier date, dated stage, unreadable pages, re-read
  -- dates) and publishes none raw.
  query_signature  TEXT NOT NULL,
  cursor           TEXT
);

CREATE INDEX IF NOT EXISTS idx_import_runs_source ON import_runs (source_id, started_at DESC);
