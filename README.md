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

### Explore years, seasons and official areas

- **Year / Season or month** above the map filters every summary, chart, map and record table together. For example, **2026 Autumn** is September 1–November 30. Winter belongs to its starting year: **2026 Winter** is December 2026–February 2027. Custom dates remain available; records without event dates stay visible under All dates but cannot be assigned to a season.
- **Areas** uses official City boundaries rather than square grid cells. Choose Police districts or the 77 Community areas; use the area inspector or multi-area checkboxes to apply actual polygon membership. The police source contains 22 numbered districts plus the separate, uninterpreted **Source area 31** group. Historical records use the downloaded boundary snapshot, not reconstructed historical district assignments.
- **Heatmap** and official areas offer continuous **Logarithmic count** and **Percentile** color scales. Percentile is rank among positive values, not share of crimes or a risk score. Colors rescale with the selection/year; use the exact readouts and tables for numerical comparisons. Grid bubbles and the sampled Points view remain available separately.
- Loaded dates, missing coordinates/dates and partial source coverage are visible. Missing vehicle attributes are labeled rather than invented; model year is not event year. Animation responds to navigation and selection, and reduced-motion preferences preserve an instant, correctly positioned map.

Boundary attribution and the precise counting/season rules are recorded in [the API contract](docs/API.md) and [seasonal-area design](docs/SEASONAL-DISTRICTS.md). No new data import is required for these controls; a fresh clone still needs its own authorized source import.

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
python3 -B -s -m ingestion quality --db data/vehicles.sqlite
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

`--type PVTTOW`, `--type STLVEH`, or another observed code limits a pass to one record type, in its own run with its own cursor. Source errors/access challenges halt rather than bypassing restrictions. Collection is sequential with checkpoints, bounded retries, and a source lock: only one Find My Car collector, traversal or recheck runs at a time. No automatic refresh job is installed by default (an optional user-local macOS one is described below); source freshness is visible in the app.

The Node server reads `.env`; Python collectors use exported environment variables or `--db`. If you change `DATABASE_PATH`, pass/export the same path to both runtimes. The server's other production knobs are `HOST`, `PORT`, `DIST_PATH`, `CPD_FRESHNESS_TTL_SECONDS`, `RUN_STALE_SECONDS`, `SQLITE_BUSY_TIMEOUT_MS`, `REQUIRE_DATA` and `API_RATE_LIMIT_MAX`; `.env.example` lists their defaults and ranges. Optional `SOCRATA_APP_TOKEN` is read only from the collector's environment and never sent to the browser. See `.env.example` and [backend operations](docs/BACKEND-STEPS.md).

### Bounded recurring refresh and source comparison

```sh
# Bounded recurring refresh (daily or true 72-hour cadence).
# Checks durable private state before making network requests; resumes unfinished crime scopes
# before newer overlap windows. Defaults: max 252 requests, max 3780 seconds wall ceiling.
python3 -B -s -m ingestion refresh --db data/vehicles.sqlite --interval-days 1 --sources both

# True 72-hour cadence check (successful or partial attempts respect a per-source cooldown):
python3 -B -s -m ingestion refresh --db data/vehicles.sqlite --interval-days 3 --sources both

# Economical original-source comparison (read-only guarded local snapshot vs upstream aggregates
# and bounded stratified sample of up to 60 crime IDs; max 16 HTTP attempts, max 360 seconds):
python3 -B -s -m ingestion compare --db data/vehicles.sqlite --since 2001-01-01 --sample-size 60 --max-requests 16 --max-seconds 360
```

The refresh command makes a verified online backup before due writes, uses whole-job/source locks and private durable state, and runs geocode plus complete local quality checks before advancing success. Exit `1` means partial (for example an unreadable date or exhausted budget), not a complete archive; access/schema faults require explicit operator review. Run a `--dry-run` first and use mains power/open lid for long laptop runs. The network budget does not waive mandatory post-write maintenance; the latest tighter 1,800-second network run took 1,810.5 seconds including cleanup/quality. Nothing schedules this for you unless you install the optional scheduler below.

```sh
python3 -B -s -m ingestion refresh --db data/vehicles.sqlite --interval-days 1 --sources both --dry-run
```

### Online backup and safe restoration

```sh
# Bounded online backup of the active database (WAL safe while API and collectors are running).
# Enforces 0700 directory permissions and 0600 file permissions; fails closed if destination exists.
# Converts backup into standalone offline rollback journal mode (01 01) with no sidecars,
# verifies quick_check, foreign keys, schema, and verifies public_id_salt and import_runs preservation.
python3 -B -s scripts/backup.py --db data/vehicles.sqlite --output data/backups/cva-backup-20261011T120000Z.sqlite

# Auto-generate a timestamped unique backup path and retain only the newest 5 verified CVA backups:
python3 -B -s scripts/backup.py --db data/vehicles.sqlite --output-dir data/backups --keep 5

# Standalone verification of an existing backup file:
python3 -B -s scripts/backup.py --verify data/backups/cva-backup-20261011T120000Z.sqlite
```

**Restoration policy:** Restoring a database involves copying the verified offline backup file to your target `DATABASE_PATH` (with `0600` permissions inside a `0700` directory). Because `scripts/backup.py` verifies and preserves `public_id_salt` in `schema_meta` and the full `import_runs` ledger, public event IDs (`public_id`) remain stable across restore. Note that operational refresh state (such as the private `.refresh-state.json` file beside the database) lives outside SQLite and is not bundled into the database file; when restoring an older database snapshot, review or reset the companion refresh state so scheduling checks reflect the restored snapshot's coverage rather than a newer superseded state. Two integrity gates (2026-10-18) protect these safety records. **State gate:** the state file is written as `refresh-state/2` with a SHA-256 digest of its canonical content. An intact file is trusted as written and reconciled against the restored ledger on load. A strictly valid older `refresh-state/1` file is accepted and upgraded on the next save. An **absent** file is rebuilt conservatively from the unretired run ledger: the cooldown anchor is the latest recorded run activity, schema, access and incremental-baseline latches are restored, and maintenance is pending whenever committed pages exist. Any other file (truncated, oversized, unparseable, unknown version, digest mismatch, or an invalid legacy file) is treated as **damaged**. Both sources are latched `state_damaged` for operator review, maintenance is owed, no success is kept, and the latest readable timestamps from the file text and the ledger are kept as cooldown anchors. **Ledger gate:** before any planning, every unretired `import_runs` row is strictly validated (ids, registered source, the status/reason pairs the collectors write, canonical timestamps, counters, and bounded JSON signatures and cursors). Any invalid row latches the affected sources `ledger_damaged`: no request, no backup, no run, and the dry run reports `blocked`. No success timestamp is ever inferred. A manual `refresh --force` clears a `state_damaged` latch, but cannot bypass a ledger that is still damaged. Inspect the ledger read-only with `python3 -B -s -m ingestion quality --db <database>`, repair or restore it deliberately, then clear the latch with `--force`. Note that `quality` checks the ledger far less strictly than the gate (it does not check status/reason pairs, UUID4 ids, page budgets, requested ranges or JSON size/depth), and the gate does not report which row it rejected, so `quality` passing does not mean the gate will; restoring a verified backup is the dependable repair. The scheduler never uses `--force`. Success markers, overall and per source, advance only when an invocation's whole outcome is `complete`. Never perform automatic live restoration while services are writing.

### Deployment (Docker, Compose, Systemd, Nginx)

Templates and container configurations are provided under `deploy/`, `Dockerfile`, and `compose.yaml`. Production requires an existing verified database and built client; `REQUIRE_DATA=true` fails closed on missing/empty data, while ordinary development can remain honestly empty. `/api/ready` tests database/schema/client/data, not external source freshness or completeness. An explicit local strict launch (only after checking no existing listener) is:

```sh
HOST=127.0.0.1 PORT=3001 DATABASE_PATH="$PWD/data/vehicles.sqlite" DIST_PATH="$PWD/dist" REQUIRE_DATA=true API_RATE_LIMIT_MAX=0 node --import tsx server/index.ts
```

The local release has been tested with a Node24 production image and disposable Nginx1.28 TLS fixtures. Native systemd service execution was not available on the macOS host; its deadline/cadence checks are static/synthetic, not an installed service. Host/domain/certificates, license and public repository visibility remain owner decisions.

**Supported release profile (owner decision, 2026-10-16):** a macOS host running the API from this checkout with the optional user-local launchd scheduler, and the Docker/Compose image (Node 24, Debian Python 3, loopback API, private `/data` volume, maintenance profile). The `deploy/systemd/` unit and timer remain **unverified templates outside this release** until they are run natively on a Linux host. The Nginx file is a reviewed ingress template exercised only in disposable local containers. Runtime floors: Node >=22.13 (verified on the macOS host with 22.13.0) and Node 24 in the image and CI; Python >=3.9 (3.9.6 on the host, 3.12 in CI).

On vanilla SQLite builds (Linux, the container, Homebrew Python), SQLite deletes a WAL database's `-wal`/`-shm` files when its last connection closes. The guarded read-only preflight of `refresh`, `recheck --dry-run` and `quality` deliberately refuses such a sidecarless WAL file (`wal_sidecar_missing`) rather than opening it in a mode that could misread it. Run Compose maintenance and systemd refreshes while the API is running: it holds the database open and so keeps the sidecars present. Stopping the API removes them again. Apple's system SQLite keeps the sidecars, so the macOS host is not affected.

- **Container runtime (`Dockerfile`):** Multi-stage non-root build (`node:24-bookworm-slim` + Python 3 + `tzdata`). Uses `node --import tsx server/index.ts` as `CMD` for direct signal delivery (`SIGTERM` / `SIGINT`). Runtime context excludes `.env`, databases, backups, raw files, and devDependencies.
- **Docker Compose (`compose.yaml`):** Runs a single API replica (`replicas: 1`) binding to loopback port `127.0.0.1:3001` with strict startup data validation (`REQUIRE_DATA=true`). Includes a `maintenance` profile service for one-shot bounded refresh jobs. Like a manual `refresh`, it uses the default CPD mode `recheck`. To run the daily incremental head refresh instead, override the command with the same arguments plus `--cpd-mode incremental` (for example `docker compose --profile maintenance run --rm refresh python3 -B -s -m ingestion refresh --db /data/vehicles.sqlite --sources cpd --cpd-mode incremental --interval-days 1`). The API and the maintenance service share one image, so the backend that excludes incremental runs from public metadata always ships with the collector that writes them. Mounts persistent local directory `./data` to container `/data` (ensuring SQLite WAL, SHM, locks, and refresh state remain together).
  * **Host directory ownership recipe:** When root provisions `ATLAS_DATA_DIR` (or `./data`) on a server host, explicitly align directory and file UID/GID with the container user (`chown -R 1000:1000 ./data` or `${ATLAS_UID}:${ATLAS_GID}`) with private permissions (`chmod 0700 ./data`) so the non-root container process can initialize SQLite files without `EACCES`. Default local developer files (such as `501:staff` owned 0700 on macOS) are preserved and must not be chmod/chown'd.
- **Scheduled service (`deploy/systemd/`):** 15-minute eligibility timer (`chicago-vehicle-atlas-refresh.timer`, `OnCalendar=*:0/15:00`, `Persistent=true`, bounded 2m jitter) paired with `chicago-vehicle-atlas-refresh.service` (oneshot, `TimeoutStartSec=4080`, `TimeoutStopSec=120`, `Restart=no`). The 15-minute timer checks durable state and skips network requests and backups when not due, ensuring actual source refresh jobs run at daily (24h) or 72h cadences rather than slipping to 2-day or 4-day intervals. For systemd deployments, the dedicated service user (`cva`) and host directory `ATLAS_DATA_DIR` (`/var/lib/chicago-vehicle-atlas`) must share identical ownership (`chown -R cva:cva /var/lib/chicago-vehicle-atlas` and `chmod 0700`). **No timer or daemon is silently installed on the local developer machine.**
- **Nginx reverse proxy (`deploy/nginx/chicago-vehicle-atlas.conf`):** Terminates TLS, proxies to backend loopback `127.0.0.1:3001`, enforces private access logging (`$uri` only, omitting query strings to keep search filters private), applies API request/connection/query caps, sets `Referrer-Policy: strict-origin-when-cross-origin` for OSM tiles, and prohibits permissive cross-origin access. Configure the backend with `API_RATE_LIMIT_MAX=0` when deployed behind Nginx so genuine Nginx per-client limits (`$binary_remote_addr`) govern requests rather than turning the backend's in-memory limiter into a site-wide loopback socket quota.

### Optional: scheduled recent CPD reads (macOS, user-local)

`scripts/cpd_scheduler.py` is a stdlib-only wrapper that attempts bounded updates to the local Find My Car copy for the "Last 7/30/60 days" views; it does not guarantee complete or current coverage. It is **not installed by default**; nothing runs until you install it.

**The job runs whatever code is in this checkout.** Every tick executes `scripts/cpd_scheduler.py` from the repository and imports `ingestion/` from the same working tree, staged and unstaged edits included. On 2026-10-16 the first AC-powered due tick ran unreviewed staged collector code against the live database (see PROGRESS.md). Before editing collector code here, or while the working tree holds anything not yet released, first check that no tick is running (`python3 -B -s scripts/cpd_scheduler.py status --db data/vehicles.sqlite`; a bootout during a tick stops the run partial), then suspend the job with `launchctl disable "gui/$(id -u)/local.chicago-vehicle-atlas.cpd-refresh"` and `launchctl bootout "gui/$(id -u)/local.chicago-vehicle-atlas.cpd-refresh"`; this keeps the plist. `launchctl kickstart` fails while the job is disabled. To resume after a release, run `launchctl enable "gui/$(id -u)/local.chicago-vehicle-atlas.cpd-refresh"` and then `launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/local.chicago-vehicle-atlas.cpd-refresh.plist`; `RunAtLoad` makes that start a tick immediately. Alternatively, develop in a separate worktree.

```sh
python3 -B -s scripts/cpd_scheduler.py install   --db data/vehicles.sqlite   # needs an existing database
python3 -B -s scripts/cpd_scheduler.py status    --db data/vehicles.sqlite   # read-only
python3 -B -s scripts/cpd_scheduler.py uninstall --db data/vehicles.sqlite   # unloads and removes only this job
```

- Installs a per-user launchd job `local.chicago-vehicle-atlas.cpd-refresh` (plist in `~/Library/LaunchAgents`, domain `gui/<uid>`) with absolute interpreter, script, repository and database paths, no shell, `RunAtLoad` and `StartInterval` 900, and no `KeepAlive`. It never overwrites a plist it does not own, and uninstall boots out that exact label only. Reinstall and uninstall are refused while a scheduled run is in progress (they hold the wrapper lock), and an unexpected `launchctl bootout` failure keeps the plist and exits non-zero instead of reporting a false uninstall. Installing runs one tick immediately.
- **It only runs while you are logged in and the Mac is awake**, not 24/7 and not in the cloud. Each 15-minute tick first measures AC power and an open lid (`pmset`, `ioreg`); battery, a closed lid or an unreadable measurement records `waiting_for_power` and does nothing else (no database open, no source attempt). A desktop Mac without a lid reading therefore never runs.
- When the gate passes it runs one fixed child, `python -B -s -m ingestion refresh --db <abs> --sources cpd --cpd-mode incremental --interval-days 1 --max-dates 5 --max-requests 252 --max-seconds 3780`, never `--force`, a full traversal, an undated pass or a reset. `--cpd-mode incremental` (the scheduler's mode; `recheck` stays the default for manual `refresh`) reads the head of Find My Car's own default-ordered listing, every request restating the complete blank filters with `sort`/`sortdir` omitted: the first 11 pages, then 5 more at a time, deciding only when a batch is complete (page 11, 16, 21, ...): ANY row in the batch that this database already held before the run (a baseline persisted before the first request) ends the run as an overlap, however many of its other rows are new. Rows the run wrote itself, repeated pages and the advertised total never stop it. This is a heuristic overlap with what the database held, not a date or archive completeness claim, and the default order is empirically recent-first, not a guaranteed chronological insertion order. A source-end or overlap finish is a private incremental success, never an archive-complete claim, and it does not change the historical coverage, backfill or date-recheck state. An interrupted run keeps its exact baseline and saves where it got to: the next invocation re-reads the head until it connects to the saved head, re-reads a fixed five-page window starting two pages before the saved position, which must contain the saved position exactly once, to prove it is still the same place, and carries on from there, so a small budget still advances (these replay requests are bounded and count against the budget; a budget below the head plus that five-page window cannot advance, its rows are kept, and the outcome stays `partial`). If the saved position cannot be proven it stops `partial/resume_unverified` without walking further. A run whose saved baseline, provenance or walk state is missing, corrupt or from another algorithm or schema version is refused before any request or successor run, and neither the operator latch nor `--force` replaces a saved baseline: recovery is a deliberate operator decision, never automatic. The dry run reports such a block as `blocked`. `--max-dates` applies to `recheck` only. Any failed or partial attempt keeps the full cadence interval. The ingestion core still owns the real 24h/72h cadence (attempts count, so a failure is not retried every 15 minutes), locks, backup before writes, checkpoints, geocode and quality checks. `--interval-days 3`, `--max-dates`, `--max-requests` and `--max-seconds` are accepted within the core's own limits.
- While the child runs the wrapper re-checks power and lid about every 15 seconds and stops only its own child (SIGTERM, up to 120 seconds of cleanup, then SIGKILL) on power loss, a closed lid, Ctrl-C/TERM of the wrapper, or its 4,080-second active deadline. While the Mac stays awake that is 4,200 seconds in all, tracked on both monotonic and wall clocks. If the Mac sleeps or the clock jumps past that envelope, no program can enforce it retroactively: the wrapper notices on waking, stops new work at once (SIGTERM) and still gives the child a real cleanup grace (up to 120 seconds) from that moment before SIGKILL, and the status records `clock_jump`. The launchd job sets `ExitTimeOut` 150 so launchd does not kill the wrapper before that cleanup finishes. `caffeinate -i -w <child pid>` prevents idle sleep for that child only; it does not replace the measured AC check.
- Private state sits in `data/cpd-scheduler/` beside the database (directory 0700, files 0600, atomic writes, symlinks and foreign-owned paths refused): `status.json`, a wrapper lock and child logs. `status` shows the latest tick (`waiting_for_power`, `busy`, `not_due`, `operator_review_required`, `running`, `complete`, `partial`, `failed` or `interrupted`) separately from the durable last real attempt (`last_outcome`, `last_reason`, `last_exit_code`, `last_attempt_at`) and `last_complete_at`. Not-due, operator-review, busy and waiting ticks are checks, not attempts: they never replace those fields or the last two attempts' stdout/stderr logs (`last-attempt`, `previous-attempt`); only the newest check is kept in `last-check`. Success needs exit 0 and a valid final `complete` report; a missing, malformed or noisy report is `failed` (`report_unverified`), never inferred as complete. None of this is exposed by the public API.

A scheduled run can still end partial (unreadable pages, unverified dates, a tail gap): a recent window may be empty or short simply because those days are not held, which is not evidence that nothing was towed. If you set `SOCRATA_APP_TOKEN` for collectors, launchd does not pass your shell environment; this CPD-only job does not use it.

**Verify the first actual tick, not just `installed`/`loaded`.** macOS may deny a background interpreter access to a checkout or database under `Documents`, even when the same command works from Terminal. An interpreter startup error can exit before the wrapper creates `status.json`, leaving `run: null`. Inspect `launchctl print "gui/$(id -u)/local.chicago-vehicle-atlas.cpd-refresh"` for its last exit code. The owner must review and grant the required file access in macOS Privacy & Security; this tool does not grant permissions, modify the privacy database, or move protected data to bypass a refusal. The interpreter path is in the installed plist. On the current framework-Python host, the bin launcher and its `Python.app` share a signing identifier but TCC can attribute their access to different path/bundle identities. After the owner granted the existing official Python.app, the installed job was pointed directly at its approved `Contents/MacOS/Python` executable; a real launchd tick then exited0 and recorded `waiting_for_power`. Current-host startup diagnostics, this interpreter override and the separate logging override are recorded in PROGRESS.md.

To review the incremental scope and next eligible time without fetching or writing, run:

```sh
python3 -B -s -m ingestion refresh --db data/vehicles.sqlite --sources cpd --cpd-mode incremental --interval-days 1 --dry-run
```

For macOS permission approval, first look for Python's Documents switch under **System Settings → Privacy & Security → Files & Folders**. If it is unavailable, the owner may deliberately choose the broader **Full Disk Access** permission. For the current Apple framework installation, add the whole application `/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework/Versions/3.9/Resources/Python.app`, not its bin launcher. The scheduled executable must use the matching approved app identity. This is a system-owner decision; the script cannot grant it, and Terminal's own permission does not prove the standalone background interpreter has access.

For a future intentional reinstall on this host, invoke the installer through the same approved app executable so it does not revert to the mismatched launcher:

```sh
PYTHON_APP='/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework/Versions/3.9/Resources/Python.app/Contents/MacOS/Python'
"$PYTHON_APP" -B -s scripts/cpd_scheduler.py install --db data/vehicles.sqlite
```

Reinstallation is unnecessary for a source-code update and may replace the current operator logging override; inspect the existing owned plist before changing it.

After the owner has granted access and connected AC power with the lid open, `launchctl kickstart "gui/$(id -u)/local.chicago-vehicle-atlas.cpd-refresh"` requests one ordinary tick without killing an active job; then check `status --json`. A loaded job alone is not evidence of a successful source read, fresh data or a completed archive. A one-off, explicitly invoked `run` from an already-authorized terminal writes the same wrapper status; that result does not prove launchd can start the interpreter. Verify the launch agent's own exit status and startup diagnostics separately. Do not create an alternate persistent service or hidden Terminal proxy to evade a background-file-access refusal.

CPD rechecks deliberately wait for a stable interval between source rebuilds before even their locating requests. A short wall-clock budget can expire with **zero HTTP attempts**, zero committed pages and no event writes. Waiting consumes the same time budget as requests. Plan enough time for the initial clear-window wait plus the read, and inspect the actual attempt/page/write counters rather than treating `partial/budget_reached` as an update. The normal 24h/72h attempt cadence still applies; do not erase attempt timestamps or add `--force` merely to hide an insufficient-budget attempt.

### Check the sources without importing

```sh
python3 -B -m ingestion source-audit --timeout 90 --delay 2 --retries 2
```

This prints a privacy-safe JSON audit of **upstream advertised results**, not the app's stored data. It performs a fixed set of **12 logical requests**: CPD page 1 without a type filter, page 1 for each of ten previously observed codes, and one official crime count/date-range aggregate. With `--retries 2`, at most **24 HTTP attempts** are permitted; access denial or a schema failure stops the audit. Pagination is checked but never followed. The `-B` flag avoids Python bytecode-cache writes.

The audit does **not** open a database, import events, modify checkpoints, save raw responses, or change the dashboard. `--since` and `--until` bound only the crime aggregate; CPD's search does not provide event-date filters. The default crime scope is January 1, 2001 through the Chicago calendar date at invocation. To retain the sanitized report locally, redirect stdout into ignored `data/research/`; check the exit code and report status before treating it as a successful audit.

Compare the report with **stored** coverage at `/api/meta`. Upstream counts, retained source rows, and the app's overlap-adjusted analytics totals are different measurements. A completed audit means its planned requests succeeded, **not** that all records were downloaded, that the type inventory is exhaustive, or that any vehicle is currently missing/held. Per-type counts are observed at different times, so any difference from the blank-search total remains unexplained rather than being assigned to an invented category.

**Known intermittent source inconsistency (September 21, 2026):** one audit run stopped on FRGNREC because the query returned “No Results Found” without a count table, while ordinary query variants returned differing nonzero counts. A repeat run 16 minutes later completed all 12 checks with the identical query, so the fault is **intermittent upstream behavior, not a permanent condition and not a collector defect**. The failure is intentionally reported as a failed check rather than as zero records, so expect `source-audit` to exit non-zero sometimes. Re-run it before concluding anything. [The source investigation](docs/SOURCES.md#repeatable-audit-and-a-live-source-inconsistency) records both runs. No full CPD archive has been validated.

## Features

- OpenStreetMap occurrence map with point sampling, full-population **area clusters** with responsive proportional marks, selected-area inspection, and **all-matching-record density-grid** modes.
- Arbitrary record-type combinations; tow-only, all-tows, and tow-plus-stolen presets.
- Additive combinable filters: recorded calendar **weekdays**, explicit geographic **bounding box (bbox)**, source subsets, location provenance, datedness, custom dates, three-/five-year presets, and normalized block search.
- Dedicated **analysis workspace** with four source-faceted views:
  * **Year-by-Month calendar matrix** with complete monthly denominators, table alternatives, and coverage hatching.
  * **Record Type Composition** comparing theft and tow distribution across sources.
  * **Day of Week** distribution by recorded calendar dates (Monday=1 through Sunday=7).
  * **Mapping Breakdown** by public coordinate provenance (`source`, `block-centroid`, `unmapped`).
- Analytics versus all-source-record views, paginated table, and map focus.
- Light/dark themes, responsive mobile filters, keyboard paths, and explicit coverage notes.
- Resumable ingestion, idempotent upserts, source overlap handling, and privacy-safe API projections.

## Data, without false promises

| Source | What it provides | Important limitation |
| --- | --- | --- |
| [Chicago crime reports](https://data.cityofchicago.org/Public-Safety/Crimes-2001-to-Present/ijzp-q8t2) | Dated motor vehicle theft reports since 2001, including block-level coordinates where available | Preliminary reports; includes attempts; the publisher says it withholds the latest seven days. This copy reaches 2026-10-03 as measured on 2026-10-11 (see the snapshot below); not a current vehicle-status feed |
| [CPD Find My Car](https://publicsearch2.chicagopolice.org/FindMyCar/Vehicle/Search) | Tows, private tows, stolen vehicles, plate reports, repossessions, other codes; occurrence location where present | Operational search with unknown retention; tows carry event dates (measured 2026-10-01, one row of any other type did). Measured the same day, this copy is continuous by day only from 2022-11-12 (private tows) and 2024-07-19 (municipal tows), its traversal read dated rows through 2026-09-27 (later dates arrive only by independent refresh reads, and the newest day is always partial), and it has not collected the undated types |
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

## Privacy, governance, and publication decisions

Application code, configuration templates, and documentation belong in Git. The database, raw responses, cookies, secrets, local logs and generated screenshots stay under ignored `data/` or other ignored paths. `.env.example` contains placeholders only. The public API uses explicit safe-field projections and opaque IDs, not VINs, license plates, case numbers or precise occurrence addresses.

Git ignore rules are not encryption, database backups or production access control. Protect the machine/database and review deployment configuration before exposing the server publicly. The default host is loopback. No paid hosting or public deployment has been provisioned.

**Publication governance:** Public GitHub visibility, open-source project code license, domain provisioning, and production hosting are deliberate choices reserved for the project owner. Setting `"private": true` in `package.json` prevents accidental npm package publication; it is not public repository or website publication. Static hosting like GitHub Pages alone cannot host this Express/Node, SQLite, and Python application. All deployment templates (`Dockerfile`, `compose.yaml`, `deploy/`) prepare the application for production without provisioning paid infrastructure or exposing private data.

## Project continuity

- [Implementation plan](docs/PLAN.md)
- [Publication readiness gate](docs/RELEASE.md)
- [GPT-6 planning review and acceptance gates](docs/PLANNING-REVIEW.md)
- [Progress and exact next steps](docs/PROGRESS.md)
- [Verified source investigation](docs/SOURCES.md)
- [API contract](docs/API.md)

The initial release is assembled on `build/initial-platform`. Completed milestones are committed and pushed separately; `docs/PROGRESS.md` records the final published commit and release branch. Read `CLAUDE.md` before resuming work.

## Local snapshot and tests

**Measured 2026-10-11 at 19:30Z**, after a backed-up bounded refresh. Every figure is a dated observation, not a hard-coded UI default; `/api/meta` reports the current database state. Earlier measurements and release evidence remain in [progress](docs/PROGRESS.md) and [source research](docs/SOURCES.md).

- **691,133 raw source records**: **448,690** official theft reports and **242,443** Find My Car rows. Analytics retains **691,072**, after suppressing **61** exact-case overlaps; **686,526 mapped + 4,546 unmapped**, with **501 undated** analytics rows.
- Official crime dates: **2001-01-01 through 2026-10-03**. The latest bounded scope was September 6–October 11, not a full-history reconciliation: one page / 1,338 upserts / net 52 retained rows. **445,040** use publisher coordinates, **3,390** a derived block centroid and **260** are unmapped. Preliminary reports and older revisions remain limitations.
- Find My Car: **241,881 dated + 562 undated**, loaded dates **1991-08-29 through 2026-09-30**. The historical traversal frontier is still **September 27**, and the undated tail is uncollected. A maximum date reflects retained observations, not verification of every intervening date.
- The combined refresh intentionally ended **partial / budget_reached** after 52 HTTP attempts and 1,810.5 seconds including mandatory maintenance (upstream ceiling 1,800 seconds). Of five requested CPD dates, September 27 verified, May 10, 2025 was unreadable, and the remaining three have no completed verdict. CPD processed 44 pages / 880 upserts, net 405 rows; no overall/CPD success timestamp advanced. The newest October 11 was not verified or collected in full.
- **238,157** CPD rows map to supported block centroids; **4,286** remain unmapped (3,798 without supported centroids, 488 without usable blocks). Across both sources there are **zero** records merely awaiting geocode. Five repaired future-date notes remain descriptions, not invented event dates.
- **241,826 CPD observations are stale** under the 48-hour TTL; 617 were recently observed. Neither category establishes current vehicle status. Current warnings disclose **63 unreadable pages** and **17 unverified re-read dates**, plus incomplete undated coverage. Earlier measured day-by-day tow continuity starts in November 2022/July 2024, not at the single 1991 row; see source research.
- Post-write quality passes **all nine local invariants** with honest unsupported-location, incomplete-coverage and staleness warnings. Read-only source comparison matched **60/60 stratified crimes and 5/5 shared CPD samples**; 35/40 newest CPD sampled rows were not held. Source/local crimes counts differ by 12 and 24/26 yearly counts match. Samples/counts do not certify completeness or authorize deletion.

`python3 -B -s -m ingestion quality --db <path> [--as-of <UTC Z instant>] [--max-seconds <bounded value>]` runs a bounded read-only local database quality check (default 30-second budget) in one SQLite read snapshot (`mode=ro`, `PRAGMA query_only = ON`) without creating missing files, taking locks, using `immutable=1`, recovering runs, rebuilding centroids, or making network requests. Before calling `sqlite3.connect`, it validates the 100-byte SQLite header and journal-version bytes, accepting only standalone rollback-journal files (`01 01` with no `-wal`/`-shm`/`-journal` companions) or WAL-format files (`02 02`) that have both regular, readable `-wal` and `-shm` companions on disk; missing databases (`database_missing`), WAL files missing either regular readable companion (`wal_sidecar_missing`), and unreadable, truncated, or inconsistent header/companion layouts (`open_failed`) are refused with an `incomplete` JSON report (exit `2`) before opening SQLite. It emits a versioned aggregate-only JSON report covering raw/analytics/suppressed totals, per-source date/mapping/freshness counts, exclusive unmapped reasons (`unusable_block`, `no_supported_centroid`, `awaiting_centroid_assignment`), and invariant checks (paired in-bounds coordinates, coordinate/method consistency, official-crime-only `source` coordinates, derived centroid support, event date/timestamp validity, Chicago future-date policy, referential/case-key integrity, and `import_runs` validity). `import_runs` counters (`pages_committed`, `rows_seen`, `rows_written`) must be nonnegative SQLite `INTEGER` values or `import_runs_valid` fails (exit `1`); `sources.freshness_ttl_seconds` must be `NULL` or a nonnegative SQLite `INTEGER` with a representable four-digit-year UTC cutoff, otherwise the audit aborts as `incomplete` / `invalid_stored_value` (exit `2`) rather than fabricating freshness counts. Header and file-identity checks run before opening and around read-snapshot establishment—supporting ordinary concurrent WAL commits and `-shm` reader coordination—but user-space preflight cannot atomically prevent mid-audit file replacement, companion removal, or journal-mode switches with standard-library SQLite. Exit codes: `0` when all invariant checks pass (coverage or mapping warnings allowed), `1` on invariant failure, `2` when checks cannot complete (`database_missing`, `wal_sidecar_missing`, `open_failed`, `schema_mismatch`, `invalid_stored_value`, or `budget_exceeded`), and `130` when interrupted.

```sh
npm test
npm run build
python3 -m unittest discover -s tests -p 'test_*.py' -q
python3 -B -s -m unittest discover -s tests/ops -p 'test_*.py' -v
node scripts/smoke-release.mjs
npm audit
```

Each milestone's suite results are recorded in [docs/PROGRESS.md](docs/PROGRESS.md) with the commit they ran on. Real-browser checks at the first release covered desktop/mobile layouts, map/heatmap switching, empty/type/date filters, chart/table remount, mobile filter controls, and dark theme; those results and the first-release source limitations are in [docs/VALIDATION.md](docs/VALIDATION.md).

Initial-release routing and its abandoned Opus alias mismatch are recorded in the milestone ledger. For the October 11 milestone, requested planning/checking used the GPT-labelled gateway entry at xhigh and coding used the Gemini-labelled entry at xhigh; assistant metadata reports `gpt-6.1-sol` and `gemini-3.8-flash-exp-a`/`gemini-3.8-flash-n`. Gateway labels do not independently verify native providers. The coordinator identifies as Fable 5; no global model setting or public hosting was changed.
