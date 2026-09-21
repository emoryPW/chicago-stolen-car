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
# Full available historical theft reports as of the recorded snapshot.
# About 90 pages at 5,000 rows/page; bounded at 100 pages here.
# Transient retries are additionally bounded per page.
python3 -m ingestion crimes --since 2001-01-01 --until 2026-09-20 --max-pages 100 --refresh

# OPTIONAL: a small, explicitly incomplete tow-search sample.
# The source can take over 30 seconds per page; allow a bounded 90-second timeout.
python3 -m ingestion cpd --type TOW --max-pages 2 --timeout 90 --refresh

# Apply data-quality checks and map only locally matched occurrence blocks.
python3 -m ingestion repair-future-dates
python3 -m ingestion geocode
python3 -m ingestion status
```

Change the date bounds for a newer snapshot. To resume the **latest source-wide** interrupted/budget-limited run, repeat its exact source filters/date bounds **without `--refresh`**. The boundary page is replayed idempotently; use a budget of at least two pages to make progress after replay. A new scope requires `--refresh`; it upserts and retains prior rows rather than deleting them. `--reset` is destructive and is **not** needed for ordinary refreshes.

**Current resume limitation:** after another CPD type has been sampled, the earlier type's checkpoint cannot be selected by the existing CLI. For example, the latest local CPD run is SIRVEH, so repeating the old TOW command cannot resume its earlier checkpoint. `--refresh` starts at page 1, not at that old checkpoint. Scope-aware continuation must be implemented before interleaving long per-type collections.

A full CPD traversal is implemented but **not run by default**:

```sh
# Explicit operator opt-in: potentially many hours or days, not a quick setup command.
python3 -m ingestion cpd --all-pages --timeout 90 --delay 2 --refresh
```

On later resumes, omit `--refresh`. `--type PVTTOW`, `--type STLVEH`, or another observed code limits the scope. Source errors/access challenges halt rather than bypassing restrictions. Collection is sequential with checkpoints, bounded retries, and source locks. No automatic refresh job is installed; source freshness is visible in the app.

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
| [Chicago crime reports](https://data.cityofchicago.org/Public-Safety/Crimes-2001-to-Present/ijzp-q8t2) | Dated motor vehicle theft reports since 2001, including block-level coordinates where available | Preliminary reports; includes attempts; excludes the latest seven days; not a current vehicle-status feed |
| [CPD Find My Car](https://publicsearch2.chicagopolice.org/FindMyCar/Vehicle/Search) | Tows, private tows, stolen vehicles, plate reports, repossessions, other codes; occurrence location where present | Operational search with unknown retention; many missing event dates; a bounded import is only a sample |
| [Municipal Towed Vehicles feed](https://data.cityofchicago.org/Transportation/Towed-Vehicles/ygr5-vcbg) | City impound records within its documented 90-day window | Destination/pound addresses are not tow origins; deliberately not substituted onto the occurrence map |

The public CPD search uses ordinary `page=` links. During investigation, the blank search advertised 557,352 records at 20 per page; the final observed page, 27,868, was accessible without cookies. Some tow dates were older than 2003. This demonstrates access to old retained records, **not** a complete historical archive. At two seconds between requests, a full traversal takes over 15 hours before network overhead and can shift while running.

The official historical crime API is far more practical for backfill: the investigation counted 106,190 motor-vehicle-theft reports over five years, and 447,609 since 2001. These are dated observations from September 20, 2026, not numbers hard-coded into the website. The app reads its own imported database and displays actual coverage.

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
- Published crime coordinates are already approximate. CPD street numbers are reduced to hundred blocks and matched to locally derived crime-block centroids; unmatched records remain visible in the table and unmapped count.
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

## Verified snapshot and tests

Local snapshot collected September 20, 2026:

- **447,609** official theft reports, January 2001–September 2026.
- **174** normalized CPD sample records across eight locally represented codes; later research observed two additional codes. Only **54** CPD records have dates, all on **2026-09-20**; **120** are undated. This is **not three years of tow history**.
- **447,766** default analytics records after suppressing 17 exact-case CPD theft overlaps; the all-source view retains all **447,783** rows.
- **447,410** analytics records mapped, with **356** retained as unmapped. Some missing crime coordinates are filled using explicitly labeled exact-block centroids.
- Five future-dated tow records retained with their reported date in a warning description, not used as invented historical dates.

These figures describe the local snapshot; the UI derives counts from the database, not this document.

```sh
npm test
npm run build
python3 -m unittest discover -s tests -p 'test_*.py' -q
npm audit
```

The verified suite now contains **142 frontend/API tests and 259 collector/audit tests** (401 total). Real-browser checks cover desktop/mobile layouts, map/heatmap switching, empty/type/date filters, chart/table remount, mobile filter controls, and dark theme. Detailed results and source limitations are in [docs/VALIDATION.md](docs/VALIDATION.md).

Planning review ran on the exact `gpt-6-astra` model; application generation and repairs ran on exact `claude-opus-5` with high effort. The generic Opus alias was abandoned after a routing mismatch, not silently accepted. No public hosting has been provisioned.
