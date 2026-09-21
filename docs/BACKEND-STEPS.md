# Backend and ingestion — implementation notes

Milestone 2 (data layer) plus the milestone 3 API surface. Written 2026-09-20.

**Nothing in this session was executed.** No tests were run, no CLI was invoked, no network
request was made, no commit or push happened: the run was restricted to file reads and writes.
Every verification step below is listed as NOT RUN and is for the coordinator to execute.

Ownership for this session: `server/`, `shared/`, `ingestion/`, `tests/`, this file.
`package.json`, `.env.example`, `docs/PROGRESS.md` and the frontend were left untouched to
avoid conflicting with the concurrent frontend process.

## Files delivered

| Path | Purpose |
|---|---|
| `shared/schema.sql` | Single schema applied by both runtimes (version `1`) |
| `server/config.ts` | Env configuration, defaults, paths |
| `server/db.ts` | node:sqlite open, WAL/busy timeout, schema apply, read snapshots |
| `server/catalog.ts` | Verified record-type labels and standing warning texts |
| `server/validate.ts` | Strict query validation (types/dates/q/source/view/paging/map) |
| `server/query.ts` | Filter SQL, suppression rule, totals, monthly, events, map |
| `server/meta.ts` | Source coverage, run projection, status derivation, warnings |
| `server/app.ts` | Express routes, sanitized errors, dist serving |
| `server/index.ts` | Process entry point |
| `ingestion/normalize.py` | Hundred blocks, block keys, dates, coordinates, identities |
| `ingestion/db.py` | Connection, upserts, run ledger, checkpoints |
| `ingestion/http_client.py` | Polite sequential client, bounded retries, halt conditions |
| `ingestion/crimes.py` | Official theft keyset ingestion |
| `ingestion/cpd.py` | Find My Car parser and bounded crawler |
| `ingestion/geocode.py` | Local block centroids and assignment |
| `ingestion/cli.py` | `python3 -m ingestion.cli` commands |
| `tests/server/*.test.ts` | Vitest API suites (helpers, api, analytics, map, privacy) |
| `tests/test_*.py` | Python unittest suites |

No third-party Python dependency is used, so `ingestion/requirements.txt` was not created.

## Schema

`shared/schema.sql`, schema version `1`, applied idempotently by `server/db.ts` and
`ingestion/db.py`. Both runtimes set `journal_mode=WAL`, a busy timeout (5 s server, 10 s
collector), `foreign_keys=ON` and `synchronous=NORMAL`, so the API keeps reading while a
collection run commits pages.

- `schema_meta` — `schema_version`, and `public_id_salt`, a per-database random salt created
  on first open by whichever runtime gets there first.
- `sources` — id, name, url, coverage text, `freshness_ttl_seconds`. Seeded with
  `chicago-crimes` (TTL null) and `cpd-find-my-car` (TTL 172800 s). **Status is not stored**;
  it is derived from the run ledger at read time so a crashed collector cannot leave a source
  permanently "importing".
- `events` — one row per distinct source record. Public columns: `public_id`, `record_type`,
  `occurred_at`/`occurred_date`, `block`, `latitude`, `longitude`, `location_method`,
  `description`, `vehicle_make`, `vehicle_year`, `first_seen_at`, `last_seen_at`.
  **Private columns:** `source_row_key` (deterministic identity hash) and `block_key`
  (internal join key). Unique on `(source_id, source_row_key)`.
- `event_case_keys` — private normalized RD/case number, kept in a separate table so no
  public projection can select it by accident.
- `block_centroids` — locally derived block positions (official crime coordinates only).
- `import_runs` — id, status, `started_at`, `heartbeat_at`, `finished_at`, requested bounds,
  page budget, pages/rows counters, safe `reason` code, and the **private** `query_signature`
  and `cursor` used for replay.

Privacy boundary: VIN, plate, RD/inventory numbers and precise addresses are never stored as
readable columns. They enter only the salted identity hash and the private case key. Pound
locations are parsed and discarded.

### Stable identities

- Official crime rows: `source_row_key` = the dataset row `id`.
- Find My Car rows: `source_row_key` = SHA-256 over `(record type, RD number, inventory
  number, VIN, plate, plate state, tow date)`; when a row carries none of RD/inventory/VIN/
  plate, occurrence, make, year and colours are folded in as well.
  **Collision limit:** two genuinely different vehicles whose every identity field is blank
  or identical collapse into one record; conversely a corrected identity field produces a new
  row. There is no verified unique id in the source to avoid this.
- `public_id` = first 24 hex chars of `sha256(salt | source_id | source_row_key)`. Stable for
  a given database, and not brute-forceable back to a VIN from published output.

## API

Implements `docs/API.md`: `/api/health`, `/api/meta`, `/api/summary`, `/api/events`,
`/api/map`. Notes on behaviour worth re-reading during review:

- **Validation.** Every filter is validated before use and every value is bound as a SQL
  parameter. Repeated parameters, unknown `view`, unknown `source`, malformed or non-calendar
  dates (including 2025-02-29), inverted bounds, `limit > 100`, negative/`NaN` paging and
  `cell` outside 0.002–0.05 all return 400 with a sanitized message.
- **Types.** `types` omitted = all; `types=` = explicitly none (zero results everywhere);
  unknown short codes are accepted and preserved, labelled `confidence: "unknown"`.
- **Dates.** Both bounds inclusive. Undated records are excluded whenever a bound is present,
  counted in totals otherwise, and reported separately as `undated`. Monthly buckets are
  zero-filled across the selected or observed bounds, capped to 2001-01 through the current
  Chicago month, and empty when no range exists.
- **Analytics suppression.** Expressed once in `server/query.ts` (`SUPPRESSED_SQL`) and reused
  by totals, byType, monthly, events, points and cells, so the views cannot drift. Only
  `cpd-find-my-car` + `STLVEH` + nonempty exact normalized case-key match against a loaded
  `chicago-crimes` row is suppressed, and the rule is applied **before** user filters.
  Evaluated live, so adding, correcting or deleting either side relinks with no recompute
  step. `view=records` retains everything and labels matched rows `matched_crime_case`.
- **Map.** Points capped at 3000 with `truncated` and the full mapped `total`; the heatmap
  grid aggregates every matching mapped row (`FLOOR` is emulated so negative longitudes floor
  downwards on SQLite builds without math functions). Cell counts sum to the mapped total.
- **Coverage.** Source status is derived from the latest run; a `running` run whose heartbeat
  is older than `RUN_STALE_SECONDS` is reported as `partial`/`interrupted`. `lastCompletedAt`
  survives a later failed run. Freshness is evaluated per request, so observations expire on
  the clock without any collector run. Historical crime rows are `not_applicable`.
- **Snapshots.** Each request runs inside one deferred read transaction so totals, rows and
  cells agree even during ingestion.

### Configuration

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_PATH` | `data/vehicles.sqlite` | Resolved against the project root |
| `HOST` | `127.0.0.1` | Bind address |
| `PORT` | `3001` | API port |
| `CPD_FRESHNESS_TTL_SECONDS` | unset (uses the stored 172800) | Read-time TTL override |
| `RUN_STALE_SECONDS` | `900` | Heartbeat age after which a run reads as interrupted |
| `SQLITE_BUSY_TIMEOUT_MS` | `5000` | Lock wait |
| `SOCRATA_APP_TOKEN` | unset | Optional, ingestion only |

The first three already exist in `.env.example`; the coordinator may want to add the rest.

### package.json (owned by the frontend process — NOT edited here)

The API needs `express` and `dotenv` at runtime, `tsx` and `vitest` in dev, `@types/node`
≥ 22.13 and `@types/express`, `"type": "module"`, and scripts along the lines of:

```json
"dev:api": "tsx watch server/index.ts",
"start": "tsx server/index.ts",
"test": "vitest run"
```

`server/index.ts` serves `dist/` when it exists, so `npm run build && npm start` yields the
API plus the built UI on one port.

## Ingestion CLI

```
python3 -m ingestion.cli --help
python3 -m ingestion.cli init-db [--db data/vehicles.sqlite]
python3 -m ingestion.cli status
python3 -m ingestion.cli geocode
python3 -m ingestion.cli crimes [--since YYYY-MM-DD] [--until YYYY-MM-DD]
        [--page-size 5000] [--max-pages 10 | --all-pages] [--refresh] [--reset]
        [--geocode] [--delay 2.0] [--timeout 60] [--retries 4]
python3 -m ingestion.cli cpd [--max-pages 10 | --all-pages] [--type STLVEH]
        [--refresh] [--reset] [--geocode] [--delay 2.0] [--timeout 60] [--retries 4]
```

- `crimes` defaults to the last five years through today's Chicago date, keyset paginates on
  the numeric row id at 5000 rows per request, and commits each page with its checkpoint in
  one transaction. Five years needs roughly 22 pages, so a full load requires `--all-pages`
  (or a larger `--max-pages`). Pass `--since`/`--until` explicitly for live runs: the default
  upper bound moves with the calendar day, and a run resumed under a different bound is
  refused rather than silently rescoped.
- `cpd` defaults to a 10-page budget (200 rows). `--all-pages` prints an explicit warning; at
  20 rows/page and a 2 s delay a blank-search traversal is a multi-day job and must be an
  operator decision, not a side effect.
- Resume is automatic and looks at the **latest run only**: if it is `running`, `partial`,
  `failed` or `unavailable` with the same query signature and schema version, it is continued
  and its last committed page is **replayed** (crime keyset resumes from the previous cursor;
  CPD re-fetches the committed page because offsets shift). Upserts are idempotent, so replay
  cannot double count. A completed run is never reopened, and an older partial behind it is
  never resurrected. Resuming with different settings raises `ResumeMismatch` and tells the
  operator to use `--refresh`.
- One collector per (database, source): an advisory lock is taken before run recovery. A
  second collector exits with code 6 instead of relabelling the live run as crashed.
- `--refresh` starts a new run from the beginning; `--reset` additionally deletes that
  source's rows first (correction re-import). A partial run never expires unseen rows.
- One `Ctrl-C` finishes the current page, records `partial`/`interrupted` and exits 130; a
  second interrupt exits immediately.
- One `SIGTERM` behaves like one `Ctrl-C`.
- Exit codes: 0 ok, 2 resume/schema problem, 3 parse failure, 4 access denied, 5 request
  failure, 6 another collector holds the lock, 130 interrupted.

Suggested first bounded runs for the coordinator (network required):

```
python3 -m ingestion.cli crimes --since 2021-09-20 --max-pages 2      # small probe
python3 -m ingestion.cli crimes --since 2021-09-20 --all-pages --geocode
python3 -m ingestion.cli cpd --max-pages 5 --geocode
python3 -m ingestion.cli status
```

## Verification — ALL NOT RUN

| Check | Command | Result |
|---|---|---|
| Python unit tests | `python3 -m unittest discover -s tests -t . -v` | NOT RUN |
| Vitest API tests | `npx vitest run tests/server` | NOT RUN (needs `npm install`) |
| CLI help | `python3 -m ingestion.cli --help` | NOT RUN |
| Schema creation | `python3 -m ingestion.cli init-db --db data/vehicles.sqlite` | NOT RUN |
| API on empty DB | `npx tsx server/index.ts` then `curl localhost:3001/api/meta` | NOT RUN |
| Typecheck | `npx tsc --noEmit` (needs the frontend tsconfig) | NOT RUN |

Test coverage written (synthetic fixtures only — invented VIN/plate/case/street values):

- `tests/test_normalize.py` — hundred-block reduction of precise addresses, canonical block
  keys, conservative case-key normalization, leap days, unparseable dates failing loudly,
  coordinate bounding box, deterministic identities, salt-dependent public ids.
- `tests/test_cpd_parser.py` — verified column/class structure, Total Count badge, next link,
  blank tow dates, unknown record codes, missing table, renamed column, renamed class,
  truncated row, pound address never stored, identity collision behaviour.
- `tests/test_cpd_import.py` — two-page traversal, checkpoint/budget/resume replay, no
  duplicates, undated rows preserved, schema change and access refusal statuses, "total count
  with no rows" treated as failure, type filter carried on every request, interruption.
- `tests/test_ingest_runs.py` — empty schema with no demo rows, idempotent upserts, case-key
  unlinking on correction, centroid preservation across re-import, keyset URL encoding,
  budget/partial/complete statuses, crash before commit, schema change without advancing the
  checkpoint, resume mismatch, refresh, reset, attempt descriptions, invalid coordinates.
- `tests/test_geocode.py` — centroid averaging, block-centroid labelling, unmatched blocks
  staying unmapped, official coordinates never overwritten, repeatability.
- `tests/test_http_client.py` — user agent, 401/403 halt, CAPTCHA halt, 429/5xx bounded retry
  with jitter, no retry on 404, delay spacing.
- `tests/server/api.test.ts` — empty database honesty, type/date/source/q filters, `types=`
  none, leap-day acceptance and 2025-02-29 rejection, inverted bounds, monthly zero-fill,
  undated handling, SQL-injection attempts rejected with the table intact, paging caps and
  ordering, location-method labels.
- `tests/server/analytics.test.ts` — suppression before filters, records-view retention and
  labelling, blank/non-matching cases, tows never suppressed, multiple vehicles per case,
  live relink after a correction, run-derived source status, abandoned run reported as
  interrupted, per-source raw vs analytics counts, TTL expiry at read time.
- `tests/server/map.test.ts` — 3000-point cap with full total, heatmap over all 3001 rows,
  cell sizes and centres, negative-longitude flooring, unmapped rows excluded.
- `tests/server/privacy.test.ts` — no private identifier on any endpoint, exact public event
  field list, opaque ids, hundred-block-only geography, sanitized errors, run projection
  without replay material.

## Limitations

- Tests and CLI are unexecuted; expect to fix small issues on the first run.
- Find My Car identity is derived, not verified unique (see collision limit above).
- Offset pagination cannot produce a consistent snapshot. Resume replays the boundary page,
  but rows that shift across a page boundary between requests can still be missed; the API
  always carries the offset-pagination warning and never claims archive completeness.
- CPD rows are mapped only where the hundred block exactly matches a block centroid derived
  from official crime coordinates. Blocks with no official theft history stay unmapped, and
  `mapped`/`unmapped` counts are reported per source. No Nominatim, no fuzzy matching.
- Occurrence text without an identifiable house number yields no public block at all, so such
  records are unmapped and unsearchable by block.
- `--reset` deletes a source's rows, including any block centroids assigned to them; re-run
  `geocode` afterwards.
- Crime `id` values are assumed numeric and ascending for keyset paging; if that ever fails
  the run stops on a parse error rather than skipping rows.
- Suppression is evaluated on every query. On large databases the `event_case_keys` join may
  need a materialized link table; the index is in place but this has not been benchmarked.

---

# Integration fix pass (session 2)

Written 2026-09-20, after the coordinator ran 66 Python tests, built the app and imported the
full 2001–2026 history (447,609 rows, 90 pages). **Nothing in this session was executed
either**: Read/Write/Edit only, no shell, no git, no network, no database write. Every check
below is WRITTEN, NOT RUN.

Ownership this session: `server/`, `ingestion/`, `tests/`, this file. `src/`, `vite.config.ts`
and `package.json` belong to the frontend process and were not touched. The live database and
everything under `data/` were left alone.

## What changed

| # | Item | Files |
|---|---|---|
| 1 | `loadConfig` reads the injected env, exact integer syntax, bounded ranges, trimming | `server/config.ts` |
| 2 | `latestRun.reason` short-code allowlist at the public boundary | `server/catalog.ts`, `server/meta.ts` |
| 3 | `normalize_case_key` = `strip().upper()` only | `ingestion/normalize.py` |
| 4 | Ten-block masks, ambiguous ranges, shared block-key reduction | `ingestion/normalize.py` |
| 5 | `socket.timeout` / transient read failures, bounded `Retry-After` | `ingestion/http_client.py` |
| 6 | Resume the latest run only, keep the cursor after a failure, schema check | `ingestion/db.py` |
| 7 | Per-database/source advisory lock before run recovery | `ingestion/locks.py`, `ingestion/cli.py` |
| 8 | Strictly advancing keyset guard, bounded CLI values, bounded date defaults | `ingestion/crimes.py`, `ingestion/cli.py` |
| 9 | Atomic centroid rebuild + invalidation + assignment | `ingestion/geocode.py` |
| 10 | SIGTERM handled like SIGINT, lock exit code, no stack traces for transient errors | `ingestion/cli.py` |

Detail worth knowing before the next run:

1. **Config.** `intFromEnv` took its value from the ambient `process.env` while `loadConfig`
   accepted an injected env, so `loadConfig({PORT:'4321'})` really did return 3001. It now
   reads only the supplied env, requires exact decimal integer syntax (`12abc` and `1e4` are
   errors, not 12 and 1), trims surrounding whitespace and enforces bounds: port 1–65535, TTL
   0–31536000 s, run-stale 1–2592000 s, busy timeout 0–600000 ms.
2. **Run reason.** `publicRunReason()` in `server/catalog.ts` allowlists `budget_reached`,
   `schema_changed`, `access_denied`, `interrupted`, `request_failed`, `traversal_complete`.
   Anything else — including stored free text or an error string a future collector might
   write — is published as `null`. The reviewer's `server.close()` idle-connection finding in
   `data/research/server-review.json` (item 4) was **not** applied: modern Node already closes
   idle connections on `close()`.
3. **Case keys.** The contract permits case folding plus surrounding trim, nothing else.
   `squash()` was collapsing internal whitespace, which would merge two case numbers the
   sources keep apart. Suppression is unaffected for the loaded data (no internal whitespace
   was observed) but the rule is now the documented one.
4. **Hundred blocks.** The published dataset uses a one-X ten-block mask (`0000X W 108TH PL`)
   as well as the two-X hundred block. Both now reduce to the canonical hundred block by
   substituting the redacted digits with zero: `0000X` → `000XX`, `0123X` → `012XX`, and
   `001XX` is unchanged. Masks of three or more X span several hundred blocks and return
   `None`. Cross-hundred house-number ranges (`2205-2399`) are rejected as ambiguous; same-
   block ranges (`2205-09`, `815-17`) still reduce. `block_key` uses the same reduction, so a
   ten-block mask and its hundred block share one centroid. No exact street number is ever
   emitted. **This changes stored values: the previously-null block labels only appear after a
   full re-import.**
5. **HTTP.** On Python 3.9 `socket.timeout` is an `OSError`, not a `TimeoutError`, so the live
   CPD read timeout escaped the retry loop entirely. The client now retries `socket.timeout`,
   `TimeoutError`, `ConnectionError`, `IncompleteRead`, `BadStatusLine`/`RemoteDisconnected`
   and `ResponseNotReady` within the same bounded attempt budget. A plain integer `Retry-After`
   on 429/503 is honoured up to 120 s; an HTTP-date, a negative or a malformed value falls back
   to exponential backoff. 401/403 and challenge pages still halt on the first response.
   `DEFAULT_TIMEOUT` is now 60 s (the CLI default follows it) because slow legitimate queries
   were being read as failures.
6. **Resume.** `find_resumable_run` inspects the latest run only and treats `running`,
   `partial`, `failed` and `unavailable` as resumable. A network failure therefore continues
   from the durable cursor instead of restarting the scope, and an old partial can no longer
   resurface behind a newer completed refresh. A run whose recorded `schema_version` differs
   starts fresh rather than replaying a cursor written by unknown code. A signature mismatch
   still raises `ResumeMismatch` — scope changes stay explicit.
7. **Locking.** `ingestion/locks.py` takes an exclusive non-blocking `fcntl.flock` per
   (database, source) before `recover_abandoned_runs`, so a second collector can no longer
   relabel a live run as crashed and advance the same cursor. A second collector is refused
   with exit code 6; no process is ever signalled or killed. Without `fcntl` the collector
   refuses to run rather than proceeding unlocked. Lock files sit beside the database in the
   ignored `data/` directory as `.vehicles.sqlite.<source>.lock`. `geocode` serializes on its
   own lock, always acquired after a source lock, and should be run once after imports finish.
8. **Keyset + argument bounds.** Row ids must be plain numerics, strictly increasing within a
   page and strictly beyond the cursor; a repeated, reordered or malformed page raises a
   sanitized `ParseError` **before** `commit_page`, so the checkpoint never advances and
   `--all-pages` cannot spin. CLI values are validated: delay 0–3600 (finite), timeout
   0.1–600, retries 1–10, page budget 1–1000000, page size 1–50000. Dates must be real
   calendar days with year 1900–2999, so `0000-01-01` and `9999-12-31` are rejected. `--until`
   now defaults to today's Chicago calendar date instead of no upper bound, so every run has a
   fixed recorded scope; because that default moves daily, a resumed run started under a
   different bound fails as a resume mismatch rather than silently widening. Live commands
   should keep passing `--since`/`--until` explicitly. Help text updated.
9. **Geocoding.** `geocode()` rebuilds centroids, clears `block-centroid` positions whose block
   no longer has a centroid, and reassigns — all in one transaction, so no reader sees a mixed
   generation. A removed or corrected supporting crime row therefore unmaps the points that
   leaned on it instead of leaving a stale dot. `source` coordinates are never cleared or
   overwritten; unmatched blocks stay unmapped. The summary gains `records_invalidated`.
10. **Process behaviour.** SIGTERM is handled exactly like SIGINT: finish the current page,
    record `partial`/`interrupted`, exit 130. Anticipated transient failures print one
    sanitized line, never a stack trace, and the run row keeps its safe short code.

## Verification — ALL WRITTEN, NOT RUN

| Check | Command | Result |
|---|---|---|
| Python unit tests | `python3 -m unittest discover -s tests -t . -v` | NOT RUN |
| Vitest server tests | `npx vitest run tests/server` | NOT RUN |
| CLI help | `python3 -m ingestion.cli crimes --help` | NOT RUN |
| Typecheck | `npx tsc --noEmit` | NOT RUN |

Tests added or changed this session (synthetic fixtures only):

- `tests/server/config.test.ts` (new) — injected env honoured, `PORT=4321` /
  `CPD_FRESHNESS_TTL_SECONDS=3600`, whitespace trimming, blank treated as unset, `12abc` /
  `1e4` / `3.5` / `0x10` rejected, port range, non-finite and out-of-range values, plus the
  reason allowlist as a unit and end to end on `/api/meta` (free text → `null`, no URL or
  fabricated VIN in the response body).
- `tests/test_normalize.py` — `0000X`/`0123X`/`0100X` ten-block reduction, `001XX` unchanged,
  three-X masks rejected, `2205-2399` and `815-1200` rejected, `2205-09`/`815-17` accepted, no
  exact street number in output, ten-block and hundred-block sharing one `block_key`, and
  case-key internal whitespace now preserved (the old test asserted the squashing behaviour).
- `tests/test_http_client.py` — `socket.timeout` retried then succeeding, retry exhaustion as
  `RequestFailed`, `TimeoutError`, `IncompleteRead`/`RemoteDisconnected`/`ConnectionResetError`,
  failure message free of URL and source text, `Retry-After` honoured for 429 and 503, capped
  at 120 s, malformed values falling back to backoff, ignored on 403.
- `tests/test_ingest_runs.py` — failed run resuming its own cursor (two requests, not a full
  restart), older partial not resurfacing behind a newer complete run, schema-version mismatch
  starting fresh, repeated page failing without advancing, non-increasing ids halting, malformed
  ids halting with a sanitized message. The old "a failed run is not resumable" expectation was
  the bug and has been rewritten.
- `tests/test_geocode.py` — deleting the supporting crime unmaps the derived point, correcting
  it onto another block unmaps the old one, authoritative `source` coordinates untouched.
- `tests/test_locks.py` (new) — contention refused, release on normal and exceptional exit,
  different sources and different databases not blocking, lock file beside the database,
  message naming the source but not the path.
- `tests/test_cli.py` (new) — date syntax, impossible calendar dates, year 0000 and overflow
  years, Chicago default `--until` differing from the UTC date, bounded delay/timeout/retries/
  page budget/page size including `inf` and `nan`, help text describing the real default.

## Known limitations of this pass

- Item 4 changes derived values only. Rows already imported keep their `NULL` block until the
  coordinator's refresh re-runs `to_record`; no raw address is stored to patch them in place.
- The advisory lock protects collectors started through the CLI. A process that opens the
  database directly still bypasses it; SQLite's own locking remains the last line of defence.
- `chicago_today()` falls back to a fixed CST offset when the host has no tz database. The
  bound is inclusive, so the worst case near midnight is one empty day, never a dropped one.
- Retry-After only honours the integer-seconds form; HTTP-date is deliberately ignored.

## Next exact action (after the session 2 fixes)

1. `python3 -m unittest discover -s tests -t . -v` and `npx vitest run tests/server`.
   Expect roughly 40 new Python assertions plus `tests/server/config.test.ts`.
2. `npx tsc --noEmit`.
3. Confirm no collector is running, then refresh the crime history so the ten-block fix
   produces real block labels instead of nulls:
   `python3 -m ingestion.cli crimes --since 2001-01-01 --until 2026-09-20 --all-pages --refresh`
   followed by `python3 -m ingestion.cli geocode`. `--refresh` is enough — `--reset` is not
   needed, because the row identity (the dataset `id`) is unchanged and the upsert rewrites
   `block`/`block_key`. Check `records_invalidated` and the block-null count afterwards.
4. Retry the bounded CPD sample now that read timeouts are retried:
   `python3 -m ingestion.cli cpd --max-pages 5 --timeout 90`, then `geocode`.
5. `python3 -m ingestion.cli status`, restart the API, re-check `/api/meta` (`latestRun.reason`
   should be a short code or null) and the map/heatmap, then record results in
   `docs/PROGRESS.md` and commit.

---

# Data-quality correction: future-dated CPD tow dates (session 3)

Written 2026-09-20. One focused correction; **nothing was executed** — Read/Write/Edit only,
no shell, no git, no network, and **no database write**. The repair command below is written
for the coordinator to invoke after review. Files touched: `ingestion/cpd.py`,
`ingestion/cli.py`, `tests/test_future_dates.py` (new), `tests/test_cli.py`, this file.
The historical crime importer, the schema and the frontend are unchanged.

## The observation

Real Find My Car samples contained five reported tow dates later than the current calendar
date: `TOW` 2093-09-07, 2093-01-01, 2032-08-07 and `PVTTOW` 2091-12-31, 2032-12-31. They are
genuine source rows, so they are retained — but treated as event dates they stretch
`loadedDateRange`/`dateRange` decades into the future and put phantom buckets in every monthly
trend.

## Policy

A tow date parses as before; it is then compared with today's **America/Chicago** calendar date
(`chicago_today()`, the same helper the crime bounds use):

- `tow_date` later than today → `occurred_at` and `occurred_date` are `NULL` (unverified), and
  `description` states the original ISO source date verbatim, that it is future-dated and
  unverified, and that the record is excluded from date filters and trends. Example:
  `Reported tow date 2093-09-07 in the source is later than today's Chicago date: future-dated
  and unverified, so this record has no event date and is excluded from date filters and
  trends.`
- No corrected date is inferred, and the row is never dropped. It still counts in totals, in
  `byType`, in `undated`, and on the map if its block has a centroid — exactly like a blank
  tow date, which remains blank.
- Today itself is accepted as a real event date (strict `>` comparison); past and blank dates
  are untouched and keep `description = NULL`.
- **Identity is unchanged.** `source_row_key` still hashes the raw `tow_date` string, so the
  policy neither creates a new row nor collapses two, and a future date that becomes historical
  later reuses the same row.
- `to_record(row, today=None)` takes an injectable date for deterministic tests;
  `import_cpd` computes `chicago_today()` once per run, so a run crossing local midnight
  classifies every page against one date.

No API or schema change: `occurred_at`/`occurred_date` null is already "unknown date, excluded
by either bound, counted in `undated`", and `description` is already a public free-text field.

## Repair command for data already imported

```
python3 -m ingestion.cli repair-future-dates [--db data/vehicles.sqlite]
```

- Selects **only** `cpd-find-my-car` rows with a non-null `occurred_date` greater than today's
  Chicago date, and rewrites them in one `BEGIN IMMEDIATE` transaction (all or nothing).
- Sets `occurred_at`/`occurred_date` to `NULL` and writes the note described above. `id`,
  `public_id`, `source_row_key`, `record_type`, `block`/`block_key`, coordinates,
  `location_method`, `first_seen_at`, `last_seen_at`, private case keys and row count are
  preserved; an existing description is kept and the note appended once.
- Takes the existing `cpd-find-my-car` source lock, so it cannot run beside a collector (exit
  code 6 if one holds it). No collection run, no network request, no geocoding.
- Prints only `{"source": ..., "as_of": ..., "records_repaired": N}` — a count, never an
  identifier. Idempotent: a second invocation finds nothing to select and reports `0`.
- Rows repaired here are also produced correctly by any later re-import, since `to_record`
  applies the same rule.

## Verification — ALL WRITTEN, NOT RUN

| Check | Command | Result |
|---|---|---|
| Python unit tests | `python3 -m unittest discover -s tests -t . -v` | NOT RUN |
| New suite only | `python3 -m unittest tests.test_future_dates -v` | NOT RUN |
| CLI help | `python3 -m ingestion.cli repair-future-dates --help` | NOT RUN |
| Repair (coordinator, after review) | `python3 -m ingestion.cli repair-future-dates` | NOT RUN |
| Coverage after repair | `python3 -m ingestion.cli status` (CPD `loaded_date_range.to` must no longer be a future date; `undated` grows by the repaired count) | NOT RUN |

`tests/test_future_dates.py` (synthetic fixtures; the five real dates appear as date values
only, with invented VIN/plate/address around them):

- conversion — past and blank dates unchanged with no description, today's date accepted as a
  real event date, each of the five observed future dates nulled while type and hundred block
  survive, description containing the original ISO date plus "future-dated"/"unverified"/"date
  filters"/"trends" and no substituted date, `source_row_key` identical whether the same row is
  converted as future or as historical, note appended once so reapplying is stable.
- repair — only the future CPD row rewritten (boundary/past/blank CPD rows and a future-dated
  crime row untouched), every identity/provenance/geography column and the row count preserved,
  all five dates repaired in one pass, prior description kept, second call returning `0` with
  the description unchanged, empty case returning `0`.
- `tests/test_cli.py` — `repair-future-dates` parses with `--db` only and its help text
  describes the Chicago-date rule and the description.

## Next exact action

1. `python3 -m unittest discover -s tests -t . -v`.
2. Review this section, then run `python3 -m ingestion.cli repair-future-dates` against the
   live database and record `records_repaired` in `docs/PROGRESS.md`.
3. `python3 -m ingestion.cli status` and re-check `/api/meta` and `/api/summary` monthly
   buckets for the vanished future months. Geocoding is not needed: no block changed.
