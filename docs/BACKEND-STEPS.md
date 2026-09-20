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
        [--geocode] [--delay 2.0] [--timeout 30] [--retries 4]
python3 -m ingestion.cli cpd [--max-pages 10 | --all-pages] [--type STLVEH]
        [--refresh] [--reset] [--geocode] [--delay 2.0] [--timeout 30] [--retries 4]
```

- `crimes` defaults to the last five years, keyset paginates on the numeric row id at 5000
  rows per request, and commits each page with its checkpoint in one transaction. Five years
  needs roughly 22 pages, so a full load requires `--all-pages` (or a larger `--max-pages`).
- `cpd` defaults to a 10-page budget (200 rows). `--all-pages` prints an explicit warning; at
  20 rows/page and a 2 s delay a blank-search traversal is a multi-day job and must be an
  operator decision, not a side effect.
- Resume is automatic: an unfinished run with the same query signature is continued and its
  last committed page is **replayed** (crime keyset resumes from the previous cursor; CPD
  re-fetches the committed page because offsets shift). Upserts are idempotent, so replay
  cannot double count. Resuming with different settings raises `ResumeMismatch` and tells the
  operator to use `--refresh`.
- `--refresh` starts a new run from the beginning; `--reset` additionally deletes that
  source's rows first (correction re-import). A partial run never expires unseen rows.
- One `Ctrl-C` finishes the current page, records `partial`/`interrupted` and exits 130; a
  second interrupt exits immediately.
- Exit codes: 0 ok, 2 resume/schema problem, 3 parse failure, 4 access denied, 5 request
  failure, 130 interrupted.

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

## Next exact action

1. `npm install` (frontend process) so `tsx`/`vitest` exist.
2. `python3 -m unittest discover -s tests -t . -v` and `npx vitest run tests/server`; fix any
   failures before importing data.
3. `python3 -m ingestion.cli crimes --since 2021-09-20 --max-pages 2` as a small live probe,
   then the full `--all-pages --geocode` five-year load, then `cpd --max-pages 5 --geocode`.
4. Start the API and smoke-test `/api/meta`, `/api/summary`, `/api/events`, `/api/map` against
   the loaded database, then record results in `docs/PROGRESS.md` and commit the milestone.
