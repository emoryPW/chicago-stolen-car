# Chicago Vehicle Atlas

An independent explorer for Chicago vehicle-theft reports, municipal and private tows, plate reports, and repossessions. OpenStreetMap provides geographic context; source coverage and uncertainty are part of the interface, not hidden in the fine print.

**This is not an official police service or a live inventory of missing/impounded vehicles.** Records cover Chicago proper, not all surrounding suburbs. For an individual vehicle lookup, use [Chicago Police Find My Car](https://publicsearch2.chicagopolice.org/FindMyCar/Vehicle/Search).

## Run it

Requires **Node 22.13+** (Node 24 recommended), npm, and **Python 3.9+** on macOS/Linux. The collector uses only Python's standard library. No paid API key is required.

```sh
npm ci
npm run build
npm start
```

Open **http://127.0.0.1:3001**. On this working machine the imported database already exists; a fresh clone starts honestly empty because runtime data is deliberately not committed. For development, stop the production server first, then use `npm run dev` (UI on port 5173, API on 3001).

### Load or refresh data

```sh
# Official theft reports. The importer is not incremental: a new run re-reads its whole
# --since..--until range (--until defaults to today's Chicago date; about 90 pages at 5,000
# rows/page, so --max-pages 100 bounds it).
# Transient retries are additionally bounded per page. --geocode matters here: a crimes
# re-import clears the derived block centroids of rows with no published coordinates, and the
# geocode pass puts them back.
python3 -m ingestion crimes --since 2001-01-01 --max-pages 100 --refresh --geocode

# OPTIONAL, on a fresh database only: a small, explicitly incomplete tow-search sample.
# The source can take over 30 seconds per page; allow a bounded 90-second timeout.
# On a database holding a finished TOW pass this becomes that scope's latest, unfinished run,
# and the site stops reporting TOW as collected across every date.
python3 -m ingestion cpd --type TOW --max-pages 2 --timeout 90 --refresh

# Apply data-quality checks and map only locally matched occurrence blocks.
python3 -m ingestion repair-future-dates
python3 -m ingestion geocode
python3 -m ingestion status

# Read-only local database quality check (never modifies data or creates missing files).
python3 -B -s -m ingestion quality --db data/vehicles.sqlite --as-of 2026-10-08T18:08:47Z
```

Change the date bounds for a newer snapshot. Resume is by source and record-type scope: repeating a command **without `--refresh`** continues the latest unfinished run of that scope, replaying its last committed page idempotently, so use a budget of at least two pages to make progress after the replay. `--refresh` starts a new run of that scope at page 1, and the old run of that scope is no longer resumed; it upserts and retains prior rows rather than deleting them. `--reset` is destructive and is **not** needed for ordinary refreshes. Rows the source stops serving are kept, never expired by a partial or complete run.

The full Find My Car traversal is supervised by `ingestion traverse`, oldest first, in bounded chunks. It is **not run by default**, and on a database that already holds a finished coverage run it must not be restarted:

```sh
# Explicit operator opt-in: days of collection, not a quick setup command. Never add --refresh
# here, and never run `cpd --all-pages --refresh` (descending, blank scope) on a database whose
# blank ascending run is still being resumed: either one replaces that run as the latest of its
# scope and the traversal's resumable cursor is lost.
python3 -B -s -m ingestion traverse --sortdir ASC
```

It stops by itself where the source's dated records end (`DATED BOUNDARY REACHED`), and `--continue-undated` goes on into the undated tail. That stop is not a completeness check, and dated records the source lists after it sort ahead of the tail, so the tail pass never collects them. Two commands read dates the traversal missed, each a whole tow date at a time, and both write private bookkeeping runs that the public API never reports as runs:

```sh
# Dates a source rebuild cost the traversal. It is idempotent: re-invoking continues.
python3 -B -s -m ingestion recheck --auto --dry-run
python3 -B -s -m ingestion recheck --auto --geocode

# Dated rows past the traversal's frontier, today included (the newest day is always partial).
python3 -B -s -m ingestion recheck --recent --dry-run
python3 -B -s -m ingestion recheck --recent --geocode
```

Always do the dry run first (it opens the database read-only and writes nothing; it needs the database's `-shm` sidecar, which a bare `sqlite3` backup copy lacks). The rows a recheck stores have no map position until a geocode pass, so pass `--geocode` to the real run (a dry run refuses it) or run `python3 -B -s -m ingestion geocode` afterwards. `recheck --recent` needs a coverage run whose last committed page is all undated and exits 2 otherwise. All of this is written up in [the source investigation](docs/SOURCES.md), and the current operating state is in [progress](docs/PROGRESS.md).

`--type PVTTOW`, `--type STLVEH`, or another observed code limits a pass to one record type, in its own run with its own cursor. Source errors/access challenges halt rather than bypassing restrictions. Collection is sequential with checkpoints, bounded retries, and a source lock: only one Find My Car collector, traversal or recheck runs at a time. No automatic refresh job is installed; source freshness is visible in the app.

The Node server reads `.env`; Python collectors use exported environment variables or `--db`. If you change `DATABASE_PATH`, pass/export the same path to both runtimes. Optional `SOCRATA_APP_TOKEN` is read only from the collector's environment and never sent to the browser. See `.env.example` and [backend operations](docs/BACKEND-STEPS.md).

### Check the sources without importing

```sh
python3 -B -m ingestion source-audit --timeout 90 --delay 2 --retries 2
```

This prints a privacy-safe JSON audit of **upstream advertised results**, not the app's stored data. It performs a fixed set of **12 logical requests**: CPD page 1 without a type filter, page 1 for each of ten previously observed codes, and one official crime count/date-range aggregate. With `--retries 2`, at most **24 HTTP attempts** are permitted; access denial or a schema failure stops the audit. Pagination is checked but never followed. The `-B` flag avoids Python bytecode-cache writes.

The audit does **not** open a database, import events, modify checkpoints, save raw responses, or change the dashboard. `--since` and `--until` bound only the crime aggregate; CPD's search does not provide event-date filters. The default crime scope is January 1, 2001 through the Chicago calendar date at invocation. To retain the sanitized report locally, redirect stdout into ignored `data/research/`; check the exit code and report status before treating it as a successful audit.

Compare the report with **stored** coverage at `/api/meta`. Upstream counts, retained source rows, and the app's overlap-adjusted analytics totals are different measurements. A completed audit means its planned requests succeeded, **not** that all records were downloaded, that the type inventory is exhaustive, or that any vehicle is currently missing/held. Per-type counts are observed at different times, so any difference from the blank-search total remains unexplained rather than being assigned to an invented category.

**Known intermittent source inconsistency (September 21, 2026):** one audit run stopped on FRGNREC because the query returned “No Results Found” without a count table, while ordinary query variants returned differing nonzero counts. A repeat run 16 minutes later completed all 12 checks with the identical query, so the fault is **intermittent upstream behavior, not a permanent condition and not a collector defect**. The failure is intentionally reported as a failed check rather than as zero records, so expect `source-audit` to exit non-zero sometimes. Re-run it before concluding anything. [The source investigation](docs/SOURCES.md#repeatable-audit-and-a-live-source-inconsistency) records both runs. No full CPD archive has been validated.

## Features

- OpenStreetMap occurrence map with point and **all-matching-record density-grid** modes.
- Arbitrary record-type combinations; tow-only, all-tows, and tow-plus-stolen presets.
- Custom dates, three-/five-year presets, source filter, and normalized block search.
- Analytics versus all-source-record views, paginated table, monthly chart/table, and map focus.
- Light/dark themes, responsive mobile filters, keyboard paths, and explicit coverage notes.
- Resumable ingestion, idempotent upserts, source overlap handling, and privacy-safe API projections.

## Data, without false promises

| Source | What it provides | Important limitation |
| --- | --- | --- |
| [Chicago crime reports](https://data.cityofchicago.org/Public-Safety/Crimes-2001-to-Present/ijzp-q8t2) | Dated motor vehicle theft reports since 2001, including block-level coordinates where available | Preliminary reports; includes attempts; the publisher says it withholds the latest seven days, and this copy's loaded dates ended at 2026-09-21 when measured on 2026-10-01 (see the snapshot below); not a current vehicle-status feed |
| [CPD Find My Car](https://publicsearch2.chicagopolice.org/FindMyCar/Vehicle/Search) | Tows, private tows, stolen vehicles, plate reports, repossessions, other codes; occurrence location where present | Operational search with unknown retention; tows carry event dates (measured 2026-10-01, one row of any other type did). Measured the same day, this copy is continuous by day only from 2022-11-12 (private tows) and 2024-07-19 (municipal tows), its traversal read dated rows through 2026-09-27 (later dates arrive only by whole-date refresh reads, and the newest day is always partial), and it has not collected the undated types |
| [Municipal Towed Vehicles feed](https://data.cityofchicago.org/Transportation/Towed-Vehicles/ygr5-vcbg) | City impound records within its documented 90-day window | Destination/pound addresses are not tow origins; deliberately not substituted onto the occurrence map |

The public CPD search uses ordinary `page=` links. During investigation, the blank search advertised 557,352 records at 20 per page; the final observed page, 27,868, was accessible without cookies. Some tow dates were older than 2003. This demonstrates access to old retained records, **not** a complete historical archive. Page cost grows with offset depth, so a full traversal takes days, not hours: the dated part alone ran from 2026-09-21 to 2026-09-27 with pauses, over about 12,200 pages, and the listing shifts while it is read.

The official historical crime API is far more practical for backfill: the investigation counted 106,190 motor-vehicle-theft reports over five years, and 447,609 since 2001. These are dated observations from September 20, 2026 (the full re-import of 2026-10-01 is in the snapshot below), not numbers hard-coded into the website. The app reads its own imported database and displays actual coverage.

### Record types

| Code | Meaning | Evidence |
| --- | --- | --- |
| `TOW` | Tow | CPD search dropdown |
| `PVTTOW` | Private Tow | CPD search dropdown |
| `STLVEH` | Stolen Vehicle | CPD search dropdown; also the app category for official historical motor-vehicle-theft reports |
| `STLPLT` | Stolen Plates | CPD search dropdown |
| `LSTPLT` | Lost Plates | CPD search dropdown |
| `REPOSS` | Repossession | CPD search dropdown |
| `CTYTAG`, `SIRVEH` | Meaning not verified | Observed in CPD results but absent from the dropdown |
| `FLNYVEH`, `FRGNREC` | Meaning not verified | Observed by later filtered-search research; absent from the initial local sample and dropdown |

All unknown codes are preserved rather than silently relabeled or discarded. Stolen plates are not the same thing as a stolen vehicle.

### Reading the map

- Locations mean **occurrence blocks**, not pound locations or the vehicle's current position.
- Published crime coordinates are already approximate. CPD street numbers are reduced to hundred blocks and matched to locally derived crime-block centroids by the `geocode` pass. Records it has not matched stay visible in the table and the unmapped count: blocks with no centroid, rows with no usable block, and rows collected since the last pass (a `recheck` maps its rows only when run with `--geocode`). A crimes re-import clears the derived centroids of rows with no published coordinates, so `geocode` has to follow it.
- No bulk Nominatim geocoding or bulk OpenStreetMap tile downloads are used.
- Points are capped for browser performance; density aggregation uses every matching mapped record. The UI discloses truncation.
- Heatmaps show record counts, not population-adjusted crime rates, parking exposure, or an assessment of personal safety. Equal angular cells are not precisely equal-area cells.
- Missing event dates stay missing. Applying a date range excludes undated records; no import timestamp is substituted.
- Default analytics suppresses CPD `STLVEH` rows with an exact normalized case match in the official theft data. An explicit records view retains all source rows. Multiple vehicles may share a case, and unmatched overlap may remain: **neither view guarantees unique incidents or vehicles**.
- Observation freshness is distinct from event date. A recent or stale CPD observation does not establish that a vehicle is still missing/held.

## Privacy and repository contents

Application code and documentation belong in Git. The database, raw responses, cookies, secrets, local logs and generated screenshots stay under ignored `data/` or other ignored paths. `.env.example` contains placeholders only. The public API uses explicit safe-field projections and opaque IDs, not VINs, license plates, case numbers or precise occurrence addresses.

Git ignore rules are not encryption, database backups or production access control. Protect the machine/database and review deployment configuration before exposing the server publicly. The default host is loopback. No paid hosting or public deployment has been provisioned.

## Project continuity

- [Implementation plan](docs/PLAN.md)
- [GPT-6 planning review and acceptance gates](docs/PLANNING-REVIEW.md)
- [Progress and exact next steps](docs/PROGRESS.md)
- [Verified source investigation](docs/SOURCES.md)
- [API contract](docs/API.md)

The initial release is assembled on `build/initial-platform`. Completed milestones are committed and pushed separately; `docs/PROGRESS.md` records the final published commit and release branch. Read `CLAUDE.md` before resuming work.

## Local snapshot and tests

**Measured 2026-10-01** with read-only aggregate queries on an immutable copy of the database taken after that day's crimes re-import and geocode pass. This is a dated snapshot, not updated automatically, and every figure below is a measurement from that date. The app derives its counts from the database at request time, so `/api/meta` gives the current figure.

- **690,212** source records: **448,174** official theft reports and **242,038** Find My Car records. The default analytics view counts **690,151**, after suppressing **61** Find My Car stolen-vehicle rows with an exact case-number match to an official report.
- Official theft reports are dated **2001-01-01 to 2026-09-21**. They were re-imported in full on 2026-10-01 (90 pages, 448,171 rows seen); 3 previously held rows were not served that time and are kept, because a run never expires rows. **444,523** use the publisher's coordinates, **3,391** a derived block centroid, and **260** are unmapped.
- Find My Car holds **241,476** dated and **562** undated records, dated **1991-08-29 to 2026-09-27**. Daily coverage is continuous from **2022-11-12** for private tows (PVTTOW) and from **2024-07-19** for municipal tows (TOW) through 2026-09-27; earlier days are sparse (1,326 rows on 1,021 of 11,398 days before 2022-11-12). A day with rows is not a day with all of its rows: the 2026-10-01 dry run still offered 17 rebuild-affected dates for re-reading, and 47 pages the traversal skipped had not been re-read ([source investigation](docs/SOURCES.md)).
- By type: PVTTOW **183,647**, TOW **57,833**, REPOSS 325, STLPLT 101, STLVEH 76, SIRVEH 20, LSTPLT 20, CTYTAG 16, and no FLNYVEH or FRGNREC. The last six types sit in the source's undated tail, which has not been collected: 558 rows, all undated but one CTYTAG row, against about 313,688 advertised for the eight undated types on 2026-09-21.
- Measured on that date, nothing dated after 2026-09-27 had been collected. The traversal stopped at its dated boundary on 2026-09-27; rows dated later are read by `recheck --recent`, which this snapshot predates.
- **237,758** Find My Car records are mapped to a block centroid and **4,280** are unmapped: 3,792 have a block with no centroid and 488 no usable block, and none was waiting only on a `geocode` pass. The pass of 2026-10-01 assigned 706 Find My Car rows whose block already had a centroid.
- Five future-dated tow records (3 TOW, 2 PVTTOW) are retained with their reported date in a warning description, not used as invented historical dates.

`python3 -B -s -m ingestion quality --db <path> [--as-of <UTC Z instant>] [--max-seconds <bounded value>]` runs a bounded read-only local database quality check (default 30-second budget) in one SQLite read snapshot (`mode=ro`, `PRAGMA query_only = ON`) without creating missing files, taking locks, using `immutable=1`, recovering runs, rebuilding centroids, or making network requests. Before calling `sqlite3.connect`, it validates the 100-byte SQLite header and journal-version bytes, accepting only standalone rollback-journal files (`01 01` with no `-wal`/`-shm`/`-journal` companions) or WAL-format files (`02 02`) that have both regular, readable `-wal` and `-shm` companions on disk; missing databases (`database_missing`), WAL files missing either regular readable companion (`wal_sidecar_missing`), and unreadable, truncated, or inconsistent header/companion layouts (`open_failed`) are refused with an `incomplete` JSON report (exit `2`) before opening SQLite. It emits a versioned aggregate-only JSON report covering raw/analytics/suppressed totals, per-source date/mapping/freshness counts, exclusive unmapped reasons (`unusable_block`, `no_supported_centroid`, `awaiting_centroid_assignment`), and invariant checks (paired in-bounds coordinates, coordinate/method consistency, official-crime-only `source` coordinates, derived centroid support, event date/timestamp validity, Chicago future-date policy, referential/case-key integrity, and `import_runs` validity). `import_runs` counters (`pages_committed`, `rows_seen`, `rows_written`) must be nonnegative SQLite `INTEGER` values or `import_runs_valid` fails (exit `1`); `sources.freshness_ttl_seconds` must be `NULL` or a nonnegative SQLite `INTEGER` with a representable four-digit-year UTC cutoff, otherwise the audit aborts as `incomplete` / `invalid_stored_value` (exit `2`) rather than fabricating freshness counts. Header and file-identity checks run before opening and around read-snapshot establishment—supporting ordinary concurrent WAL commits and `-shm` reader coordination—but user-space preflight cannot atomically prevent mid-audit file replacement, companion removal, or journal-mode switches with standard-library SQLite. Exit codes: `0` when all invariant checks pass (coverage or mapping warnings allowed), `1` on invariant failure, `2` when checks cannot complete (`database_missing`, `wal_sidecar_missing`, `open_failed`, `schema_mismatch`, `invalid_stored_value`, or `budget_exceeded`), and `130` when interrupted.

```sh
npm test
npm run build
python3 -m unittest discover -s tests -p 'test_*.py' -q
npm audit
```

Each milestone's suite results are recorded in [docs/PROGRESS.md](docs/PROGRESS.md) with the commit they ran on. Real-browser checks at the first release covered desktop/mobile layouts, map/heatmap switching, empty/type/date filters, chart/table remount, mobile filter controls, and dark theme; those results and the first-release source limitations are in [docs/VALIDATION.md](docs/VALIDATION.md).

Planning review ran on the exact `gpt-6-astra` model; application generation and repairs ran on exact `claude-opus-5` with high effort. The generic Opus alias was abandoned after a routing mismatch, not silently accepted. No public hosting has been provisioned.
