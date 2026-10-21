# Progress and restart ledger

## 2026-09-20 — step 1: foundation (completed and pushed)
- Inspected empty project directory; initialized Git with implementation branch `build/initial-platform`.
- Verified Node 26.7.0, npm 11.19.0, Python 3.9.6, and authenticated GitHub access. No matching pre-existing repository.
- Wrote persistent plan, contributor/resume instructions, and sensitive-data ignores.
- Data-source research delegated; first research agent failed to resume before returning any results, relaunched with explicit Opus selection.
- Next: finish API contract, commit/push foundation, implement frontend and backend, fold verified source findings into collectors.
- Foundation committed as a0c4b46 and pushed to private https://github.com/emoryPW/chicago-stolen-car (branch build/initial-platform).
- Verified live CPD blank results, cookie-free page=2, old TOW dates, six official code meanings, and five-year Socrata theft count. Evidence and gaps in docs/SOURCES.md; raw responses ignored under data/research/.
- Built-in `model=opus` incorrectly resolved to claude-opus-4-6-thinking and hit upstream quota errors; stopped those coding agents before any application code was written.
- Exact CLI model checks succeeded for `gpt-6-astra` and `claude-opus-5`. Continuing with exact model CLI invocations and `--effort high`; GPT-6 planning review runs before coding.
- No application code or imported production database yet.

## 2026-09-20 — planning review (documentation complete)
- Read project instructions, plan, contract, source investigation and this ledger. Accepted verified source findings without additional collection.
- Refined docs/PLAN.md and docs/API.md; added docs/PLANNING-REVIEW.md with approved implementation sequence and acceptance gates. Required exact-case CPD theft suppression with provenance/raw-record view, explicit partial runs, transactional checkpoint replay, observation TTL expiry and block-only public serialization.
- Verification: checked document semantics against SOURCES.md; no application code written, no collection jobs started, no runtime tests run. Reviewed supplied Git-status snapshot and read .git/HEAD confirming build/initial-platform. Live git status/diff, commit and push could not be run because this review has no terminal tool; coordinator must perform them. No runtime acceptance gate is marked passed.
- Preserved the coordinator's concurrent foundation-ledger update after the first append was rejected for a changed file.
- Restart: `cd /Users/qaxlaptop567423/Documents/chicago_stolen_car && git status --short --branch`; then `git diff -- docs/PLAN.md docs/API.md docs/PROGRESS.md` and `cat docs/PLANNING-REVIEW.md` (new review file may be untracked).
- Next: coordinator reviews the live changes, then starts milestone 2 shared schema, run ledger and synthetic ingestion/privacy/replay tests using the reviewed contract. Use bounded historical ingestion first; do not launch a full CPD crawl. Commit/push after the completed milestone under the existing authorization.

## 2026-09-20 — steps 2–3: implementation in progress
- Pushed reviewed plan/contract/research as 7552016.
- Exact `gpt-6-astra --effort high` planning review completed successfully. Exact `claude-opus-5 --effort high` is generating frontend and backend in separate file-owned processes.
- Permission boundary: executable child agents with acceptEdits/Bash approvals were denied; replaced with safer Read/Write/Edit-only generation. No approval-disabling mode or Bash tools in coding children. Coordinator performs dependency installation, code review, tests and live collection through normal tool permissions.
- Frontend owns src/, package files and Vite/TypeScript configuration; backend owns server/, shared/, ingestion/, tests/. Results and prompts live locally under ignored data/research/. Source-code generation is in progress, not yet verified.
- Confirmed deepest observed CPD page 27,868 returns 12 records with CTYTAG/SIRVEH codes absent from dropdown. Definitions unconfirmed; preserve codes. Updated SOURCES.md.
- Chart palettes validated in light and dark modes; light green has a contrast warning requiring labels/table alternative. UI must satisfy that requirement.
- Next exact actions once generators finish: read their docs/*-STEPS.md and package.json; run Python tests and npm test/build; repair any failures using exact Opus 5; run the historical collector then a bounded CPD sample; validate real API/browser; push separate data/UI/final milestones. Do not treat pending generated code as tested.

## 2026-09-20 — early integration checks (completed, generators still running)
- Applied shared/schema.sql twice to in-memory SQLite: idempotent, two registered sources, no foreign-key violations.
- Reviewed package scripts and installed dependencies. npm audit found GHSA-82fw-gwwq-j7x9 in Vitest 3; upgraded to compatible vitest ^4.1.11. `npm audit` now reports zero vulnerabilities.
- Verified Playwright can launch installed Google Chrome headlessly (channel `chrome`); no browser binary download needed.
- Started `npm start` on http://127.0.0.1:3001 with an empty default database. Live smoke checks passed: health/meta/summary/events/heatmap, types= empty selection, invalid 2026-02-30 and limit=101 both HTTP400. Both sources report not_imported. No fabricated rows.
- Live official archive aggregate confirms 447,609 motor-vehicle-theft reports since 2001; full available theft history is a feasible extension after validating import behavior.
- Review queue is in ignored data/research/integration-notes.md: config injected-env issue and test discovery must be checked after generation. Backend/frontend generation was still in progress at this checkpoint.

## 2026-09-20 — data-layer baseline and first real build
- Both file-only generators completed successfully; result metadata confirms exact claude-opus-5 and zero tool-permission denials. Their detailed file logs are docs/BACKEND-STEPS.md and docs/FRONTEND-STEPS.md.
- `npm run typecheck` and `npm run build` passed. Initial `npm test` passed 77 frontend helper tests; backend tests were incorrectly omitted by config and are being enabled, so this is NOT the full suite. Complete initial Python suite: 93 tests passed.
- Live CPD parser verified against all four archived actual HTML page structures, including the final deep page. No raw source fixtures committed.
- Five-year official theft import succeeded: 106,190 rows in 22 requests, 2021-09-20 through 2026-09-11.
- Extended to all available official theft history: 447,609 stored rows in 90 requests, 2001-01-01 through 2026-09-11; 443,960 currently have source coordinates. Command: `python3 -u -m ingestion crimes --since 2001-01-01 --until 2026-09-20 --max-pages 100 --refresh`. Local database remains ignored.
- First bounded CPD TOW import failed on a 30-second socket timeout. Python3.9 socket.timeout was not caught; zero CPD rows committed. This is being repaired before retry, not treated as successful ingestion.
- Browser pass against actual app/data: desktop renders with no JS errors or horizontal overflow; mobile found chart SVG overflowing 390px viewport. Heatmap integration review found center-versus-corner mismatch. Repairs in progress on exact Opus5 file-only processes.
- Additional verified fixes queued: injected env and integer validation; conservative case whitespace; official single-X masked blocks (e.g. 0000X) being lost; cross-block address-range ambiguity; latest failed-run resume; concurrent collector locking; advancing-keyset guard; invalidated geocodes; safe reason-code projection; test discovery. Exact findings retained in local integration notes, with source/line evidence.
- Next at that checkpoint: focused fixes, full validation, corrected refresh, bounded CPD retry, geocoding and UI/final milestone pushes (results below).

## 2026-09-20 — hardened data layer and final local data
- Baseline data layer pushed as 8447990. Exact Opus5 repair passes completed; frontend/backend generation and fixes never received shell-execution tools.
- All confirmed defects repaired with regressions: strict/injected config, safe reason-code projection, conservative case normalization, single-X masks, ambiguous ranges, Python3.9 socket timeouts and bounded Retry-After, latest-run/schema-safe resume, collector source locks, advancing keysets, CLI bounds/fixed Chicago date, invalidated geocodes, heat-cell centers, responsive chart measurement/ticks and backend test discovery.
- Source probe showed a valid CPD page needs 32.63 seconds; retry with --timeout90 succeeded. Bounded type samples completed: 180 processed rows normalize to174 retained records (39TOW,20PVTTOW,20STLVEH,20STLPLT,20LSTPLT,20REPOSS,15CTYTAG,20SIRVEH). This is partial, not full tow history.
- Upstream CPD sample contained five future dates (2032/2091/2093). Added explicit normalization and repair command: preserve each record and original date in a warning description, leave event date unknown, never guess. Repair verified5 then0 affected rows; all source identities/observation timestamps retained.
- Historical refresh after single-X correction again processed447609rows in90pages without increasing unique count. Latest event dates remain2001-01-01..2026-09-11.
- Geocoder built33081blockcentroids and assigned3467previously unmapped records, including some crime records without published coordinates; every derived point is labeled block-centroid. Raw database447783records, default analytics447766after17exact-case overlaps; analytics447410mapped,356unmapped,103undated.
- Full local verification:142Vitest frontend/API tests,150Python tests, production build/typecheck, npm audit0vulnerabilities. Populated API checks: mapped+unmapped=total; monthly+undated=total; heat cells sum to mapped total; points cap3000; five-year theft count106190; raw-minus-analytics=17.
- Production site running via npm start at http://127.0.0.1:3001 after user asked Continue. No public hosting or automatic refresh installed.
- Browser flow checks passed for empty/type/date filters, heatmap, chart/table remount, mobile filter sheet, light/dark, and zero JS errors. Screenshot review additionally caught offscreen accessibility-label scroll leakage (fixed with a positioned scroller) and one final mobile header overlap (final CSS verification underway).
- Next at that checkpoint: final screenshot check, UI/CI/docs publication and GitHub verification (results below). No more bulk data collection needed for this release.

## 2026-09-21 — website milestone verified
- Hardened backend/data-quality milestone pushed as b9436ff.
- Final build and all292tests pass (142Vitest +150Python), npm auditclean. Browser checks repeated against built production UI on port3001 after all CSS fixes: no horizontal or blank vertical overflow at390px, no header overlap, controls/themes/filters/chart remount/map modes work, no JS errors. Desktop/mobile screenshots visually inspected.
- Added README with actual setup/import/resume/long-crawl commands, data privacy/coverage limits, and verification counts. Added Node24/Python3.12 GitHub Actions workflow. Full verification evidence is in docs/VALIDATION.md.
- Runtime remains local at http://127.0.0.1:3001. Source database is data/vehicles.sqlite and is intentionally ignored; fresh clones have no data until ingestion. No scheduler or cloud deployment was created.
- UI/CI/docs milestone pushed as213dcfe. GitHub CI and final release state follow.

## 2026-09-21 — delivery and resume checkpoint
- GitHub Actions passed on Node24/Python3.12 for213dcfe: https://github.com/emoryPW/chicago-stolen-car/actions/runs/35563354552 (npm ci,142frontend/APItests,build,150Python tests).
- All requested first-release website features are implemented and locally verified. No known failing tests/build/browser checks remain. This does NOT mean complete tow history: CPD remains174normalizedsample rows with missing dates and unverified retention; historical theft data contains447609reports since2001.
- Final documentation checkpoint is committed after213dcfe; the validated release is fast-forwarded to main without rewriting history, and build/initial-platform is retained. Use `git log -6 --oneline` for exact milestone hashes.
- Repository: https://github.com/emoryPW/chicago-stolen-car (private). Actual application: http://127.0.0.1:3001 while `npm start` is running. Only one server is required for the built UI/API.
- Optional read-only preview: artifacts/vehicle-atlas-preview.html with artifacts/dashboard.png (both local/ignored). Hosted Artifact publication was refused because this session uses ANTHROPIC_AUTH_TOKEN rather than a claude.ai login; no hosted preview URL was created. Do not retry until authentication is deliberately changed by the user.
- Durable handoff files: CLAUDE.md, docs/PLAN.md, docs/SOURCES.md, docs/API.md, docs/BACKEND-STEPS.md, docs/FRONTEND-STEPS.md, docs/VALIDATION.md and this ledger. The model-result logs and screenshots are local under ignored data/research/.

### Exact restart checklist
1. Read the handoff files and run `git status --short --branch`; do not overwrite unrelated user changes.
2. `npm ci && npm run build && npm start` serves port3001. Do not start a second server on the same port; inspect the listener first.
3. `python3 -m ingestion status` reports actual local data and run checkpoints. A fresh clone needs imports because the database is intentionally not committed.
4. Verify with `npm test`, `python3 -m unittest discover -s tests -p 'test_*.py' -q`, and `npm audit`.
5. Continue a partial source run with identical filters/date bounds and no --refresh; replay uses a page, so budget at least2pages. For a new scope use --refresh. Never use destructive --reset for routine continuation.

### Remaining scope (not silently completed)
- Complete CPD traversal / reliable3+year tow archive: long-running collection or official archival export/records request; use an explicit budget and retain unknown/missing dates. Today's search cannot prove all past records existed or survived.
- Verify CTYTAG/SIRVEH meanings through authoritative documentation; do not guess.
- Optional scheduled refresh, production hosting/TLS/rate limits, durable database backups, broader suburban sources and improved licensed/local geocoding. None were provisioned or charged.
- Requested model workflow: exact GPT-6Astra reviewed the plan; exact Opus5high-effort generated/repaired application code. Do not use the generic Opus alias in this gateway; it previously resolved to an older model.

## 2026-09-21 — source recheck and follow-on milestone
- Resumed on clean `build/initial-platform`; read all four required handoff documents. Existing production server is already listening on 127.0.0.1:3001; no second server or restart was needed.
- Rechecked official dataset metadata: historical crimes remain preliminary block-level reports excluding the newest seven days; the municipal tow dataset remains a last-90-day feed with pound destinations, not tow origins.
- Live aggregate check at 15:26 UTC: Find My Car blank search advertised 557,574 records; official MOTOR VEHICLE THEFT aggregate returned 447,670 reports spanning 2001-01-01 through 2026-09-13. These are different datasets and changing observations, not interchangeable expected row counts. No new events were imported.
- Read-only local coverage: 447,609 crime reports through 2026-09-11; 174 CPD rows, only 54 dated and **all dated 2026-09-20**, plus 120 undated. The loaded tow data does not provide three years of history.
- Recovered ignored last-session `cpd-source-count-audit.json`: ten observed codes include FLNYVEH and FRGNREC, not captured in the prior handoff. Its type counts total 556,080 against an independently observed blank count of 557,490; the 1,410 difference is unexplained, not proof of another type. That file has no observation timestamp/query provenance, so its numbers are saved evidence, not fresh live facts.
- Read-only code audit found insufficient CPD pagination/completion checks and no returned-type validation. Also found that only the newest source-wide run is resumable: older TOW/PVTTOW checkpoints are inaccessible after newer type samples. No bulk continuation will be attempted on that basis.
- Baseline verification passed: 150 Python tests, 142 frontend/API tests, production build/typecheck, npm audit zero vulnerabilities. Existing live `/api/health` and `/api/meta` match the local snapshot, including 17 suppressed overlaps and partial CPD status. Follow-on plan is recorded in PLAN.md.
- Independently reparsed 20 saved CPD research pages using aggregate-only output; they confirm the ten observed codes and old advertised counts without exposing vehicle rows. Fingerprinted the SQLite database/WAL/shared-memory files before the audit; no data writes are intended. Installed Playwright/Chrome remains available for post-build browser verification.
- Model routing: parent is Fable 5. Exact CLI `gpt-6-astra --effort high` planning review completed; result metadata reports `gpt-6-astra`, success, zero permission denials. Launched implementation with exact `claude-opus-5 --effort xhigh` using Read/Write/Edit/Glob/Grep only; no shell tools, bypass flags, or generic Opus alias. Coding result remains pending at this checkpoint.
- Accepted review scope: exactly 12 logical audit requests, no database access, no ingestion, no dashboard upstream counts; fix shared CPD count/filter/pagination validation and one overly broad methodology sentence. Audit stdout must be sanitized JSON on failure as well as success. Corrected docs for the ten observed codes, actual one-day dated CPD coverage, and the source-wide resume limitation.
- Interim implementation review: strengthened CPD parsing validated 26 saved real pages (including first/second/deep/final pages), using aggregate-only output. The first intermediate Python suite ran 189 tests with one error: `test_an_unrelated_badge_before_the_count_is_not_mistaken_for_it` raised a multiple-count ParseError. Additional synthetic probes found zero-count/nonempty-page acceptance, planned type queries reported as executed after denial, and out-of-scope crime aggregate acceptance. Retry-attempt/provenance/interrupt checks are also in ignored `data/research/source-audit-review-notes.md`. These are review blockers, not accepted release behavior; the full audit-specific suite was still being generated.
- Frontend verification after the wording change: 142 frontend/API tests and build/typecheck pass. Real Playwright/Chrome interaction against the existing production server returned 59 tow records (5 undated), showed the corrected database-specific archive caveat on desktop and 390px mobile, and found no horizontal overflow or JavaScript errors. Both new caveat screenshots were visually inspected; no server restart was needed. `source-audit --help` exposes only HTTP bounds and crime date bounds, with the fixed 12-request scope; no database/import options.
- Next: review/test completed Opus implementation, repair any confirmed count-edge/test failures using exact Opus 5 xhigh, run the bounded live audit without database writes, record sanitized evidence and commit/push the verified milestone.

### Source-audit milestone completed

- All four interim review blockers were repaired and regression-tested: the adjacent-badge total-count misassociation, acceptance of a zero advertised count alongside a non-empty page, types reported as `queried` after an access denial aborted the run, and acceptance of a crime aggregate whose returned min/max fall outside the requested window. Three static findings were also fixed: real HTTP attempt counting including retries, query/parser provenance on failed observations, and a stop requested during the final request being swallowed into a clean exit.
- New `ingestion/audit.py` (550 lines) performs the fixed 12-request read-only audit. New `tests/test_source_audit.py` (883 lines) asserts the request budget, that pagination is never followed, that no database is opened or created even when `DATABASE_PATH` points at a nonexistent path, that failure and interrupt paths still emit valid sanitized JSON with a non-zero exit, and that no synthetic sentinel identifier reaches the report.
- `ingestion/cpd.py` gained `validate_page`, which rejects a missing total, a wrong record type in a filtered response, an active-page mismatch, rows exceeding page size or the advertised count, a short page that still offers Next, a Next link not pointing at page+1, Next offered past the end of the count, a missing Next while the count continues, and an empty page that contradicts either signal. `import_cpd` calls it **before** building or committing records, so a checkpoint can no longer advance past a contradictory page.
- Verification: **259 Python tests** and **142 frontend/API tests** pass; `npm run build` (tsc + Vite) passes; `npm audit` reports zero vulnerabilities; `git diff --check` is clean. The strengthened parser was replayed against **26 saved real pages** (first, second, deep and final) with aggregate-only output and correctly rejected the table-less FRGNREC response.
- Database immutability: SHA-256 of `data/vehicles.sqlite`, `-shm` and `-wal` were identical before and after the live audit run. No events were imported and no checkpoint changed.
- Browser recheck of the one changed UI sentence against the already-running production server returned 59 tow records (5 undated), the corrected database-specific archive caveat visible on desktop and at 390px, no horizontal overflow and no JavaScript errors.

### Live audit run 1 of 2: failed closed on FRGNREC (exit 3, `schema_changed`)

**Revised by the next section.** A second run completed successfully, so the fault is intermittent. Read both before drawing a conclusion.

- Run at 2026-09-21T15:56:45Z–15:57:18Z: **12 planned requests, 11 attempted, 10 succeeded, 1 skipped**, within the 24-attempt upper bound, no pagination followed, no app token sent.
- Advertised upstream counts observed: blank search **557,579**; TOW **57,652**; PVTTOW **184,837**; STLVEH **178,520**; STLPLT **21,887**; LSTPLT **10,974**; REPOSS **72,222**; CTYTAG **16,408**; SIRVEH **227**; FLNYVEH **385**. FRGNREC returned no acceptable count.
- FRGNREC is an upstream fault, not a collector defect. The collector-shaped query returned HTTP 200 with "No Results Found" and no results table (`results table headers not found`), while minimal and sorted variants advertised **1,465** and full-without-submit and sorted-with-submit variants advertised **13,057**. Later shown to be intermittent rather than a standing condition. Parser checks were deliberately **not** weakened and the query was **not** reshaped to force a green audit.
- Because one planned type query failed, the audit reported `comparable: false` and made no blank-versus-type-sum comparison. The nine successful type counts sum to 543,112 against a blank-search 557,579; that difference is observed at different times with FRGNREC missing and is recorded as unexplained, not attributed to an invented category.
- The crime aggregate was skipped by the abort and was therefore observed separately at 16:02:19Z: **447,670** MOTOR VEHICLE THEFT reports spanning 2001-01-01T00:01:00 to 2026-09-13T00:00:00, against **447,609** stored locally through 2026-09-11.
- Answer to the source question that opened this milestone: the app's coverage is overwhelmingly the official crime dataset. CPD Find My Car contributes **174** normalized rows, of which only **54** carry a date and **all 54 are 2026-09-20**. Upstream advertises over half a million CPD records. **There is no multi-year tow history in this database**, and the documentation now says so in the README, SOURCES and the in-app methodology panel.

### Second audit run: the FRGNREC failure is intermittent

- The audit was re-run against the committed code at **16:13:11–16:18:55Z** with the identical command and no change to code or query. It **completed all 12 planned checks and exited 0** (12 attempted, 12 succeeded, 0 skipped, 13 HTTP attempts including one retry on TOW, within the 24-attempt bound). FRGNREC returned 13,057.
- Conclusion revised: FRGNREC is **intermittent upstream behavior, not a permanent condition and not a collector defect**. Validation behaved correctly in both directions, failing closed while the source misbehaved and passing once it recovered. README, SOURCES and VALIDATION were corrected from "known inconsistency" to "known intermittent inconsistency" and now tell operators to re-run before concluding anything.
- Run 2 counts: blank 557,590; TOW 57,652; PVTTOW 184,840; STLVEH 178,524; STLPLT 21,889; LSTPLT 10,974; REPOSS 72,224; CTYTAG 16,408; SIRVEH 227; FLNYVEH 385; FRGNREC 13,057. Ten-type sum **556,180**, blank minus sum **1,410**.
- That 1,410 difference reproduces last session's independent research exactly (557,490 blank against a 556,080 sum). Stable across roughly sixteen hours, still unexplained, still not evidence of an eleventh type.
- The crime aggregate succeeded in place at 16:18:55Z with 447,670 reports, 2001-01-01 through 2026-09-13, matching the separately observed value.
- Database immutability re-confirmed: SHA-256 of `vehicles.sqlite`, `-shm` and `-wal` identical before and after run 2.
- Only TOW and PVTTOW sample pages carry event dates; the other eight show none, consistent with 120 of 174 local CPD rows being undated.

### Exact restart checklist (supersedes the one above)

1. Read `CLAUDE.md`, `docs/PLAN.md`, this ledger, `docs/SOURCES.md` and `docs/API.md`; run `git status --short --branch` before editing.
2. `npm ci && npm run build && npm start` serves http://127.0.0.1:3001. Check for an existing listener before starting a second server.
3. Re-check upstream without importing: `python3 -B -m ingestion source-audit --timeout 90 --delay 2 --retries 2`. Redirect stdout into ignored `data/research/` and check the exit code; **3** means a schema/consistency failure, **0** means the planned checks passed. A non-zero exit can be intermittent upstream behavior, so re-run once before investigating the collector. The source can be slow: run 1 took 33 seconds and run 2 took 5 minutes 44 seconds for the same 12 requests.
4. Re-check stored coverage separately with `python3 -m ingestion status` or `/api/meta`. Upstream advertised counts, retained rows and analytics totals are three different measurements.
5. Verify with `npm test`, `python3 -B -m unittest discover -s tests -p 'test_*.py' -q`, `npm run build` and `npm audit`.

### Deliberately not done in this milestone

- Scope-aware per-type checkpoint resume. Only the newest source-wide run is resumable, so the earlier TOW checkpoint cannot be selected and `--refresh` would restart at page 1. This must be implemented before interleaving long per-type collections.
- The full CPD traversal (over 15 hours at a two-second delay), hosting, TLS, scheduling or automatic refresh.
- Verifying the meanings of CTYTAG, SIRVEH, FLNYVEH and FRGNREC. Four observed codes still have no authoritative label and none were invented.
- Resolving the intermittent FRGNREC fault upstream, or explaining the stable 1,410 blank-versus-type-sum difference.
- Next exact action: decide between implementing scope-aware per-type resume and requesting an official archival export, then gate any long CPD collection on an explicit request budget.

## 2026-09-21 — record-type facet counts corrected

User report: with the "Municipal tow only" preset active the sidebar showed **Tow 39** and **0** for every other type, which reads as an empty database. Two separate things were behind that screenshot; only one was a defect.

### The defect: `byType` was scoped by the type filter

- `/api/summary` passed the fully-filtered `where` clause into `byType`, so selecting one type removed every other type from the `GROUP BY`. The client correctly treats a code absent from a loaded `byType` as a true zero (`src/lib/typeCatalog.ts`), so unchecked types rendered `0` rather than their real holdings. With one preset active the control claimed the database held no stolen vehicles while it held **447,612**.
- Fix: new `buildFacetWhere` in `server/query.ts` reapplies every filter **except** `types`, and `server/app.ts` uses it for `byType` only. Totals, tables, maps and monthly buckets still share `buildWhere`, so the one-clause rule that keeps endpoints from drifting is intact; the facet exception is documented at both the helper and `byType`.
- Consequence, now documented in `docs/API.md`: `byType` no longer sums to `total` while a type filter is active. That is deliberate.
- The sidebar caption changed from "Counts are records matching the current filters" to a statement that counts ignore the type selection, because the old wording was true of the old behaviour.
- Regression test in `tests/server/api.test.ts` asserts that `types=TOW` returns byType identical to the unfiltered call, that the facet still tracks a date range (`STLVEH 1, TOW 0` on a one-day window), and that an explicitly empty `types=` selection still advertises real per-type counts alongside a zero total.
- Verification: **143 frontend/API tests** pass (142 before, +1 new); `npm run build` passes; a Chrome check against the running production server with the tow preset active reads `Tow 39 / Stolen Vehicle 447,612` with no JavaScript errors.

### Not a defect: Tow really is 39

- Every CPD run in `import_runs` is `partial` with reason `budget_reached` — eight one-page runs of 20 rows and one two-page run of 40 rows. The 40 TOW rows collapse to **39** distinct source identities.
- All 36 dated TOW rows are **2026-09-20**, the single collection day. Upstream advertises **57,652** TOW records, so the app holds about **0.07%** of the advertised tow archive.
- This is the bounded sample the plan called for, not data loss or an import failure. The gap is a collection decision that is still open; `docs/PLAN.md` forbids launching the full CPD traversal under the previous milestone, and scope-aware per-type resume is still unimplemented, so `--refresh` would restart at page 1.
- Next exact action unchanged: choose between implementing scope-aware per-type resume and requesting an official archival export, then gate any long CPD collection on an explicit request budget agreed with the user.

## 2026-09-21 — full Find My Car historical traversal launched

User instruction: use the Find My Car database itself to collect **all** history for every record type, not tows from a single day. That gate had been closed by the previous milestone; it is now open by explicit request.

### A recorded assumption was wrong

I had described Find My Car as an operational list of vehicles currently in the pound, and concluded a full traversal would not yield history. That was incorrect, and it also contradicted this repository's own earlier research, which had already recorded tow dates in 2000 and 2002. A read-only depth probe settled it:

| Query | Page | Dates on that page |
| --- | ---: | --- |
| `TOW` | 1 | Sep 21, 2026 |
| `TOW` | 1,500 | Oct 12, 2025 |
| `TOW` | 2,883 (last) | **Aug 2002 – Sep 2007** |
| `PVTTOW` | 9,242 (last) | **Aug 2020 – Sep 2021** |

The blank search reaches back to **1991-08-29**. Results default to `TOW_DATE DESC`, so page 1 is always the newest day — which is the whole reason a two-page sample looked like it had no history. `src/components/MethodologyPanel.tsx` carried the same wrong claim in shipped UI text ("A live operational search, not a historical archive") and has been corrected to state the 1991 floor while keeping the accurate caveat that offset pagination over live data is not a consistent snapshot.

### Collector change: ascending traversal

- `ingestion/cpd.py` gained `SORT_DIRECTIONS`, `DEFAULT_SORTDIR` and `normalize_sortdir`, which accepts only ASC/DESC and never passes text through to the query string. `build_url`, `query_signature` and `import_cpd` all take the direction, and `import_cpd` returns it.
- `ingestion/cli.py` gained `--sortdir {ASC,DESC}`, defaulting to DESC so short recent-activity samples are unchanged.
- **Why ascending matters:** sorted DESC, each new tow is inserted at page 1 and shifts every later row down, so a crawl lasting days re-reads rows it already has and steps over rows it never saw. Sorted ASC, new rows append past the end and traversed pages keep their contents.
- Direction is part of the **query signature**, so resuming an ascending run as descending raises `ResumeMismatch` (exit 2) instead of silently leaving a hole. Verified against the live source.
- Four new tests in `tests/test_cpd_parser.py` (`SortDirectionTests`). Python suite **259 → 263**.

### The run now in flight

Blank search, ascending, all record types in one pass. This also sidesteps the still-unimplemented scope-aware per-type resume rather than needing it: a blank run is the newest resumable run, so it resumes cleanly.

- Supervisor: `data/research/crawl_driver.py` (ignored) runs the collector in 500-page chunks at the project's 2-second delay, stops for good on a schema change or access denial (exit 3/4), and gives up after five consecutive transient failures with linear backoff. It prints only aggregate progress — never a VIN, plate, RD number or address.
- Scale: **27,880 pages** at a fixed 20 rows/page — no page-size control exists in the source markup. Measured 4.82 s/request, so roughly **41 hours** and about 557,600 rows.
- Status at the time of writing: run `979e18b8`, page 65 committed, **1,474 rows stored**, span **1991-08-29 … 2026-09-20**.

### Restart commands

The run checkpoints every page, so an interrupted crawl loses at most the page in flight.

```bash
cd /Users/qaxlaptop567423/Documents/chicago_stolen_car
# Resume the supervised crawl (picks up from the stored checkpoint):
nohup python3 -B data/research/crawl_driver.py > data/research/crawl.log 2>&1 < /dev/null &
# Progress, read-only:
tail -5 data/research/crawl.log
# One chunk by hand instead:
python3 -B -m ingestion cpd --sortdir ASC --max-pages 500 --delay 2.0 --timeout 90 --retries 3
```

Do **not** pass `--refresh`; it starts a new run at page 1. Do not switch to `--sortdir DESC` mid-run — the collector will refuse it, which is the intended behaviour.

### Verification

Python **263 tests pass**; frontend/API **143 tests pass**; `npm run build` passes.

### Known limitations, unchanged

- Reaching the final page means traversal complete — not a consistent snapshot and not a certified-complete archive. Residual skips stay reported.
- CTYTAG, SIRVEH, FLNYVEH and FRGNREC still have no authoritative label; none were invented.
- The stable 1,410 blank-versus-type-sum difference is still unexplained.

### Next exact action

Let the crawl finish (~41 h), then geocode the new rows and verify actual loaded date bounds against the advertised count before publishing any completeness claim.

### Revised traversal estimate and unattended-run hardening (2026-09-21 17:20Z)

Measured against the live run rather than a probe: **6.0 s per page**, so the full 27,881-page traversal needs about **46 hours**, not the 41 estimated from the 1.5-second-delay probe. Progress is checked read-only:

```bash
python3 -B -c "import json,sqlite3;c=sqlite3.connect('file:data/vehicles.sqlite?mode=ro',uri=True);print(json.loads(c.execute(\"SELECT cursor FROM import_runs WHERE source_id='cpd-find-my-car' ORDER BY started_at DESC LIMIT 1\").fetchone()[0]))"
```

Three changes to `data/research/crawl_driver.py` (ignored) so a multi-day run survives being left alone:

- An unparseable page is retried four times at five-minute intervals before being treated as a schema change. Page 85 halted the run and then parsed normally minutes later, so one occurrence is an upstream hiccup, not a contract change. The checkpoint still never advances past a page that was not parsed.
- Transient failures now tolerate twelve consecutive attempts with backoff capped at ten minutes, roughly ninety minutes of unreachable network, instead of five attempts over ten minutes. A sleeping machine suspends the process rather than burning attempts, so the real cost of a closed lid is one failed in-flight request on wake.
- A block-centroid geocode pass runs after every successful chunk. Without it the map stayed empty while counts climbed: only 78 of 2,319 collected rows had coordinates. After one pass, **87.5%** were mapped. The pass is local SQL over the existing centroid table, about a second, and idempotent.

The run is launched under `caffeinate -is` so the machine does not idle-sleep mid-traversal. It does not survive a reboot; relaunch with the command recorded above.

**Power note:** at the time of writing the machine was on battery with about 14 hours remaining against a 46-hour job. A run this long needs mains power.

### The source's error page is now classified, not guessed at (2026-09-21 17:45Z)

The run halted a second time, at page 340, with the same `results table headers not found` (exit 3). Characterising the body settled what it actually is: HTTP 200, 5,324 bytes, title `Results - Find My Car`, no results table at all, and the source's own **“Error: No Results Found”** text in its place. A sweep of pages 338–500 minutes later returned 20 rows each, page 340 included — a moving bad window of a few minutes, the same fault already recorded for FRGNREC in `docs/SOURCES.md`.

Retrying blindly would have worked but would have kept calling an upstream blip a schema change. The collector now tells them apart:

- `ingestion/cpd.py`: `NO_RESULTS_MARKER` and `class TransientSourceFault(ParseError)`. `parse_results` raises it when a table-less page carries the source's own wording, and plain `ParseError` for markup broken any other way. Subclassing `ParseError` keeps every older caller failing closed.
- `import_cpd`: on **page 1 of a run that has never seen a row**, `No Results Found` is the honest answer to a search matching nothing, so the run finishes `complete` / `no_results`. Deeper pages were reached by following a Next link, so the same answer there contradicts that link and is a fault. Resumed runs carry `rows_seen > 0` and are never misread as empty. The run-level handler records `failed` / `source_fault`, ahead of the `ParseError` handler because it is a subclass.
- `ingestion/cli.py`: maps it to **exit 5**, the existing transient code, so a supervisor waits and retries the same page rather than abandoning a multi-day traversal. Exit 3 stays reserved for a genuine contract change.
- `tests/test_cpd_parser.py`: `SourceErrorPageTests`, three tests on a synthetic reproduction of the observed page — that it is reported as transient, that it still fails closed for callers that only catch `ParseError`, and that a genuinely broken page is **not** excused as transient.

The driver keeps its four-attempt exit-3 retry as a backstop for table-less pages without the marker.

**Verified in production:** the relaunched run passed page 340 and, at the time of writing, stands at **page 363, 7,376 rows**, span 1991-08-29 → 2026-09-20, with the driver alive under `caffeinate -is` and appending to `data/research/crawl.log`.

### Verification

Python **266 tests pass** (263 + three `SourceErrorPageTests`); frontend/API **143 tests pass**; `npm run build` passes.

### Next exact action

Unchanged: let the crawl finish, then geocode and verify actual loaded date bounds against the advertised count before publishing any completeness claim. The per-chunk geocode keeps the map current meanwhile, so no manual pass is needed while it runs.

Rate re-measured over a three-minute sample of the settled run at 17:50Z: **32 pages in 180 s, 5.63 s per page**, slightly faster than the 6.0 used above. From page 416 that leaves 27,465 pages, about **43 hours** — finishing roughly **2026-09-23 13:00Z**. Treat every such figure as an estimate: it assumes no long outage and no repeat of the bad windows at pages 85 and 340, each of which cost about half an hour before the fix.

### Overnight stall: the lid, not the source (2026-09-22 05:55Z)

The run was left alone from 17:50Z. At 05:36Z it stood at **page 597, 11,956 rows** with status `failed` / `request_failed` and three consumed failure strikes. The source was never the problem — the moment the machine was awake the collector resumed on its own and advanced 597 → 610 between two consecutive read-only queries.

What the log showed:

```
chunk 1 exit=5 page=597 ... elapsed=0.5h   (20:55Z)
chunk 2 exit=5 page=597 ... elapsed=0.5h   (23:35Z)
chunk 3 exit=5 page=597 ... elapsed=0.6h   (03:04Z)
```

Three chunks, hours apart in wall clock, all reporting well under an hour elapsed and all stuck on the identical page. Two things were wrong, and both are now fixed in `data/research/crawl_driver.py` (ignored, so this entry is the record of it):

- **`elapsed` measured the wrong clock.** `time.monotonic()` stops while macOS sleeps, so it reported awake time only — 0.6 h after roughly ten hours of wall clock. The driver now tracks both and logs `elapsed=Xh awake / Yh wall`. The gap between the two figures *is* the suspended time, which makes this failure self-evident in the log instead of requiring a diagnosis.
- **Failure strikes never cleared while progress was being made.** `failures` reset only on a clean exit 0, and a clean 500-page chunk needs about 47 minutes of uninterrupted awake time. A machine that sleeps and wakes therefore accumulates strikes it can never clear, and at twelve the driver abandons a perfectly healthy run. Counting is now progress-aware: `failures = 1 if advanced else failures + 1`, keyed on whether `committed_page` moved, with the same treatment for the exit-3 schema-fault counter. The guard still stops a run that genuinely cannot advance.

**Correction to the earlier power note.** "Closing the lid pauses the run" was too kind. `caffeinate -is` blocks idle sleep but **not** lid-close sleep, so the observed cost of a closed lid was: ~11.7 h of wall clock producing about 172 pages, three of twelve failure strikes consumed with no way to clear them, and battery from **81% down to 32%**. Nothing was lost — every page is committed atomically with its cursor, and the run resumed from page 597 exactly — but the traversal does not progress meaningfully with the lid shut.

An unattended multi-day run on this machine needs **mains power and the lid open**. `caffeinate` alone is not sufficient.

**Restart verified.** Driver stopped, orphaned collector killed so it released the advisory lock, relaunched under `caffeinate -is`. `recover_abandoned_runs` relabelled the killed run `partial` / `interrupted` under the lock and `find_resumable_run` continued the same run id rather than starting over — `RESUMABLE_STATUSES` includes `running` precisely for this. Resumed at page 653 and measured **5.63 s/page** over 90 s, unchanged.

### Current position

**Page 671 / 27,881 (2.41%), 13,620 rows**, span 1991-08-29 → 2026-09-20, run `979e18b8`. About **42.5 hours of awake time** remain. Battery was 32% and discharging at the time of writing, so that figure is unreachable without mains power.

### The map was lagging the database, and why (2026-09-22 08:55Z)

`/api/summary?types=TOW,PVTTOW` reported **13,581 rows but only 2,147 mapped (15.8%)**. The collection was fine; the block-centroid pass had simply not run since the relaunch.

The per-chunk geocode was gated on `proc.returncode == 0`. Two problems with that, both the same mistake as the failure counter:

- A chunk that collected 200 pages and then hit a transient fault geocoded none of them.
- A clean exit needs a full 500-page chunk, about 47 minutes of uninterrupted awake time, which had not happened once since the relaunch.

It is now gated on the same `advanced` signal — did `committed_page` move — so any chunk that collected anything geocodes it. A manual pass brought the backlog current: **16,896 records assigned, 589 unmapped, 406 unmatched blocks**, taking TOW+PVTTOW to **13,487 of 13,760 mapped (98.0%)**. The pass is local SQL over the existing centroid table, no network, and idempotent.

Driver restarted so the change is live; the same run `979e18b8` resumed at page 700, 13,956 rows.

### Power: the run will not survive the next two hours

At 08:51Z the battery read **26%, 1:45 remaining**, from 81% at 17:50Z the previous evening. Between 05:55Z and 08:51Z — about three hours of wall clock with the lid shut — the traversal advanced **671 → 690, nineteen pages**.

At 5.63 s/page awake, the remaining 27,181 pages need roughly **42.5 hours of awake time**. That is not reachable on battery, and it is not reachable with the lid closed. The collector will stop when the machine does; nothing will be lost, and the restart command below resumes the same run from its committed cursor.

```bash
cd /Users/qaxlaptop567423/Documents/chicago_stolen_car
nohup caffeinate -is python3 -B data/research/crawl_driver.py >> data/research/crawl.log 2>&1 < /dev/null &
tail -5 data/research/crawl.log
```

Do **not** pass `--refresh`; it starts a new run at page 1.

### A bad window has a second shape (2026-09-22 09:05Z)

The relaunched run halted at **page 745, 14,816 rows** with exit 3 and a message the new classification does not cover: `a page with no rows still offers a next page` (`ingestion/cpd.py:460`). Headers parsed, the row set was empty, and pagination still offered page 746.

A read-only two-request probe minutes later returned the familiar **5,324-byte `No Results Found`** page for both 745 and 746, correctly raising `TransientSourceFault`. Same outage, two presentations — the table-less error page, and a results page with intact chrome but no rows.

**Deliberately left as exit 3.** A next link implies more data, so an empty row set beside one is contradictory, and a schema change that broke only the row selector while pagination kept rendering would look identical. Reclassifying it as transient would trade the fail-visibly rule for convenience. The layering is already right:

- exit 5 for the unambiguous error page — retried with capped backoff, effectively indefinitely
- exit 3 for the ambiguous empty-with-next — four retries at five-minute intervals (20 minutes of cover, against observed windows of a few minutes), then a visible hard stop

The dual-clock logging earned its place immediately: `elapsed=0.1h awake / 0.1h wall` on that chunk proved the halt was a genuine source fault and not another sleep artefact.

No code change. The driver logged `unparseable page 1/4, retrying in 300s` and is handling it.

### All three driver fixes verified in production (2026-09-22 22:20Z)

Thirteen hours after the last entry, with the machine asleep for nearly all of it, the log is the evidence:

```
chunk 1 exit=3 page=745 rows=14816 ... elapsed=0.1h awake / 0.1h wall   (08:57Z)
chunk 2 exit=5 page=745 rows=14816 ... elapsed=0.2h awake / 8.6h wall   (17:27Z)
transient failure 1 (exit 5), sleeping 60s
chunk 3 exit=5 page=746 rows=14828 ... elapsed=0.3h awake / 13.4h wall  (22:14Z)
transient failure 1 (exit 5), sleeping 60s
```

- **Dual-clock logging.** `0.3h awake / 13.4h wall` states the problem outright: eighteen minutes of actual collection in thirteen and a half hours. No diagnosis needed.
- **Progress-aware strike counting.** Chunk 3 advanced 745 → 746 and logged `transient failure 1`, not 2 — the counter reset on progress exactly as intended. Under the old code this streak would be climbing toward the twelve-strike hard stop while the run was demonstrably healthy.
- **Geocode on progress.** TOW+PVTTOW is now **14,496 of 14,712 mapped (98.5%)**, up from 13,487 of 13,760 with no manual pass run. The automatic geocode fired on the chunk that advanced.

The exit-3 fault at page 745 also cleared on its own: chunks 2 and 3 are exit 5, so the empty-page-with-next shape passed and what remains is ordinary network-unreachable-on-wake.

**Correction to the previous entry.** It predicted the battery would die within about 36 minutes. It did not — 21% → **19% over thirteen hours**, because a sleeping machine barely draws. The estimate wrongly assumed continuous awake operation. The practical consequence is the opposite of what that implied: the run is still alive and will not stop on its own, it simply is not progressing. Thirteen hours produced **one page**.

### Current position

**Page 746 / 27,881 (2.68%), 14,828 rows**, span 1991-08-29 → 2026-09-20, run `979e18b8` alive under `caffeinate -is`. Roughly **42.4 hours of awake time** still required. Battery 19%.

Nothing further can be done from this end: the collector, its supervisor and the map pipeline are all behaving correctly, and the only remaining constraint is mains power with the lid open.

### Page 800: the same fault, and what it tells us (2026-09-22 22:30Z)

Chunk 4 advanced **746 → 800 (54 pages, 1,062 rows)** and halted on `a page with no rows still offers a next page` — the same shape as page 745. The driver logged `unparseable page 1/4`, the counter having reset on progress, which is the new behaviour working for the second time.

A read-only probe found pages **800 and 801 both serving the 5,324-byte `No Results Found` document**, exactly as 745 and 746 did. This makes the relationship between the two shapes clear: the empty table with intact pagination is the **leading edge** of a bad window, and the full error page is the same outage moments later. The stricter exit-3 treatment of the first shape is therefore earning its keep — it catches the degradation before the source stops answering entirely.

Clean-collection bursts before a bad window have run 84, 257, 45 and 54 pages. Too variable to blame sustained sequential requests, so the 2-second delay stays as it is. Recorded in `docs/SOURCES.md` as an open observation rather than a cause.

### Position at battery exhaustion

**Page 800 / 27,881 (2.87%), 15,890 rows**, span 1991-08-29 → 2026-09-20, run `979e18b8`. Battery **12%, under an hour**, now draining quickly because the machine is finally awake and collecting. Roughly **42.2 hours of awake time** remain.

### Mains power, and two throughput defects it exposed (2026-09-22 23:00Z – 2026-09-23 00:25Z)

The machine was plugged in and the traversal resumed immediately: page 800 → 917 in one chunk.
Running at full speed for the first time made two problems visible that a sleeping machine had
been hiding.

**1. The per-chunk geocode pass was O(the entire dataset).** `_ASSIGN` in `ingestion/geocode.py`
had no guard against rewriting rows that were already correct, so every invocation rewrote every
mapped row — roughly 450,000 of them, each with two correlated subqueries and an index update —
to store the values it already held. That was harmless when geocoding ran once after an import.
It stopped being harmless when the driver started running a pass per advancing chunk, where only
the few thousand rows collected since the last pass can possibly need a position.

Measured: a pass was still running after **17 minutes** and was killed, versus **1.5 seconds**
after the fix on the same 465,000-row database. The pass holds `BEGIN IMMEDIATE` throughout and
the driver waits on it, so the traversal was blocked for the whole of that time.

| | Before | After |
| --- | ---: | ---: |
| Geocode pass, live database | >17 min (killed) | **1.51 s** |
| Rows rewritten on a repeat pass | ~450,000 | **0** |

The guard uses null-safe `IS NOT`, so unmapped rows are still picked up and a row whose centroid
genuinely moves is still repositioned. Two tests pin both halves: `test_a_repeat_pass_rewrites_nothing`
and `test_a_moved_centroid_still_repositions_an_existing_row`. `records_assigned` now counts rows
actually changed rather than rows currently mapped — a repeat pass reports 0, not the whole table.

**2. Interpreter startup blocked for an hour.** Every new Python process hung, including the
collector's own chunk subprocess, which sat for ~54 minutes with no socket and no database handle
open. Timed: `python3 -c "print('hello')"` took **0.02s user, 0% CPU, 1:00:26.70 total** — pure
I/O wait, not computation. `python3 -S` and `python3 -s` both returned instantly, placing the
block in the per-user site directory (449 entries, plus an `easy-install.pth` adding an unrelated
project path). It cleared on its own.

The collectors are standard library only, so the driver now runs them with `-s` and skips that
directory entirely. Whatever state it gets into is no longer this traversal's problem. The driver
also logs any geocode pass over 60 seconds, because a slow pass is a stall and should not be
silent.

**Correction: the "roughly 42 hours remaining" figure repeated in the entries above is wrong.**
It came from a 4.82 s/request measurement taken at shallow depth with a 1.5-second delay, and was
never re-measured once the traversal got deep. Measured directly at page ~900:

- 7-minute sample: 34 pages / 420 s = **12.4 s per page**
- chunk 5, independently: 117 pages / 1,498 s = **12.8 s per page**

Both were taken during collection and before the geocode pass started, so neither is inflated by
it. At ~12.6 s per page the remaining 26,957 pages need about **94 hours** of awake collection,
not 42. Whether the cost is flat or grows with offset depth is still open — early chunks suggest
3–7 s per page, but the one-decimal `elapsed` in the old log format is too coarse to be evidence.
A bounded depth probe is running; until it reports, treat 94 hours as a figure measured at the
current depth rather than a constant.

**The probe has since reported, and 94 hours is wrong too. See "Page cost grows with offset
depth" below — the real figure is 23–30 days, and the useful stopping point is far earlier.**

## Page cost grows with offset depth (2026-09-23)

The bounded read-only probe fetched three consecutive pages at each of three depths, 3-second
delay, aggregate output only. Medians of the three, source time excluding the client delay:

| Depth | Median page time |
| ---: | ---: |
| page 10 | 8.24 s |
| page 900 | 14.31 s |
| page 5,000 | **38.39 s** |

**4.7x from page 10 to page 5,000.** Every page returned a full 20 rows and ~21 KB, so this is
not the source thinning out — it is ordinary `OFFSET n` cost, where the server walks n rows to
discard them before returning the twenty that are wanted. It grows roughly linearly with depth:
`t(p) ≈ 8.2 + 0.0060·p` fits all three points within 5%.

The probe ran while the collector was working, so both were competing for the same source. Its
numbers are about 30% hotter than production measures at the same depth (10.6 s of source time
observed at page 924 against 13.8 s modelled), which gives a calibrated lower bound alongside the
probe's ceiling. Estimates below are stated as that range; neither end is a schedule.

### What this costs

| From page 952 to | Pages | Calibrated | Probe ceiling |
| --- | ---: | ---: | ---: |
| all dated rows collected (12,126) | 11,174 | **119 h — 4.9 days** | 154 h — 6.4 days |
| end of traversal (27,881) | 26,929 | **560 h — 23.4 days** | 728 h — 30.3 days |

So the committed 94-hour figure is wrong by roughly six-fold at the far end. The deepest page
would take about three minutes on its own.

**These are clean-page costs and exclude time lost to bad windows.** The source stalls for
minutes at a time (see "Intermittent unparseable pages" in `docs/SOURCES.md`), and the driver
answers with backoff, so real throughput is lower than any per-page figure implies. Measured
end to end across pages 952 → 1,724 on the night of 2026-09-23, a 5.5-hour stretch:
772 pages in 19,903 s = **25.8 s per page effective against 16.2 s clean, an overhead of
1.59x**.

| From page 1,724 | Clean-page cost | At the converged 1.59x |
| --- | ---: | ---: |
| all dated rows collected (12,126) | 6.0 days | **9.5 days** |
| end of traversal (27,881) | 29.3 days | **46.6 days** |

Do not quote the clean figures as end-to-end estimates; that is how the 42-hour and 94-hour
mistakes were made.

**The cumulative multiplier converges; short windows do not.** Separating the two settles what
three earlier revisions of this entry got wrong:

| Cumulative from page 952 | Span | Pages | Effective | Clean | Overhead |
| --- | ---: | ---: | ---: | ---: | ---: |
| → 1,324 | 2.0 h | 372 | 19.4 s | 15.0 s | 1.29x |
| → 1,496 | 3.9 h | 544 | 25.8 s | 15.5 s | 1.66x |
| → 1,593 | 4.5 h | 641 | 25.0 s | 15.8 s | 1.58x |
| → 1,724 | 5.5 h | 772 | 25.8 s | 16.2 s | **1.59x** |

| Half-hour window | Span | Pages | Effective | Clean | Overhead |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1,510 → 1,593 | 0.5 h | 83 | 22.1 s | 17.5 s | 1.26x |
| 1,593 → 1,666 | 0.5 h | 73 | 26.0 s | 18.0 s | 1.45x |
| 1,666 → 1,724 | 0.5 h | 58 | 33.9 s | 18.4 s | 1.85x |

The cumulative has settled at **1.58–1.59x** across its last three readings. Half-hour windows
over the same stretch swing **1.26x–1.85x**, because a window that ends mid-episode reads high
and one that ends mid-burst reads low. **Project from the cumulative; treat any single short
window as noise.**

Recording how this entry got here, since the sequence is the actual lesson. First it read the
multiplier rising (1.21x → 1.27x → 1.66x) and called three moves in one direction a pattern
rather than noise. The next sample fell to 1.58x, so it was rewritten to say the figure was not
converging in either direction — an overcorrection made on one downward move. With enough
baseline both claims are wrong in the same way: every sample so far had been too short. The
cumulative was converging all along, and the short-window scatter was never evidence about it.
Any effective rate quoted here should name its page span and wall-clock window, so the next
reader can tell how much baseline is behind it.

### The traversal reaches the wanted data long before the end

`TOW` and `PVTTOW` are the only types that carry an event date at all (recorded above under the
2026-09-21 audit, and confirmed by this run: of 18,878 rows collected, 18,758 are dated and all
but one of those are TOW or PVTTOW). Sorted `TOW_DATE ASC`, the dated rows come first. Their
184,848 + 57,661 = **242,509 rows are 12,126 pages**, and everything after that is undated.

That makes page ~12,126 a natural completion point for the project's stated goal. The 15,755
pages after it cost a further **18–24 days** and yield only records with no date — which cannot
be placed on the time axis or the month chart, and whose largest type, STLVEH at 178,530, is
already covered more fully by the 447,609 official motor-vehicle-theft rows in the database.

Row density is heavily skewed toward the recent end, which is worth knowing before reading the
map mid-run:

| Collected | Rows | Event dates covered |
| --- | ---: | --- |
| pages 1–952 | ~19,000 | 1991-08-29 → 2023-03-29 (31.6 years) |
| remaining dated pages | ~223,000 | 2023-03-29 → 2026-09-20 (3.5 years) |

### Per-type partitioning was evaluated and rejected

Splitting the traversal by record type keeps the same ~27,816 total pages but makes every offset
shallower, the deepest being PVTTOW's 9,243 rather than 27,881. That is a real saving — TOW and
PVTTOW as separate runs come to 87–113 h against 119–154 h for reaching the same point on the
blank search, so about a day and a half.

It is not worth taking, for three reasons:

- **It is one-way.** `find_resumable_run` (`ingestion/db.py:223`) considers only the *latest* run
  for a source, so only one unfinished CPD run can exist. Switching scope needs `--refresh`,
  which starts at page 1 and leaves the old cursor unreachable for good. 952 pages of position
  would be discarded to save a day and a half.
- **It loses rows.** The 2026-09-21 audit found the ten type counts summing to 556,180 against a
  blank search of 557,590 — about **1,410 rows that appear in the blank search under no type**.
  A per-type plan cannot collect them.
- **It cannot be interleaved.** Pausing one type to run another is exactly the scope-aware resume
  that `docs/VALIDATION.md` does not claim, and the code confirms is absent.

The run therefore continues unchanged. No strategy switch has been made.

### The stalls are the source throttling this client, not a bad offset (2026-09-23 04:21Z)

Throughput appeared to be collapsing: 30-minute page counts fell 90, 116, 91, 75, 68, 23, 22
across four hours. Read as a cumulative average that is a 3.7x monotonic decline, and the
obvious response is to back off the 2-second delay. **That reading was wrong, and acting on it
would have thrashed a healthy run.**

A read-only probe requested the collector's exact URL shape (blank search, `sortdir=ASC`) at a
shallow page, at the pages the driver was failing on, and at one page beyond, while the driver
was still failing on them:

| page | secs | rows | `active_page` |
| ---: | ---: | ---: | ---: |
| 12 | 4.31 | 20 | 12 |
| 1,437 | 22.32 | 20 | 1,437 |
| **1,438** | 15.38 | 20 | 1,438 |
| 1,439 | 10.93 | 20 | 1,439 |
| 1,440 | 8.45 | 20 | 1,440 |
| 1,460 | 12.38 | 20 | 1,460 |

Three things follow, and they rule out the explanations that looked likely:

- **The source is not generally degraded.** Page 12 answered in 4.31 s against the 8.24 s
  shallow baseline — faster than when the depth probe ran.
- **There is no bad offset window.** Every page the driver could not get returned 20 rows with
  the correct `active_page`, at costs matching the depth model.
- **The difference is the client, not the page.** At the same minute, on the same offsets, a
  fresh short-lived client was served normally while the six-hour-old sustained one was not.

The failing chunks time out rather than receiving an error page: chunks 22 and 23 each ran
**4m42s ≈ 282 s** and committed nothing, which is `--retries 3` × `--timeout 90` plus delays.
The responses are being stalled, not refused. Depth compounds this — at page 1,500 each request
occupies the source ~17 s against ~8 s at page 300, so the same request rate is roughly double
the server-side work it was earlier in the run, which is the likeliest reason the stalls began
when they did.

**The backoff already handles it.** After the failures at page 1,437 the run recovered on its
own and advanced 1,437 → 1,496 in 16 minutes — **16.2 s per page**, clean speed for this depth.
The behaviour is episodic throttling with recovery, not a ratchet. A cumulative average taken
across an episode boundary is what made it look terminal.

No change was made to the delay or the driver. The evidence that would justify slowing down is
a *sustained* fall in the clean-page rate between episodes, which has not been observed; the
current 2 s sequential delay with capped backoff is already the polite-collection posture the
project requires, and the source's own recovery confirms the backoff is answering correctly.
Note that the probe requests above share this machine's address with the collector, so they are
not perfectly independent of what they measure — but 15 requests cannot account for a four-hour
pattern driven by thousands.

### The lid closed again: 22.6 of 33.1 hours lost to sleep (2026-09-23 18:05Z)

The driver logs awake time and wall time side by side, and two consecutive chunks show the
failure exactly:

```
07:57:23Z  chunk 38  page=2142  elapsed=10.0h awake / 23.1h wall
17:57:19Z  chunk 39  page=2221  elapsed=10.5h awake / 33.1h wall
```

Ten hours of wall clock bought **half an hour** of collection. Over the driver's whole life the
duty cycle is **10.5 h awake / 33.1 h wall = 32%**; 22.6 hours have been lost to sleep. This is
the same fault recorded under "Overnight stall: the lid, not the source" and "Power: the run
will not survive the next two hours" — `caffeinate -is` holds off idle sleep but does not
survive a closed lid. Nothing is corrupted: the run resumes from its committed page, and
`first_seen_at` is never rewritten on replay (`ingestion/db.py:98-127` omits it from the
`DO UPDATE SET` list). The only cost is time, and it is now the single largest cost in the
project.

### The page-cost model was measured cold; the collector runs warm

Grouping `first_seen_at` reveals one distinct timestamp per page of 20 rows, so the interval
between them is the true per-page cost. Over 2,244 pages the collector's real distribution is:

| interval | pages | |
| --- | ---: | --- |
| ≤ 8 s | 382 | 26% |
| 9–15 s | 697 | 47% |
| 16–30 s | 351 | 23% |
| 31–120 s | 38 | 3% |
| > 120 s | 28 | 2% — the stall episodes |

**Mean 14.8 s/page, median 9.0 s.** Against this, a fresh read-only probe run minutes later at
comparable depth measured 4.49 s at page 12, **28.85 s at page 2,240**, 22.11 s at 2,400 and
38.77 s at 6,000 — while the collector was committing pages 5.6 s apart at page 2,220 in the
same minute.

Every "clean-page cost" in this document above was measured with a short-lived probe client. A
cold client pays a cost the collector's warm, sequential session does not, so the published
decomposition — clean 21.5 s/page inflated 1.59x by stalls — was miscalibrated. The honest
statement is the inverse: **the typical page is fast (median 9 s) and stalls plus depth account
for nearly all of the cost.** This is not a short-window artefact; it is 2,244 pages, the whole
run.

What it does *not* change much is the projection, because that was always anchored on the
driver's own throughput rather than on the probes: 2,266 pages in 10.5 h awake is **16.7 s/page
all-in**, which is 1.54x the cold-probe curve `4.4 + 0.0057·p` at the run's mean depth. Carrying
that factor forward:

| From page 2,266 | Awake time | Wall clock at 32% duty |
| --- | ---: | ---: |
| all dated rows collected (12,126) | 8.0 days | **25.1 days** |
| end of traversal (27,881) | 41.1 days | **129.7 days** |

**Sleep, not throttling, is now the schedule.** Keeping the machine awake on mains is worth
about **17 days** on the page-12,126 target alone.

### The site now says the backfill is mid-flight (2026-09-23 19:35Z)

The operator asked why the site showed ~1k TOW records. The counts were right; the page simply
never said that CPD collection was still running and loads oldest records first, so a viewer
reading PVTTOW 53,725 against TOW 1,548 would reasonably conclude Chicago barely tows cars.

`buildWarnings` covered `partial`, `failed` and `unavailable` but not `importing`, so a source
actively backfilling produced no coverage warning at all. Added two, in `server/catalog.ts` and
wired in `server/meta.ts:237-252`:

- generic, for any importing source — coverage is still moving and these counts will change;
- CPD-specific — the backfill loads oldest records first, so recent tows are underrepresented
  and record-type counts are provisional until it finishes.

The ordering claim is true of the blank ASC traversal and is commented as needing revision if a
descending backfill is ever added. Verified live: `/api/meta` went from 8 warnings to 10, and
the UI renders them through `src/components/WarningList.tsx`. The API contract in `docs/API.md`
was updated to match. The existing "still reports importing while a run is heartbeating" test
now asserts both strings. **268 Python tests, 143 TypeScript tests, clean `tsc --noEmit`.**

The API server runs `npm start` (`tsx server/index.ts`, no watch), so it was restarted to pick
this up; it logs to the ignored `data/server.log`.

Then the same gap one layer up: `WarningList` is a `<details>` closed by default, so the new
text only appears after a click, and the always-visible `CoverageStrip` was rendering the live
traversal as `Partial import: … — importing`. "Partial" is the word for a run that *stopped
short*, which is the opposite of what is happening. Extracted the sentence into a pure
`coverageDetail()` in `src/lib/sources.ts` that keeps importing and partial in separate clauses,
with `src/lib/sources.test.ts` (9 cases) pinning the distinction. Verified against live meta:

```
Still importing: Chicago Police Find My Car vehicle search — these totals are
still rising and per-type counts are provisional.
```

**152 TypeScript tests (was 143), 268 Python tests, clean `tsc --noEmit`, `npm run build` ok.**
Live meta at the time of writing: 504,422 records dated 1991-08-29 → 2026-09-20; crimes `ready`
at 447,609; CPD `importing` at 56,830.

### The ETA table above is wrong by ~4x (2026-09-24 00:45Z)

The table at "From page 2,266" does not follow from the rate in its own paragraph. That
paragraph measures **16.7 s/page all-in**; 9,860 pages at 16.7 s is 45.7 h — **1.9 days**, not
the 8.0 days the table prints. The 27,881 row is off by more. Treat both rows as void.

Recomputed from the ledger rather than carried forward. `first_seen_at` is written once per
`commit_page` and never updated on replay, so the intervals between consecutive distinct values
*are* the per-page cost — 2,935 of them, the whole run:

| | seconds | |
| --- | ---: | --- |
| wall elapsed | 201,352 | 55.9 h |
| actually collecting (gaps < 120 s) | 33,333 | 9.3 h |
| throttle stalls (120 s – 30 min) | 11,984 | 3.3 h |
| **machine asleep (8 events)** | **156,039** | **43.3 h — 77% of the run** |

That gives **11.4 s/page clean, 15.4 s/page awake** (collecting + stalls) and 68.6 s/page all-in,
at a **22.5% duty cycle**. The awake figure agrees with the 16.7 s/page the earlier paragraph
measured; only the arithmetic downstream of it was wrong.

**Depth does not penalise the traversal**, which the old projection assumed it would. Mean clean
cost per 400-page bucket: 6, 6, 12, 16, 16, 12, 11, 7 s. It rises mid-run and comes back down —
that is source load, not offset cost. Extrapolation beyond page ~2,950 is therefore unverified
but has no observed trend against it.

| From page 2,958 | Pages | Awake time | Wall clock at 22.5% duty |
| --- | ---: | ---: | ---: |
| all dated rows collected (12,126) | 9,168 | **1.6 days** | 7.3 days |
| end of traversal (27,881) | 24,923 | **4.4 days** | 19.7 days |

Sleep remains the schedule: keeping the machine awake is worth **5.7 days** on the page-12,126
target and 15 days on the full one.

**The lid closed again.** Contrary to what was reported earlier in this session, the machine was
not awake continuously after 17:54Z. It slept **20:18:49Z → 00:31:10Z, 4.2 h**, resuming twelve
minutes before this was written. Eight sleep events so far:

```
2026-09-21T17:56:57Z → 2026-09-22T05:36:29Z  11.66 h
2026-09-22T05:38:24Z → 2026-09-22T08:44:01Z   3.09 h
2026-09-22T08:57:13Z → 2026-09-22T18:41:36Z   9.74 h
2026-09-22T18:41:36Z → 2026-09-22T22:16:13Z   3.58 h
2026-09-22T22:57:20Z → 2026-09-23T00:20:14Z   1.38 h
2026-09-23T08:12:49Z → 2026-09-23T14:05:07Z   5.87 h
2026-09-23T14:05:38Z → 2026-09-23T17:54:35Z   3.82 h
2026-09-23T20:18:49Z → 2026-09-24T00:31:10Z   4.21 h
```

### Current position

**Page 2,958 / 27,881 (10.6%), 59,020+ rows seen**, run `979e18b8` running, driver PID 46784
alive, last page committed 5 s before this was written. Span **1991-08-29 to 2026-09-20**; the
ascending front sits at **2024-01-17**. Suites: **268 Python, 152 TypeScript**.

The run advances in bursts separated by source stalls of one to three chunks; the driver's
failure counter resets on progress, so these do not accumulate toward the abandon threshold.
At the time of writing chunks 39 and 40 both exited 5 with no progress and the driver was in
its 120 s backoff — normal episodic behaviour, not a fault.

**The record-type split is expected, not a bug.** The database holds PVTTOW 41,886 against TOW
1,511, which looks wrong beside the source's own totals (PVTTOW 184,848 / TOW 57,661). The two
types occupy different eras — roughly 97% of TOW records are 2024 or later — and an ascending
traversal whose front is still in 2023-10 has not reached them. The counts fill unevenly and
converge only near the end. `/api/summary?types=TOW,PVTTOW` correctly combines them.

Geocode coverage checked mid-run at page 1,666: of 30,692 CPD rows settled longer than the
current chunk, **369 are unmapped — 98.8% mapped**. The remaining gap is entirely rows waiting
on the next geocode pass, which runs after any chunk that advances.

**Careful with recency filters against this database.** Timestamp columns store ISO-8601 with a
`T` and a trailing `Z` (`2026-09-20T18:17:37Z`), while SQLite's `datetime('now')` returns
`2026-09-23 04:47:34`. `'T'` sorts above `' '`, so a raw `first_seen_at > datetime('now', …)`
matches **every row bearing today's date** regardless of time. Wrap the column —
`datetime(first_seen_at) > datetime('now', …)`. Uncorrected, that filter reported 14,629 rows
collected in 40 minutes against a true rate near 1,460 and put mapped coverage at a misleading
95.3%. Application code is unaffected: `server/meta.ts:182` builds its cutoff with
`toISOString()` and strips milliseconds, so it compares like with like.

Restart, if the driver is ever stopped (no `--refresh` — it would restart at page 1 and discard
the rows already collected):

```bash
cd /Users/qaxlaptop567423/Documents/chicago_stolen_car
nohup caffeinate -is python3 -s -B data/research/crawl_driver.py >> data/research/crawl.log 2>&1 < /dev/null &
tail -5 data/research/crawl.log
```

`caffeinate -is` does not survive a closed lid. For the run to make its estimate the machine
must stay on mains **with the lid open**, or with sleep disabled outright
(`sudo pmset -a disablesleep 1`, reverted with `0` when the run finishes).

**This restart command is the standalone driver, not the packaged one.** `crawl_driver.py` has
no dated/undated boundary check, reads the source's latest run of any scope rather than the one
it supervises, and treats exit 6 (another collector holds the lock) as transient. The boundary
pause and the scope-filtered progress line arrive only with `ingestion traverse`, which
supersedes it — the supervisor has to be swapped for them to apply:

```bash
# Stop the standalone driver first; the collector releases the source lock on exit.
cd /Users/qaxlaptop567423/Documents/chicago_stolen_car
nohup caffeinate -is python3 -B -s -m ingestion traverse --sortdir ASC >> data/research/crawl.log 2>&1 < /dev/null &
```

Resume is by scope and lives in the collector, so this continues run `979e18b8` from its stored
cursor exactly as the standalone driver would; no `--refresh` here either. A TOW-only pass is a
separate matter: it must be started with `--refresh`
(`python3 -B -s -m ingestion traverse --type TOW --sortdir DESC --refresh`, see `docs/SOURCES.md`),
or the 2026-09-20 sample `fcd03a08` is resumed from page 2; and it can only run while **no** other CPD
collector holds the lock, so the blank traversal must be stopped or finished first.

Next task: keep the traversal awake toward page 12,126, at which point both tow types are
complete — **1.6 days of awake time from page 2,958**, or 7.3 days of calendar time if the 22.5%
duty cycle continues. Whether to spend a further **2.8 days awake / 12 days wall** on the undated
tail is an open question for the operator and **must not be decided by letting the run drift into
it** — under the standalone `crawl_driver.py` now supervising the run, the traversal will cross
page 12,126 and keep going unless stopped. The automatic pause at that boundary exists only in
`ingestion traverse`, so it does not protect this run until the supervisor is swapped as
described above.

The earlier figures (8.0 / 25 / 33 / 105 days) were an arithmetic error downstream of a correct
rate; see the recomputation above. The decision is roughly four times cheaper than it looked,
which is an argument for finishing the whole traversal rather than stopping at 12,126 — but it
is still the operator's call, and it has not been made.

## Why municipal tows read low; backfill frontier and scope-aware resume (2026-09-24)

Branch `feat/backfill-frontier`, worktree `../chicago_stolen_car-frontier`. The operator asked why
TOW is so far below PVTTOW and STLVEH. Planning and coordination ran on Opus 5.5; the code was
written by `claude-opus-5` agents at high effort and then went through adversarial review and
fixes. The live `ingestion/` and `data/vehicles.sqlite` were never written; all checks ran on a
read-only snapshot in `/tmp`.

**Verdict: the collected TOW data is correct.** At 2026-09-24T04:03Z the live run `979e18b8` was
at page 4,181, its front near 2024-07-16, holding TOW 1,851 and PVTTOW 80,359.
- *Classification is exact.* A TOW-only upstream probe counted 1,612 TOW rows dated on or
  before 2024-02-29; the database held 1,610 of them (99.9%).
- *The oldest-first traversal has not reached the TOW years.* Roughly 97% of the source's
  ~57.7k TOW rows are dated 2024 or later: about 1.6k up to 2023, 4.5k in 2024, 27.8k in 2025,
  23.8k in 2026.
- *The source keeps little old TOW.* It holds 252 TOW rows for 2023, while the Inspector
  General counts ~81k City impoundments that year. Even when finished, expect ~57.7k TOW
  against ~185k PVTTOW.
- *STLVEH is a different population*: 447,609 rows from the Crimes dataset, 2001–2026.

The detail is in `docs/SOURCES.md`, and the site now explains it in the methodology panel.

### What changed

M1, the site:
- `/api/meta` gains `sources[].backfill` (`inProgress`, `order`, `frontierDate`,
  `coveredTypes`).
- Status comes from the coverage run, which is the latest broad-scope run.
- The backfill warning stays while a chunk has failed or its heartbeat has gone stale.
- `source_fault` and `no_results` are now public reason codes.

M1, the UI:
- The coverage strip names the front.
- The monthly chart shades the months not yet collected and carries a text equivalent.
- All-type bars use a neutral colour.
- The methodology panel adds a "Why municipal tows (TOW) look low" section.

M2, the collector:
- Resume is by record-type scope.
- The cursor gains `frontier_date`, `last_page_rows`, `last_page_dated_rows`, `repeats`,
  `already_held`, `counted_from_page` and `dormant_gaps`, and the per-page log reports
  re-served rows (D1, D7).
- `--reset` retires every run of the source.
- `python3 -B -s -m ingestion traverse` supersedes `data/research/crawl_driver.py`. It adds a
  scope-filtered state read (D6), the dated-boundary pause (ASC only), SIGINT/SIGTERM
  handling, and `--refresh` applied to the first chunk only.

The research probes' date sort (D4) is fixed locally; those files are ignored and not
committed. The mis-dated depth table and the stale forecast (D5) are corrected in
`docs/SOURCES.md`.

### Verification

- Python: `python3 -B -m unittest discover -s tests -p 'test_*.py' -q` — **351 OK** (baseline
  268).
- `npm test` — **211 passed in 16 files** (baseline 152). `npm run build` is clean.
- Live-shaped checks against the `/tmp` snapshot with the worktree server on port 3099:
  - CPD is `importing`, with `backfill.inProgress=true` and `order=oldest_first`.
  - `frontierDate` is null on the live legacy cursor `{"committed_page": N}`, as specified;
    the first page the new collector commits establishes it.
  - No cursor key appears anywhere in `/api/meta`.
  - With the run set to `failed`/`source_fault` and a `frontier_date`, the backfill warning
    persists, names the date and is published with that reason.
  - With a synthetic completed TOW-only pass, status stays `failed`, not `ready`;
    `coveredTypes=["TOW"]`; and the warning drops its municipal-tows clause.
- Resume dry-run with the worktree `ingestion` package on scratch copies:
  - The blank ASC signature the new code builds is identical to run `979e18b8`'s, and resumes
    it at its stored page.
  - Blank DESC raises `ResumeMismatch`.
  - TOW DESC without `--refresh` resumes the 2026-09-20 sample `fcd03a08` at page 2, which is
    exactly why the documented command passes `--refresh`. With `--refresh` a new TOW run
    starts, the blank run still resumes afterwards, and a later TOW resume returns the new run.
- Browser check (headless Chrome, light and dark) of the built UI: the coverage text, the
  "Collected to May 2024" marker and shading, the note under the chart, the neutral bars and
  the methodology section all render, with no console errors.

**Incident during verification.** `pkill -f "tsx server/index.ts"`, meant to stop the port-3099
verify server, also matched the production `npm start` on port 3001. It was down for about two
minutes before being restarted as `nohup npm start >> data/server.log 2>&1 < /dev/null &` from
the main checkout. Health and UI returned 200 on the live database. The collector was not
touched. Stop verify servers by PID or port listener, never by command pattern.

### Switch-over to the new supervisor (done 2026-09-24)

The plan written before the switch got the stop wrong. It said to SIGTERM the collector and
wait for the old driver's backoff. But a first SIGTERM or SIGINT is the collector's *graceful*
stop: it finishes the page, records `partial/interrupted` and **exits 0** (only a second signal
exits 130). The old `crawl_driver.py` reads exit 0 as a clean chunk, so at 04:06Z it launched a
fresh collector straight away. What worked was freezing the driver first:

```bash
kill -STOP <driver python pid>    # frozen: it cannot launch another chunk
kill -TERM <collector pid>        # finishes its page, records partial/interrupted, exits 0
kill -TERM <driver python pid> && kill -CONT <driver python pid>   # dies; caffeinate follows
```

Sending SIGTERM to the driver alone would not have been safe either. On Python 3.9,
`subprocess.run` answers an interrupt by SIGKILLing the child mid-page.

Result:

- Run `979e18b8` (blank search, oldest first) ended `partial/interrupted` at `committed_page`
  4185 (4,230 pages committed, front near 2024-07-16). Its checkpoint is intact.
- The main checkout was fast-forwarded to this branch and `dist` was rebuilt.
- The TOW pass (run `61e59c40`, `--type TOW --sortdir DESC --refresh`) started at
  2026-09-24T04:07:42Z. Page 1 committed with frontier 2026-09-23. By page 27 the frontier
  was 2026-09-19, with 26 rows already held and 2 re-served within the run.
- Rate: the first 50 pages took 214 s, 4.3 s/page. At that rate the ~2,884 TOW pages need
  about 3.4 awake hours. At the blank run's long-run clean rate of 11.4 s/page they need
  about 9.1 awake hours. The earlier "9-12 hours" estimate was the slow end, not the
  expectation.
- The API server was restarted by PID on the new code. `/api/meta` shows:
  - CPD status `partial`, which follows coverage run `979e18b8`;
  - `latestRun` = `61e59c40` running;
  - `backfill.inProgress` true;
  - `frontierDate` null, because the blank run's cursor is still legacy until it resumes;
  - the backfill warnings present.

### Stopping `ingestion traverse`

`traverse` handles one signal gracefully. It sets a flag and starts no further chunk, but it
does not touch the chunk that is running, which can take up to 500 pages. To stop promptly,
signal both processes, **once each**:

```bash
cd /Users/qaxlaptop567423/Documents/chicago_stolen_car
pgrep -fl "ingestion (traverse|cpd)"     # the traverse Python PID and the collector PID
kill -TERM <traverse pid>                # flag only: "no further chunk will start"
kill -TERM <collector pid>               # finishes its page, partial/interrupted, exit 0
pgrep -fl "ingestion (traverse|cpd)"     # empty once traverse logs "stop requested" (exit 130)
```

Do not send a second signal to `traverse`. A second signal raises KeyboardInterrupt inside
`subprocess.run`, which SIGKILLs the collector mid-page.

### Restart commands

```bash
cd /Users/qaxlaptop567423/Documents/chicago_stolen_car
# While the TOW pass is unfinished (or after a stop), resume it; no --refresh on a resume.
nohup caffeinate -is python3 -B -s -m ingestion traverse --type TOW --sortdir DESC \
  >> data/research/crawl.log 2>&1 < /dev/null &
# After it logs TRAVERSAL COMPLETE, resume the blank traversal. Never pass --refresh here:
# it resumes run 979e18b8 at page 4185, and the log shows "already held" counts.
nohup caffeinate -is python3 -B -s -m ingestion traverse --sortdir ASC \
  >> data/research/crawl.log 2>&1 < /dev/null &
# API server (no watch mode): stop it by PID or port listener, never by command pattern.
lsof -tiTCP:3001 -sTCP:LISTEN            # PID to stop before restarting
nohup npm start >> data/server.log 2>&1 < /dev/null &
```

Keep the machine on mains with the lid open throughout. (Superseded by the restart commands in
the next section.)

## One record the source will not render (2026-09-24, branch `fix/unreadable-page`)

### Incident

The TOW DESC pass (run `61e59c40`) stopped advancing at page 386:

- Its pages went 383 → 384 → 386, then it **stalled for 1.7 hours across 25 chunks**.
- Each chunk replayed committed page 386, got three HTTP 500s in about 20 s, and exited 5
  (`failed/request_failed`). `traverse` backed off to 600 s. It would have abandoned the run
  at 12 strikes.
- At the stall the run had 406 pages committed, frontier 2026-08-03, and about 9k TOW rows.

A read-only probe with a fresh client isolated the cause:

| Direction | Page answering HTTP 500 | Neighbouring pages (all 200, 20 rows) |
| --- | --- | --- |
| TOW DESC | 386 | 385, 387–389 |
| TOW ASC | 2,502 | 2,499–2,501 |

Both failing pages sit inside tow date 2026-08-03. One record makes any page that contains it
fail, and that page moves as the list shifts. Details are in `docs/SOURCES.md`, section
"2026-09-24: one record the source will not render". The blank ASC traversal would have hit
the same wall near August 2026.

What was done at the time:
- At 06:27:40Z, one TERM went to `traverse`; it exited at 06:32:43Z with no new chunk.
- At 06:32:59Z the blank ASC run `979e18b8` was resumed with no `--refresh`. It kept its ID,
  replayed page 4185, reached 4189, and has frontier 2024-07-17.
- Run `61e59c40` is parked `failed/request_failed` at `committed_page` 386 and stays resumable.

### What changed

The coders were claude-opus-5 agents at high effort, followed by three adversarial reviewers
(data loss, live-resume compatibility, privacy/API) and a fixer. All of it was coordinated by
Opus 5.5.

- **`ingestion/http_client.py`:** `RequestFailed.statuses` records each failed attempt's HTTP
  status, or None for a transport failure. `all_server_error_500` is true only when every
  attempt returned 500. The message text and retry policy are unchanged.
- **`ingestion/cpd.py`:**
  - *Replay tolerance.* When the replay of the committed page gets all-500, the run continues
    at the next page and counts the event in private cursor key `replay_unreadable`. This is
    not loss-free: rows that shifted onto that page since it was committed go unread.
  - *Forward skip.* When a forward page P gets all-500:
    1. It probes P+1. If P+1 is not a valid page with rows, the original failure is raised
       unchanged.
    2. It waits 60 s and retries P.
    3. Only if P is still all-500 does it record `{"page", "after_date", "at"}` in private
       cursor key `skipped_pages` and continue.
  - *Bound.* At most 10 skips per run, then `failed/source_fault`. (Replaced on 2026-09-24
    evening by a depth-scaled allowance plus a 10-in-200 window; see the last section.)
  - *Cursor shape.* Both keys are left out while empty, so an untroubled cursor keeps its
    exact shape. A run that completes without another checkpoint still writes them.
  - *Undated tail.* `after_date` is null when the last committed page was all undated.
- **`ingestion/traverse.py`:** `skipped_pages=N` and `replay_unreadable=N` are added to the
  progress line only when non-zero (now `skipped_pages=N/<allowance>`; see the last section). Decisions are unchanged, because a skip advances the
  committed page.
- **`server/meta.ts` and `server/catalog.ts`:** one aggregate CPD warning: "Find My Car
  returned a server error for N results page(s) … up to N×20 records near {dates} are
  missing". For each scope it counts skips and unreadable replays over the latest run and the
  last finished traversal. Page numbers and cursor keys are never published.
- **Docs:** `docs/API.md` and `docs/SOURCES.md` (incident, handling, and two residual limits:
  a poison row on the very last page still stalls, and heavy intermittent 500s could cause
  false skips, which the bound caps and the warning discloses).

Review findings that were fixed:
- A skip was lost when the run completed straight after it.
- Unreadable replays were never disclosed.
- A later short run erased an earlier pass's disclosure.
- The "nothing is lost" wording was an overclaim.
- The failure reason in the incident text was wrong (`request_failed`, not `source_fault`).
- An undated-tail skip was labelled with the last dated day.

Considered and not changed:
- If page 1 of a fresh run gets a transient "No Results Found" on its recheck, it ends
  `no_results`, which is the same as before this change.
- Rolling back to the old code would drop the two new keys at its next checkpoint.

### Verification

- `python3 -B -m unittest discover -s tests -p 'test_*.py' -q`: 391 OK (351 before).
- `npm test`: 239 passed (211 before). `npm run build`: clean.
- The worktree server ran against a `.backup` copy of the live DB on port 3099, with one
  synthetic skip injected into the copy:
  - `/api/meta` and `/api/summary` both carried "…1 results page … up to 20 records near
    2026-08-03 are missing…".
  - The serialized JSON contained none of `skipped_pages`, `committed_page`,
    `replay_unreadable`, `after_date` or the page number.
  - The server was stopped by PID and the copy deleted.

### Deploy and restart commands

```bash
cd /Users/qaxlaptop567423/Documents/chicago_stolen_car
# 1. Stop the running traversal (see "Stopping ingestion traverse"): TERM traverse once,
#    then TERM the collector once; wait until pgrep is empty.
pgrep -fl "ingestion (traverse|cpd)"
# 2. Fast-forward this checkout to the fix branch and push (fast-forward only).
git fetch origin && git merge --ff-only origin/fix/unreadable-page && git push origin build/initial-platform
# 3. Restart the API by PID (no watch mode).
kill <pid from: lsof -tiTCP:3001 -sTCP:LISTEN>; nohup npm start >> data/server.log 2>&1 < /dev/null &
# 4. Finish the TOW pass first. This resumes 61e59c40; no --refresh.
nohup caffeinate -is python3 -B -s -m ingestion traverse --type TOW --sortdir DESC \
  >> data/research/crawl.log 2>&1 < /dev/null &
# 5. After it logs TRAVERSAL COMPLETE, resume the blank traversal. This resumes 979e18b8;
#    never pass --refresh.
nohup caffeinate -is python3 -B -s -m ingestion traverse --sortdir ASC \
  >> data/research/crawl.log 2>&1 < /dev/null &
```

### Deployed (2026-09-24T07:10Z)

Steps 1–4 were run as written:

- **Blank ASC run `979e18b8`:** the stop was clean and it ended `partial/interrupted` at
  `committed_page` 4436, frontier 2024-08-17.
- **Main checkout:** fast-forwarded to `6d0e481` and pushed.
- **API:** restarted by PID (31865 → 80218). `/api/meta` and `/` return 200.
- **TOW resume at 07:10:15Z:**
  - The replay of page 386 still answered all-500, so the cursor now has
    `replay_unreadable: 1` and the run went on.
  - By 07:11:02Z it had reached page 392 with frontier 2026-08-02. The 1.7-hour wall is gone.
  - The run kept its ID (`61e59c40`) and recorded the blank run's stint as a `dormant_gap`.
- **Live `/api/meta` warning:** "Find My Car returned a server error for 1 results page that
  could not be read after repeated attempts, so up to 20 records are missing from this
  collection." It shows no date, because an unreadable replay records none.
  - No cursor key reaches the JSON.
  - CPD status stays `partial`, and `backfill` still follows the blank run (frontier
    2024-08-17).

If the record drifts to a later page, that page logs "rechecking in 60s" and then either
"read on the recheck" or "page N skipped …", and the warning's count rises.

ETA for the rest of the TOW pass: about 2,490 of about 2,884 pages remain. At 4.3 s/page that
is about 3.0 awake hours; at 11.4 s/page it is about 7.9. After it logs TRAVERSAL COMPLETE, run
step 5.

Keep the machine on mains with the lid open throughout.

Next task: **F, D1 recovery probe.** Check whether Find My Car accepts a second sort key or any
event-date filter. If it does, re-query the dense 2022-11 → 2024 days one day at a time to
recover the ~2% of rows that offset paging skipped. If not, keep the documented loss. The
undated-tail decision in the section above is still the operator's.

## The TOW pass is complete; the skip bound now scales with depth (2026-09-24 evening)

### TOW pass result

Run `61e59c40` (TOW only, newest first) ended `complete/traversal_complete` at 14:50:22Z:

- 2,883 results pages in 7.7 awake hours; the frontier reached 2000-01-06.
- **56,946 TOW rows are now held, against an upstream TOW total of about 57,684 (98.7%).** Before
  the pass (01:50Z snapshot) the DB held 1,692. PVTTOW is 86,183.
- 1,990 of the rows it read were already held, and there were 457 repeats. It recorded 10 skipped
  pages (461, 611, 874, 1058, 1118, 1180, 1284, 1309, 1323, 1357) and 3 unreadable replays.

The flat cap of 10 skips was spent by page 1357. After that the pass stalled at five more points:

| Pages | Tow date | What happened |
| --- | --- | --- |
| 1495–1496 | 2025-10-16 | passed by an unreadable replay (drift) |
| 1516–1517 | 2025-10-06/07 | passed by an unreadable replay after 11 of 12 strikes (10:33–11:27Z) |
| 1753–1754 | 2025-08-12/13 | eventually read; cause not logged |
| 2171 | 2025-05-13 | eventually read; cause not logged |
| 2571 | 2025-01-02 | eventually read; cause not logged |

`traverse` logs a failed chunk's exit code, not the collector's error text, so the last three
are not confirmed as unrenderable records.

### The unrenderable records are real and recurrent

An evening fresh read-only probe, run from `data/research/poison_probe.py` (ignored), made
sequential requests with a 2 s delay:

- TOW DESC page 458 (2026-07-18) answered 500 on 5 of 5 requests, while 455–457 and 459–462
  read.
- Page 1354 (2025-11-23) answered 500, while 1353 and 1355–1359 read.

These are the skips recorded at 461 and 1357, three pages further back because tows were
released. With the morning's page-386 wall, the pass met 11–16 such records, one per 180–260
pages. The blank ASC pass has about 7,500 dated pages still ahead, so a flat 10 would run out.

### What changed (commit `0d5e480`)

The code was written by claude-opus-5 (high effort) workflow agents, checked by two rounds of
adversarial review with fixers, and coordinated by Opus 5.5.

- **`ingestion/cpd.py`:** two bounds replace `MAX_SKIPPED_PAGES`. Both are checked before a
  skip, and either one ends the run `failed/source_fault` with nothing skipped:
  - `skip_allowance(page) = max(10, page // 50)` across the run;
  - `recent_skips()`: at most 10 skips within any 200 pages, computed from the page numbers
    already in `skipped_pages`. The cursor shape is unchanged.
  - The fault message names which bound was reached.
- **`ingestion/traverse.py`:** the progress line shows `skipped_pages=N/<allowance>`. The
  window is not shown there.
- **`docs/SOURCES.md`:** the evening evidence and the three limits that remain. The third: a
  steady false-skip episode below the window's rate is stopped only by the allowance. A
  simulation put that at about 123 further pages from page 4,437. Each such skip still needs
  its own evidence and is disclosed.

### Verification

- `python3 -B -m unittest discover -s tests -p 'test_*.py' -q`: 405 OK (391 before).
- Mutation checks, run in a /tmp copy:
  - Dropping the window clause fails `test_ten_skips_in_one_window_stop_a_run_whose_allowance_is_ample`
    (re-checked by the coordinator).
  - A 199, 201 or 211 window, a `<=` edge, dropping the bool guard, and ignoring entries ahead
    each fail a test.
- `server/` is unchanged, so the API was not restarted.

### Deployed (2026-09-24T20:40Z)

- Chunks 1 and 2 had each exited 5 at page 4510 (20:27–20:28Z). Chunk 3 got past that page.
- 20:39:31Z: one TERM to traverse 44177. 20:39:33Z: one TERM to collector 55879. The chunk
  exited 0, and the run is `partial/interrupted` at page 4550, frontier 2024-08-31.
- The main checkout was fast-forwarded to `0d5e480` and pushed.
- 20:40:04Z: resumed with no `--refresh`. The run kept ID `979e18b8` and was committing page
  4551 by 20:40:23Z. The processes are traverse 59334, caffeinate 59336 and collector 59337.

### Blockers: power, sleep and network

- **Idle, 14:50–18:50Z.** Nothing ran after the TOW pass completed until the operator resumed
  the ASC run.
- **Lid closed.** The machine then slept from about 18:5xZ to 19:58Z: the driver's 20:27Z line
  reads 0.5 h awake against 1.6 h wall.
- **On battery and an iPhone hotspot.** At 20:22Z it was on battery at 83%, discharging. One
  fresh request took about 22 s, and the ASC run averaged about 2 pages a minute. At that rate
  the ~7,500 dated pages left would take about 60 awake hours; recompute it on mains and wired
  or Wi-Fi networking before relying on it.
- **The machine needs mains power, the lid open and a stable network.**

### Restart commands

```bash
cd /Users/qaxlaptop567423/Documents/chicago_stolen_car
pgrep -fl "ingestion (traverse|cpd)"   # stop: TERM traverse once, then the collector once
# Resume the blank traversal (run 979e18b8). Never pass --refresh.
nohup caffeinate -is python3 -B -s -m ingestion traverse --sortdir ASC \
  >> data/research/crawl.log 2>&1 < /dev/null &
```

Next task: **F, D1 recovery probe.** Check whether Find My Car accepts a second sort key or
any event-date filter. Run it only while no collector is running, so the source sees a single
client. If it does, re-query the dense 2022-11 → 2024 days one day at a time. If not, keep the
documented ~2% loss. The undated-tail decision is still the operator's.

## Task F: the D1 loss is a 30-minute source rebuild, and the rows can be read back (2026-09-25)

Branch `feat/d1-recheck`. Planning, analysis and probes ran on Opus 5.5, and all of it was
read-only. The live database was opened `mode=ro` and nothing in `ingestion/` changed. The full
write-up is in `docs/SOURCES.md` under *2026-09-25: the re-serves come from a 30-minute
rebuild*.

### Result

- **No second sort key and no date filter.** The sort links take one column at a time, and
  `INVENTORY_NO` is blank on every sampled row. The route the plan named is closed.
- **The loss comes from the source's rebuild.** The source rebuilds its listing about every
  30 minutes and reorders rows that share a tow date. Of the 151 failed chunks, 70 fell in
  clock minutes :27, :28, :57 and :58.
- **One rebuild spoils one date.** Only a date whose pages are read across a rebuild loses
  rows; the order holds between rebuilds.
- **The pre-registered live probe confirmed it** (11 dates):
  - The five band dates held **158** rows the traversal had never been served.
  - On each date the missing count was 19–22 below its re-serve count, which is the one page
    replayed on restart.
  - The three controls and three short-only dates missed nothing, and no held row had gone.
- **Repeats inside one stable read are duplicates in the source.** 40 were found in 1,859
  positions. `d1_collide.py` showed every one is identical in all 13 columns and sits at a
  fixed position, and one record is listed five times. The collector counting each once is
  correct, and they lose nothing.
- **The earlier "1,306 re-served ⇒ ~1,306 skipped" is superseded.** Up to page 5,252, run
  `979e18b8` read **97 dates** across a rebuild band. Re-reading them is about 820 pages plus
  locating reads, roughly three hours, and it will measure the total.

### Operations

- 03:34:56Z: one TERM to traverse 59334. 03:34:58Z: one TERM to collector 8067. Chunk 11
  exited 0 at page 5252, and the run was left `partial/interrupted`, frontier 2024-11-27.
- Probes ran 03:35:31–03:54:06Z (`d1_probe.py`) and 04:01–04:10Z (`d1_collide.py`). Each made
  sequential requests with a 2 s delay, as the only client.
- 04:10:43Z: resumed with no `--refresh`. The run kept ID `979e18b8` and was at page 5257,
  frontier 2024-11-28, by 04:12:47Z. The processes are traverse 24885 and caffeinate 24888;
  the collector's PID changes with each chunk.
- The ignored research files are in `data/research/`: `d1_refresh.py`, `d1_probe.py`,
  `d1_probe_predictions.txt`, `d1_probe.out`, `d1_collide.py` and `d1_collide.out`. They hold
  counts, positions and column names only.

### Blockers: power, sleep and network

- The source faulted at page 5121 from 22:57 to 23:04Z on 09-24.
- The lid was then closed from 23:01:41Z on 09-24 to 03:13:46Z on 09-25. The driver read
  2.8 h awake against 6.8 h wall at 03:27Z.
- At 03:37Z the machine was on battery at 51%, discharging, and on an iPhone hotspot.
- **The machine needs mains power, the lid open and a stable network.**

### Restart commands

```bash
cd /Users/qaxlaptop567423/Documents/chicago_stolen_car
pgrep -fl "ingestion (traverse|cpd)"   # stop: TERM traverse once, then the collector once
# Resume the blank traversal (run 979e18b8). Never pass --refresh.
nohup caffeinate -is python3 -B -s -m ingestion traverse --sortdir ASC \
  >> data/research/crawl.log 2>&1 < /dev/null &
```

Next task: **M3, targeted recheck.** Add `python -m ingestion recheck`.

- **What it does.** It re-reads whole tow-date groups of the blank ascending listing inside
  one source period, and upserts what the traversal missed.
- **Which dates.** It derives them from the coverage run: dates whose read span overlaps a
  rebuild band. It can also take an explicit list.
- **How it reads.** It waits out the bands and verifies the first page's order after each
  read.
- **How it stays separate.** It takes the source lock, and its runs carry their own scope.
  The blank-run resume, traverse's state read and the server's coverage run must all ignore
  it.
- **When it runs.** It runs only while no collector runs: at a pause now for the 97 dates
  already passed, and again after the dated range completes.

The undated-tail decision is still the operator's.

## M3: targeted recheck of dates read across a rebuild (2026-09-25)

Branch `feat/d1-recheck`. Planned and reviewed on Opus 5.5. The code was written by
`claude-opus-5` agents at high effort and reviewed adversarially by separate `claude-opus-5`
agents. The design and operating rules are in `docs/SOURCES.md`, *Targeted recheck*.

### What changed

- **`python3 -B -s -m ingestion recheck`** (`ingestion/recheck.py`, new). It re-reads whole
  tow-date groups of the blank ascending listing, one date per clear 30-minute period, and
  upserts what the traversal missed through the collector's own record path.
  - `--dates` reads an explicit list.
  - `--auto` derives the dates from the coverage run: dates before its frontier whose read
    span overlapped a rebuild band, minus dates an earlier recheck verified.
  - `--dry-run` opens the database read-only, takes no lock and makes no request.
- **How a date is read.** Locate the date's first page, wait for a clear window wide enough,
  then read forward to the end of the date. Verification re-reads the group's edge pages,
  checks the group still starts where the read did, and checks that no rebuild fell inside
  the read. A failed verification retries, up to `--max-attempts` (default 3, bounded 1–5).
- **Per-date status.** Each date ends `verified`, `unverified`, `unlocated`, `too_large`,
  `unreadable` or `failed`, and the status is kept in the run's cursor. Counts only; no row
  identity is stored.
- **Kept apart.** Each recheck is always a new run with a reserved scope (`mode: "recheck"`).
  The blank traversal's resume and `traverse`'s state read ignore it, and the server leaves
  it out of the run ledger (`server/meta.ts`), so it is never published.
- **Exit codes.**
  - 0: every date verified.
  - 1: stopped (`partial/interrupted`) or dates left unverified (`partial/dates_unverified`).
  - 2: no coverage run. 3: schema change. 4: access denied.
  - 5: request failure, or "No Results Found" with a failed neighbour, which ends the whole
    invocation.
  - 6: another collector holds the lock. 130: interrupted.
- **Last fixes.** A stop during the clear-window wait on the last date now ends
  `partial/interrupted`, not `dates_unverified`. The docs now state the exit codes and the
  deploy-order precondition, and the candidate counts are tied to their frontier.

### Verification

- Python: **496 tests pass** (baseline 405).
- `npm test`: **252 pass**, 13 of them in `tests/server/recheck.test.ts`. `npm run build` is
  clean.
- The new test for the last-date stop fails with the fix reverted (`'dates_unverified' !=
  'interrupted'`) and passes with it.
- Dry run on a copy of the live database at frontier 2025-02-09:
  - **108 dates** (2022-11-15 → 2025-02-01), 15,401 held rows.
  - At least 825 pages and 1,365 requests; about 5.7 h awake at the 15 s seed pace.
  - The page and request counts are a lower bound: they come from held rows, and a band
    date's missing rows are the point.
  - It includes all five probe band dates and 2023-09-01. It excludes the three controls and
    2023-08-22 and 2023-08-25.
- Nothing has been run against the live source yet.

### Deploy-order hazard

Before the first real (non-`--dry-run`) recheck, the main checkout must be fast-forwarded and
**both** the traverse driver with its collector **and** the API server (then PID 80218)
restarted on M3 code. Pre-M3 code maps a recheck signature to the blank scope, with these
consequences:

- **After a complete recheck,** the old collector starts the blank traversal over at page 1.
- **After a partial recheck,** it raises `ResumeMismatch` (exit 2, fatal to the driver).
- **The old server** takes the recheck as the coverage run, so a complete recheck would report
  Find My Car as ready.

### Crawl while M3 was built

- Run `979e18b8` was still `running` at 08:21Z: committed page 5,987, frontier 2025-02-16.
- Chunks exited 5 at 04:27Z (page 5,316) and 04:57Z (page 5,563), both in rebuild minutes.

### Blockers: power, sleep and network

- **Lid closed, about 05:00–07:13Z, on battery.** The crawl stalled. The M3 coder agent was cut
  off at each ~15-minute DarkWake and restarted five times.
- **Battery.** It was at 23% at 08:20Z and 14% at 08:50Z, both discharging.
- **The machine needs mains power, the lid open and a stable network.**

### Deploy status (2026-09-25 15:02Z): waiting on the operator

- **Progress.** The crawl ran on from page 5,987 at 08:21Z to page 8,352 at 14:58Z, frontier
  2025-09-23. The machine was on mains power by then.
- **Stop, then refusal.** At 15:00:15Z traverse 24885, in backoff with no collector, got one
  TERM and stopped cleanly. The fast-forward of the main checkout was then refused by Claude
  Code's auto-mode permission check as a production deploy.
- **Resumed unchanged.** At 15:01Z the traversal resumed on unchanged code (`67de40b`), with no
  `--refresh` and no recheck run in the database. Run `979e18b8` kept its ID and was at page
  8,358 by 15:01:55Z. The processes are traverse 70353, caffeinate 70355 and collector 70356;
  the collector's PID changes each chunk.
- **Blocker.** The deploy needs the operator's approval, or the operator runs it.
- **Candidate set now.** A read-only `--auto --dry-run` against the live database at 08:5xZ
  gave 112 dates (2022-11-15 → 2025-02-24), 16,203 held rows, at least 866 pages and 1,426
  requests. That is about 5.9 h awake at the seed pace, and it has grown with the frontier.
- **Cleanup.** The scratch database copies under /tmp (`m3check/`, `d1_recheck_backup.sqlite`,
  `recheck_acceptance.sqlite`) were deleted.

### Deploy and restart commands

```bash
cd /Users/qaxlaptop567423/Documents/chicago_stolen_car
pgrep -fl "ingestion (traverse|cpd)"      # TERM traverse once, then the collector once, by PID
git fetch origin && git merge --ff-only origin/feat/d1-recheck
kill <pid from: lsof -tiTCP:3001 -sTCP:LISTEN>; nohup npm start >> data/server.log 2>&1 < /dev/null &
python3 -B -s -m ingestion recheck --auto --dry-run          # current candidate count
python3 -B -s -m ingestion recheck --auto --limit 3          # first live batch; check statuses
# Then the rest, and resume the blank traversal (run 979e18b8) with no --refresh:
nohup sh -c 'caffeinate -is python3 -B -s -m ingestion recheck --auto >> data/research/recheck.log 2>&1;
  caffeinate -is python3 -B -s -m ingestion traverse --sortdir ASC >> data/research/crawl.log 2>&1' \
  < /dev/null > /dev/null 2>&1 &
```

Stop a recheck with one TERM to its Python PID. It exits 1 (`partial/interrupted`), and
re-invoking `--auto` continues, because verified dates are not offered again.

Next task: **deploy M3 and run the recheck** as above. Then confirm:

- Run `979e18b8` resumes with its ID and page, and records a dormant gap covering the
  recheck.
- `/api/meta` shows no recheck run.

Rerun `recheck --auto` after the dated range completes. The undated-tail decision is still the
operator's.

### Deployed (2026-09-25T15:17Z, operator-approved) and the first live recheck

- **Crawl stopped.** 15:17:07Z: one TERM to traverse 70353. 15:17:09Z: one TERM to collector
  70356. The chunk exited 0, and run `979e18b8` is `partial/interrupted` at page 8,468,
  frontier 2025-10-05.
- **Main checkout fast-forwarded** to `969298f` and pushed. No `src/` file changed, so the
  built UI was left as it was.
- **Server restarted.** It was PID 80218 and is now PID 76148 on port 3001. `/api/meta` shows
  Find My Car `partial`, `backfill.inProgress` true, frontier 2025-10-05.
- **First live batch, `recheck --auto --limit 3`,** run `d8eb1958`. 15:18:24–15:21:25Z,
  exit 0, `complete`.
  - All three dates verified on the first attempt.
  - 2022-11-15: 111 distinct, 0 new. 2022-11-16: 111 distinct, **2 new**. 2022-12-25: 42
    distinct, 0 new.
  - 30 requests in about 3 minutes, about 6 s each.
  - `/api/meta` does not mention the recheck run. `latestRun` is still the TOW pass.
- **The rest, started 15:22:04Z.** 139 dates (2022-12-26 → 2025-09-24), at least 1,228 pages
  and 1,923 requests. The seed-pace estimate is about 8 h; at the measured ~6 s a request it
  is nearer 3–4 h awake.
- **How it runs.** It is chained so the blank traversal resumes by itself when the recheck
  exits, whatever the exit code. The processes are wrapper `sh` 77909 and recheck 77911. The
  output goes to `data/research/recheck.log`.

To stop both the recheck and the traversal that would follow it, TERM the wrapper `sh` first, so
nothing is started after it. Then send one TERM to the recheck's Python PID. To stop only the
recheck and let the traversal resume, send one TERM to the recheck alone.

### First full recheck: result (run `ca7a3ce9`, 2026-09-25 15:22–21:57Z)

The run read 124 of its 139 dates before one source fault ended it. It finished as `failed` /
`source_fault`, with **exit 5**, and every date read before the fault is stored in its cursor.

| | `d8eb1958` (first batch) | `ca7a3ce9` (the rest) |
| --- | ---: | ---: |
| Dates read | 3 | 123, and a 124th stopped while being located |
| `verified` | 3 | 121, every one on its first attempt |
| `unreadable` | 0 | 2: 2025-05-10, 2025-06-14 |
| `unverified`, `unlocated`, `too_large`, `failed` | 0 | 0 |
| Pages | 17 | 1,102 |
| Rows served / distinct | 267 / 264 | 19,633 / 19,461 |
| New rows on the dates read | 2 | 745 |

- **Recovered.** The database gained **796 rows** from the two runs, all PVTTOW, counted by
  `first_seen_at` between the deploy stop and the fault. Of these, 747 are on the dates read,
  and 49 sit on neighbouring dates that share the pages.
- **Rate.** On the dates read, the new rows are 3.8% of distinct rows. 75 of the 121 dates
  gained nothing. By year the new rows are: 2022: 2, 2023: 369, 2024: 271, 2025: 105. The
  largest were 2024-09-28 (52), 2025-02-22 (48), 2023-09-02 (48) and 2023-05-13 (42).
- **Task F's pre-registered predictions hold.** The prediction was "not_held clearly > 0, at
  most about the re-served count".
  - The five band dates recovered 48 of 67, 42 of 67, 28 of 48, 13 of 39 and 18 of 38, in the
    order 2023-09-02, 2023-05-13, 2023-06-10, 2023-05-25, 2024-04-19.
  - The one short date that was a candidate, 2023-09-01, recovered 0; the prediction was 0–3.
- **The two unreadable dates are pages the blank run had already skipped.**
  - 2025-05-10: page 6,836 failed. The blank run skipped the same page at 10:32Z, 11 hours
    earlier.
  - 2025-06-14: page 7,208 failed. The blank run skipped page 7,224 at 12:06Z, with its
    frontier at 2025-06-15.
  - Both times the page failed twice, 60 s apart, and the next page read normally. They are
    unrenderable records (see SOURCES.md, 2026-09-24), not a rebuild effect. Up to 19 other
    rows on each page stay unread in ascending order.
- **The fault.** At 21:57:27Z, while locating 2025-06-15, a probe page served the source's own
  "No Results Found" document. The next page would not read either. That is the source
  serving nothing, so the run ended as designed. The time was second 1,647 of the 30-minute
  cycle, inside the rebuild band. Locate probes are not band-gated; only the group reads are.
  This is the only such fault in 6.6 h. The traversal's first chunk, started in the same
  second, failed the same way, and its second chunk a minute later read normally.
- **Still to do: 18 dates.** These are the 16 dates from 2025-06-15 to 2025-09-24 that were not
  read, and the 2 unreadable dates. A later `--auto` offers them again, because none of them
  verified.

### The traversal resumed, and one resume defect

- **Resumed.** The chained `traverse --sortdir ASC` started at 21:57:27Z.
  - Chunk 1 exited 5 at once, on the same fault.
  - After the driver's 60 s backoff, chunk 2 resumed run `979e18b8`. It kept the run ID and
    was committing page 8,471 by 21:59Z.
  - The processes are traverse 85836, caffeinate 85837 and a collector whose PID changes each
    chunk; it was 86183 at 21:59Z.
- **`/api/meta` still excludes the rechecks.** Find My Car shows `failed`, because the coverage
  run briefly held `failed` / `source_fault`, with `backfill.inProgress` true and frontier
  2025-10-05. `latestRun` is still the TOW pass.
- **Defect: a resume that fails before its first commit drops its dormant gap.**
  - How it happens: `resume_or_start_run` computes the gap and overwrites `heartbeat_at` at
    once, but the gap reaches the cursor only in the next page checkpoint (`cpd.py`,
    `checkpoint["dormant_gaps"]`).
  - Here: chunk 1 failed on its replay, so the gap `2026-09-25T15:17:11Z → 21:57:27Z` was
    never stored. Chunk 2 then measured from chunk 1's heartbeat, and recorded only
    `21:57:27Z → 21:58:27Z`.
  - Effect on this run: none. Every row written in the lost window is dated 2025-06-15 or
    earlier, behind the frontier (2025-10-05), so this pass will not be served them again.
  - Where it would matter: if a typed pass ran between two chunks and the next chunk's replay
    failed, that pass's rows ahead of the frontier would be counted as this run's own
    re-serves.
  - Fix: store the gap in the same `UPDATE` that resumes the run. See the next section.

Next task: fix the dormant-gap persistence on branch `feat/d1-recheck`, and deploy it at the next
operator-approved stop. It does not justify a stop on its own. When the dated range completes,
run `recheck --auto` again; it will pick up these 18 dates and any new candidates. The
undated-tail decision is still the operator's.

### Fix: a resume stores its dormant gap at once (2026-09-25, not deployed)

What changed:

- **`ingestion/db.py`, `resume_or_start_run`.** A new gap is written into the cursor by the
  same `UPDATE` that overwrites the heartbeat it was measured from. `connect()` runs in
  autocommit, so the gap is durable before the chunk can fail. When no gap is added, the
  stored cursor is not rewritten, so an uninterrupted traversal's checkpoint stays byte for
  byte as it was. `cpd.py` now only carries the list through its checkpoints.
- **`Run.dormant_since`, `written_by_this_run` and `recheck.load_run`.** This came from a
  review finding.
  - The problem: every recorded gap is closed by a resume, so the stretch a *stopped* coverage
    run is dormant in right now is recorded nowhere. `coverage_first_seen` then credited the
    paused traversal with rows a later pass wrote.
  - Why it matters: a date the traversal skipped over entirely, then written by a later pass,
    widened the previous date's span across a rebuild band. That made the previous date a
    spurious candidate. This was reproduced in a synthetic test.
  - The fix: `load_run` sets `dormant_since` to the run's heartbeat unless it is `running`,
    because the `--dry-run` path reads without the source lock.
  - Where it applies: only in recheck candidate selection. The collector's own census never
    sets it, and it is never stored.
- **Crimes collector.** It also resumes through this function, and its checkpoints drop the
  key again. Nothing there reads it, so this is harmless and is noted in the `Run` comment.

Verification:

- `python3 -B -m unittest discover -s tests -p 'test_*.py' -q` ran **501 tests, OK**, up from
  496. Five tests are new, all with synthetic fixtures:
  - 2 in `test_cpd_cursor.py`. One reproduces the live case through the real import path: a
    resume whose replay gets the "No Results Found" page ends `failed` / `source_fault`, and
    the stored cursor must already hold the full gap.
  - 3 in `test_recheck.py`.
- Two adversarial reviewers each reverted the code changes and confirmed that every behavioural
  test fails without its fix. The untouched-cursor test is a regression guard and passes
  either way.
- Round 1 raised one real finding, the open stretch above, which was fixed. Round 2 approved
  with nits; the comment scope and a test name were fixed.

**Not deployed.** The running traversal's gap handling does not affect it now: frontier
2025-10-05, and every row written in the lost window is dated 2025-06-15 or earlier. It ships
with the next operator-approved stop, before the next recheck.

- **The lost gap on run `979e18b8`** (`2026-09-25T15:17:11Z → 21:57:27Z`) is not rebuilt by
  this fix.
- **Its effect is nil in practice.** Those rows are behind the frontier. Every date the
  recheck wrote rows for already had earlier rows from the traversal, and
  `coverage_first_seen` keeps each date's earliest.
- **It can be written back while the traversal is stopped,** as part of the same approved
  stop. Only do it while no collector holds the lock:
  `UPDATE import_runs SET cursor = json_set(cursor, '$.dormant_gaps', json(<existing gaps
  plus the lost one, in order>)) WHERE id = '979e18b8-64a7-4f4a-b156-f40c79263da9'`.

Deploy at the next stop:

```bash
cd /Users/qaxlaptop567423/Documents/chicago_stolen_car
pgrep -fl "ingestion (traverse|cpd)"      # TERM traverse once, then the collector once, by PID
git fetch origin && git merge --ff-only origin/feat/d1-recheck
python3 -B -s -m ingestion recheck --auto --dry-run
nohup sh -c 'caffeinate -is python3 -u -B -s -m ingestion recheck --auto >> data/research/recheck.log 2>&1;
  echo "=== recheck exit $? $(date -u +%FT%TZ); resuming traverse" >> data/research/recheck.log;
  caffeinate -is python3 -B -s -m ingestion traverse --sortdir ASC >> data/research/crawl.log 2>&1' \
  < /dev/null > /dev/null 2>&1 &
```

The server needs no restart for this change: no `server/` or `src/` file changed.

Crawl at 22:21:58Z: run `979e18b8` was `running` at page 8,565, about 4 pages a minute since
the resume. Battery 71%, discharging, about 13 h left. The dated range still needs mains power,
the lid open and a stable network.

### Crawl watch: the blank pass skips where the TOW pass stalled (2026-09-25, 22:33Z)

Four of the TOW pass's five stall dates (2025-10-16, 10-06, 08-12, 05-13) are dates the blank
ascending pass has now skipped as unreadable, a day later and in the opposite sort order. So
the two stalls recorded above as "eventually read; cause not logged" (2025-08-12/13 and
2025-05-13) were most likely unrenderable TOW records too, passed by drift rather than read.
2025-01-02 still has no explanation. This is a date-level inference; no probe was run while
the collector is going. `docs/SOURCES.md` has the table and the reasoning.

The blank pass's other eight skips land on dates where the TOW pass logged no failed chunk.
They are either other record types or records that became unrenderable later.

Window headroom:

- Run `979e18b8` at 22:32:37Z: page 8,608, frontier 2025-10-20, 13 skips (allowance 172).
- 4 skips in the last 200 pages (8,478, 8,505, 8,564, 8,566), against the bound of 10.
- If the window trips, the run fails visibly and the driver strikes out. The operator then
  decides; nothing is lost silently.

Rate and ETA, recomputed:

- 140 pages from 21:58:27Z to 22:32:37Z, which is 4.1 pages a minute including one rebuild
  pause.
- The pass covers about 9 pages per tow day here. 2025-10-20 → 2026-09-23 is 338 days, which
  is about 3,100 pages if 2026 is no denser. The dated range should therefore end near page
  11,700.
- That is **about 12.5 h awake**, more as pages get deeper. At the measured 22.5% duty cycle
  it would be about 2.3 days of wall clock.
- The battery reads 71% with 12:44 remaining. It cannot be counted on to finish: the dated
  range needs mains power, the lid open and a stable network.

Next, unchanged:

1. Keep watching the crawl.
2. At the next operator-approved stop, deploy `3d29d06` and optionally write back the lost
   gap.
3. After the dated range completes, run `recheck --auto` (18 dates to redo, plus new
   candidates).

### Crawl watch: every TOW-pass skip so far recurs on its date (2026-09-26, 01:30Z)

The TOW pass (`61e59c40`) recorded ten skips, each with an `after_date`. Four of those dates
fall in the stretch the blank pass has now read, and it skipped on all four:

| TOW pass skip | Blank pass skip |
| --- | --- |
| page 1357, 2025-11-23 (probe-confirmed record) | page 8951, after 2025-11-23 |
| page 1323, 2025-12-01 | page 9031, after 2025-12-01 |
| page 1309, 2025-12-04 | page 9066, after 2025-12-04 |
| page 1284, 2025-12-11 | page 9129, after 2025-12-11 |

With the four stall dates above, that makes eight of the TOW pass's eight unreadable points in
this range recurring in the blank pass. The TOW pass's 2025-01-02 stall is the one exception,
outside this range.

**A prediction, recorded before it is checked.** The TOW pass's remaining skip dates are
2026-01-03, 01-22, 02-08, 03-31, 06-15 and 07-18, and its morning wall at page 386 was dated
2026-08-03. If these are persistent TOW records, the blank pass should skip on or just after
each of those dates. A missing one would mean that record was released or started rendering.

Not every blank-pass skip is a TOW-pass one. Four skips within ten pages (9236, 9241, 9243,
9246) sit on 2025-12-21/22, where the TOW pass met nothing. Offset drift in an ascending read
moves a record back onto pages already read, so these are four records, not one seen four
times. They must be other record types, or TOW records that became unreadable since.

State at 01:28:49Z:

- Run `979e18b8`: page 9,357, frontier 2026-01-02, 22 skips (allowance 187), 4 in the last
  200 pages.
- 410 pages from 23:58Z to 01:29Z, which is 4.5 a minute. Each skip costs a neighbour read
  and a 60 s recheck.
- About 264 tow days remain at about 10 pages a day, which is about 2,600 pages or **about
  9.5–10 h awake**.
- **The battery reads 51% with 7:10 remaining, so it will not finish on battery.** Every page
  commits with its cursor, so a flat battery loses nothing, but progress stops until the
  machine is awake and online again.

### Reason line reviewed and corrected; crawl watch: all seven predicted skips recur (2026-09-27, 05:30Z)

**The transient-failure reason line** (`failure_reason` in `ingestion/traverse.py`, written
2026-09-26) is committed on `feat/d1-recheck`. It is **not deployed**: the running traverse
(PID 85836, started 2026-09-25 22:00Z) still runs the old code, so its transient lines carry no
reason yet.

- An 8-agent adversarial review (parse, policy and privacy lenses, each finding put to
  skeptics) found no behaviour defect. `decide()` matched the previous version on 5,760
  generated inputs (previous page, state shapes including complete and dated-boundary, exit
  codes 0–7, 130 and -9, strike counts, three option sets), apart from the transient message. Every real
  collector `[cpd]` line goes to stdout, which the reason never reads.
- It confirmed three low-severity doc and test issues. All three are now fixed:
  1. The docs said stdout is "never logged". That is false: `output_tail` falls back to stdout
     when stderr is empty, as for a SIGKILLed chunk. Reworded in the docstring, the test comment
     and `docs/SOURCES.md`.
  2. `docs/SOURCES.md` said the line never names an HTTP status. That is true only of an
     exhausted retry budget; a never-retried status (404, 400, an unfollowed 308) is named alone.
     Reworded exactly.
  3. Test gaps. There are now tests for a halt line followed by trailing stderr noise, the cap
     on the fallback line, and `ACTION_COMPLETE`/`ACTION_PAUSE` taking no reason. Two further
     tests pin the privacy guards in `_crash_reason`: the regex's `(?::|$)` suffix and the
     `break`.
- Six mutants, one per new or changed test, each failed its test and passed on the real code.
  Stripped of docstrings, the executable code is AST-identical to the reviewed version.
- `python3 -B -m unittest discover -s tests -p 'test_*.py' -q`: **525 tests OK** (Python
  3.9.6).
- Models: the session ran on Opus 5.5. The fixes were delegated to one agent requested as
  `claude-opus-5` at high effort, and its transcript records `claude-opus-5`. Alias resolution
  beyond that is not verified.

**Prediction checked: all seven recur.** The 01:30Z entry of 2026-09-26 predicted a blank-pass
skip on or just after each remaining TOW-pass skip date. It was written before the pass reached
them:

| TOW pass skip (`61e59c40`) | Blank pass skip (`979e18b8`) |
| --- | --- |
| page 1180, 2026-01-03 | page 9358, after 2026-01-02 |
| page 1118, 2026-01-22 | page 9530, after 2026-01-22 (and 9538, after 01-23) |
| page 1058, 2026-02-08 | page 9675, after 2026-02-08 |
| page 874, 2026-03-31 | page 10182, after 2026-03-31 |
| page 611, 2026-06-15 | page 10908, after 2026-06-15 |
| page 461, 2026-07-18 | page 11249, after 2026-07-18 |
| morning wall at page 386, 2026-08-03 | page 11430, after 2026-08-02 |

"After 01-02" and "after 08-02" are the ascending pass's way of saying the unreadable page
opens that date. All eleven of the TOW pass's unreadable points from 2025-11-23 on (ten skips
and the morning wall) recur in the blank pass. With the four earlier stall dates, fifteen of its
sixteen recur. The one exception is still the 2025-01-02 stall, which the blank pass read
through. They behave as persistent records, not as passing faults. The blank pass skipped 25 pages from 2026-01-01 on, so most of
its skips are other record types, or TOW records that became unreadable after the TOW pass.

**Stall at page 11,638, recovered without intervention.** Chunks 36–38 (04:57–05:05Z) committed
nothing at page 11,638. Chunk 38 ran 282 s, which is retries × timeout, and exited 5
(`request_failed`). The network was up. This is the source's throttling signature seen before
(see the memory note on sustained clients). After a 180 s backoff, chunk 39 (05:08Z) resumed and
reached page 11,661 (frontier 2026-08-20) by 05:24:47Z. That is still slow, about 84 pages an
hour. It ended at the 05:27 rebuild band at page 11,662, as chunks do. Having made progress, the
driver reset its strikes to 1 and relaunched after 60 s.

**Wall time spent asleep.** Several chunks spanned hours of wall clock while the awake counter
barely moved:

- 08:27→13:24Z: 0.2 h awake
- 13:24→15:46Z: 0.1 h awake
- 15:46→18:03Z: 0.0 h awake
- 21:27→02:43Z: 0.3 h awake
- 02:43→04:34Z: 0.1 h awake

The machine was asleep, which is lid or sleep, not the source. Pages 11,318 and 11,595 each took
three chunks across those stretches. Nothing was lost: every page commits with its cursor.

Rate and ETA, recomputed from the driver lines:

- Chunk 10 (02:27Z on the 26th, page 9,671, 4.5 h awake / 4.5 h wall) to chunk 38 (05:05Z on
  the 27th, page 11,638, 12.9 h awake / 31.1 h wall). That is 1,967 pages in 8.4 h awake over
  26.6 h wall: **234 pages per awake hour at a 32% duty cycle**.
- The frontier moved from 2026-07-24 (page 11,318) to 2026-08-20 (page 11,661), which is 12.7
  pages per tow day. Reaching 2026-09-23 needs about 34 more days, or about 430 pages. That
  gives a boundary near page 12,090, consistent with the probed ~12,126.
- Remaining: about 430–465 pages. That is **2 awake hours at 234/h, or 5.5 at chunk 39's 84/h**.
  At a 32% duty cycle, that is 6–17 wall hours.
- Battery at 05:26Z: 92%, discharging, 15:13 remaining. That is enough for the dated range if
  the machine stays awake. It is not enough for the undated tail.

State at 05:24:47Z: run `979e18b8` running; `committed_page` 11,661; frontier 2026-08-20; 47
skips (allowance 233). Dormant gaps are unchanged; the lost 2026-09-25 15:17–21:57Z gap is
still not written back.

Restart commands (from `/Users/qaxlaptop567423/Documents/chicago_stolen_car`), unchanged:

- Resume the traverse after a stop or reboot:
  `caffeinate -is python3 -B -s -m ingestion traverse --sortdir ASC >> data/research/crawl.log 2>&1`
- Stop it: TERM PID 77909 (the wrapper `sh`) first, so it does not relaunch anything. Then TERM
  the traverse (85836) once, then the collector child once. Always by PID, never by pattern.

Next:

1. Watch the crawl to `DATED BOUNDARY REACHED` (the driver exits 0 by itself; the wrapper
   `sh` ends with it).
2. At that stop, deploy `origin/feat/d1-recheck` (`3d29d06` + the reason line) to the main
   checkout with `git merge --ff-only origin/feat/d1-recheck`. This needs operator approval.
   No server restart is needed (no `server/` or `src/` change).
3. Then run `python3 -B -s -m ingestion recheck --auto --dry-run`, optionally write back the
   lost gap, and run `recheck --auto` (18 dates to redo, plus new candidates). Check that
   `/api/meta` lists no recheck run.
4. Put the undated-tail decision (`--continue-undated`) to the operator: about 15,755 pages,
   63–105 awake hours, 6–11 wall days at this duty cycle, on mains power.

### Deployed `62146b0`; recheck queued behind the dated boundary (2026-09-27, 06:51Z)

The operator asked for the recheck fix to be deployed and the date recheck run.

**Deploy (06:48Z).** In the main checkout:
`git fetch origin && git merge --ff-only origin/feat/d1-recheck && git push origin build/initial-platform`.
That moved `build/initial-platform` from `969298f` to `62146b0`. It brings in `3d29d06` (the
dormant-gap fix) and the transient-failure reason line. The suite passes in the main checkout
(525 OK). No server restart was needed: nothing under `server/` or `src/` changed.

- It was merged while chunk 43's collector was 19 minutes into its run, so no collector was
  importing modules mid-merge.
- The running driver (PID 85836) keeps its in-memory `traverse.py`, so its lines still carry no
  reason until it is next started. From the next chunk on, each collector runs the new `db.py`.
  The `cpd.py` change is comment-only.

**Dry run (read-only, no lock, no network) at 06:50Z.**
`python3 -B -s -m ingestion recheck --auto --dry-run` offers **80 dates**: 922 pages, about
1,322 requests and an estimated 5.5 h. The coverage run is `979e18b8`, frontier 2026-09-11. The
80 are:

- 3 dates the first full recheck (`ca7a3ce9`) did not finish: 2025-05-10 and 2025-06-14
  (unreadable), and 2025-06-15 (being read when the source served its error page);
- 21 dates it never reached, 2025-06-28 to 2025-10-20. That is its 15 unreached targets plus
  dates the traverse passed after it started. The earlier "18 to redo" was that run's own
  leftover list;
- 56 dates the traverse has passed since, 2025-10-21 to 2026-09-07.

**The lost gap does not matter.** The run was recomputed read-only with the lost
`2026-09-25T15:17:11Z–21:57:27Z` gap added to `979e18b8`'s dormant gaps. That gives the same 80
candidates and identical first-seen spans (2,421 dates), so no date was written only by that
recheck. The write-back is skipped.

**Why the recheck waits.** A real recheck takes the Find My Car source lock and refuses (exit
6) beside a collector. Taking the lock in a driver sleep would instead fail the driver's next
chunks. The traverse is about 12 tow days (about 160 pages) from the dated boundary, where it
stops by itself, so the recheck is chained behind that stop rather than stopping the crawl
early. Starting it at the boundary also puts the last dated days into the same candidate set.

- `data/research/recheck-after-boundary.sh` (ignored; running detached as PID 61105) waits for
  PIDs 85836, 85837 and 77909 to exit. It then checks that no collector remains and that
  `crawl.log`'s last lines say `DATED BOUNDARY REACHED`.
- Only then does it log a dry run and run
  `caffeinate -is python3 -u -B -s -m ingestion recheck --auto >> data/research/recheck.log 2>&1`,
  ending with `=== recheck exit N`.
- Any other ending of the traverse logs `recheck NOT started` and leaves it to the operator.
- It does not resume the traverse. Going on into the undated tail is the operator's decision.
- To cancel it before the boundary: `kill 61105` (by PID). Once the recheck is running, stop it
  with one TERM to the recheck's own python PID. It stores what it has read and exits `partial`.

Next:

1. Watch for `DATED BOUNDARY REACHED`, then for the recheck's start and exit in
   `data/research/recheck.log`.
2. When it exits, confirm that `/api/meta` lists no recheck run. Count verified, unreadable and
   unverified dates, and re-run the dry run to see what is left.
3. Put the undated-tail decision (`--continue-undated`) to the operator.

### Dated boundary reached; the chained recheck halted in a rebuild band; relaunched (2026-09-28, 09:10Z)

**The blank ascending traversal reached the dated boundary.** At 07:57:26Z on 2026-09-27 the
driver logged `DATED BOUNDARY REACHED at page 12205` and stopped. Run `979e18b8` has
`committed_page` 12,205, frontier 2026-09-27, `last_page_rows` 20 and `last_page_dated_rows` 0.
There are 49 skips (allowance 244), `replay_unreadable` 1, and 241,328 rows spanning
1991-08-29..2026-09-27.

- The boundary came about 80 pages later than the ~12,126 probed on 2026-09-25. The source now
  dates rows through the 27th, so the pass had newer days to cover.
- The run row reads `failed`/`source_fault`, heartbeat 07:57:24Z. That is chunk 46's own ending:
  its collector met the :57 rebuild band after committing page 12,205. The driver then saw the
  undated page and stopped rather than retrying. No page was lost. `--continue-undated` resumes
  this run from page 12,205.
- Two skips since the 05:30Z entry (47 then):
  - page 11,933, after 2026-09-08, at 06:38:24Z;
  - page 12,166, after 2026-09-26, at 07:47:05Z.
  Neither date is on the TOW pass's (`61e59c40`) stall or skip list, and 2026-09-26 postdates
  that pass.
- Rate over the whole dated run from chunk 10 (page 9,671, 4.5 h awake) to chunk 46 (page 12,205,
  15.8 h awake) was 2,534 pages in 11.3 h awake over 29.5 h wall: **224 pages per awake hour at a
  38% duty cycle**.

**The chained recheck halted on its first request.** `recheck-after-boundary.sh` did what it
was written to do. It saw the boundary and started `recheck --auto` at 07:57:37Z, eleven seconds
after the stop. That start fell inside the same :57 band:

- The first locating read got the source's "No Results Found" error page, and so did its
  neighbour read. The run (`3dd90591`) ended `failed`/`source_fault` with no pages read, exit 5,
  at 07:57:40Z.
- Its dry run had offered **85 dates** (981 pages, 1,406 requests, estimated 21,090 s = 5.9 h).
  That is 80 dates through 2026-09-07, as at 06:50Z, plus five the pass reached after it:
  2026-09-13, 09-14, 09-20, 09-21 and 09-22.

**Why a band can halt the recheck.** `wait_for_clear_window` schedules each date's **group read**
between rebuilds. The **locating reads** before it (`_Reader.locate`, `ingestion/recheck.py`)
are not scheduled:

- A locating read that lands in a band gets the error page. Its neighbour read gets it too, so
  `read_page` re-raises `TransientSourceFault`.
- `read_date` catches only `UnreadablePage` and `RequestFailed`, so the fault ends the whole
  invocation (exit 5).
- Rows already read are stored, and a verified date is not offered again. A halt therefore costs
  one date's locate and a relaunch, not work already done.
- It can recur mid-run. A group read may be scheduled to end shortly before a band, and the next
  date's locate then starts right away.
- The mitigation here is a relaunch wrapper, not a code change. A band-aware locate is proposed
  below.

**Relaunched at 09:08:25Z.** `data/research/recheck-run.sh` (ignored; wrapper `sh` PID 90670)
checks that no collector is running. It waits so that each launch lands outside a band and at
least 120 s before the next one. It logs a dry run, then runs
`caffeinate -is python3 -u -B -s -m ingestion recheck --auto >> data/research/recheck.log 2>&1`:

- It relaunches **only on exit 5**, at most six launches in all, after waiting out the band.
- After `request failed after bounded retries` it waits a further 600 s, which is throttling
  rather than a band.
- Any other exit ends it: 0 complete, 1 partial or stopped, 3 schema, 4 access, 6 lock.
- The first launch's recheck is python PID 90689, run `74d38c9e`, started 09:08:26Z, with the
  same 85 dates.

**Power.** At 09:07Z the battery was at 99%, discharging, with 6:35 remaining, against an
estimated 5.9 awake hours. That is too close. The recheck needs mains power and an open lid to
finish in one sitting. A sleep loses nothing, since every page commits, but it stretches the run
and it can straddle bands.

Restart and stop commands (from `/Users/qaxlaptop567423/Documents/chicago_stolen_car`):

- Relaunch after a stop or reboot: `nohup sh data/research/recheck-run.sh >/dev/null 2>&1 &`
- Stop it: TERM the wrapper `sh` (90670) first, so it does not relaunch. Then TERM the recheck's
  python (90689) once. It stores what it has read and exits 1 (`partial`/`interrupted`). By PID,
  never by pattern.
- Progress: `grep -c ' verified: pages' data/research/recheck.log`. That count is cumulative
  over every recheck, and it was 121 before this launch.

Next:

1. Watch the recheck to its `=== recheck exit` line. Then confirm that `/api/meta` lists no
   recheck run, count verified, unreadable and unverified dates, and re-run the dry run.
2. Proposed, not started: schedule the locating reads as the group reads are scheduled. That
   means waiting for a clear window sized for `MAX_LOCATE_PROBES` requests before
   `locate`, on `feat/d1-recheck` with tests. Deploying it needs operator approval.
3. Put the undated-tail decision (`--continue-undated`) to the operator. It is about 15,700 pages
   if the listing's 558,198-row count holds (that count has read differently before). That is
   about 70 awake hours at 224/h, or about 7.7 wall days at a 38% duty cycle, on mains power.

### Fix: the recheck's locating reads are scheduled between rebuilds (2026-09-28, `167a3df`, not deployed)

This fixes the defect behind run `3dd90591`'s halt, described in the entry above. It is committed
and pushed on `feat/d1-recheck`, but it is **not deployed**. The running recheck (PID 90689) and
its relaunch wrapper still run `62146b0` from the main checkout, so relaunches depend on the
wrapper's band wait until then.

- **`ingestion/recheck.py`.** `_read_date` calls `wait_for_locate_window()` before a date's first
  `locate()` and before the re-locate in its attempts loop.
- **Window size.** `locate_estimate` gives `MAX_LOCATE_PROBES (16) × the mean of the last five
  request durations × 1.25`. That is 300 s at the 15 s seed, 120 s at 6 s a request, and about
  224 s at the ~11.2 s a request today's run implies. For reference, 2025-06-28's
  "295s read" is 21 requests.
- **Too-slow client.** A client too slow for the bound to fit in a clear window (mean above
  about 74 s) waits for the opening of the next window. The clamp leaves it one stop check of
  slack, so a late wake does not cost a whole further cycle.
- **Stops.** The stop rule now lives in one helper, `stopped_waiting`. A date stopped before its
  first group read leaves no record; pages its probes read stay stored. A date stopped after an
  attempt keeps that attempt's record.
- **Log line.** The wait line now names what it waits for, `... for a 300s locate` or
  `... for a 146s read`, and prints the unclamped estimate.
- **Unchanged:** happy-path requests, verification, statuses, exit codes, the CLI and the dry
  run's output. `TransientSourceFault` is still not caught per date.

Tests (`tests/test_recheck.py`, synthetic fixtures):

- The fake source records each request's instant and can answer any request made inside a band
  with the error page. The new assertion `assertNoRequestInsideABand` checks each request's
  whole span.
- Eleven new tests cover these cases:
  - an invocation that starts mid-band;
  - the next date's locate after a read that ends near a band;
  - a multi-date run with no request in a band;
  - a seven-probe locate given its full window;
  - a ten-probe re-locate;
  - a client too slow for the bound;
  - a clamped locate that wakes 2 ms late;
  - stops before the first locate, before a re-locate with no attempt, and before a re-locate
    after an attempt;
  - the window formula.
- One existing stop test was re-aimed so it still stops in the group-read wait after the locate.
  Otherwise it would silently have become a duplicate.
- `python3 -B -m unittest discover -s tests -p 'test_*.py' -q`: **536 tests OK** (525 before).

Review:

- An 8-agent workflow ran: one implementer, reviewers through three lenses (control flow, tests
  and mutation, operations and doc truth), a skeptic per lens, and one fixer.
- The skeptics confirmed 12 findings, all applied:
  - three test gaps that let mutants survive;
  - an existing test that the change had silently re-aimed;
  - a clamp that had become load-bearing but was untested;
  - a clamp that could miss its opening second;
  - log lines that could not tell a locate from a read;
  - five doc sentences that were overstated or wrong.
- One finding was refuted as pre-existing: a `KeyboardInterrupt` during a locate leaves a
  status-less entry. That entry is harmless, because only `verified` removes a date from later
  runs.
- Afterwards, four mutants were run independently of the workflow:
  - no first-locate wait;
  - no re-locate wait;
  - a one-request window;
  - no slack.
  Each fails the suite.
- Models: the implementer and fixer were requested as, and ran on, `claude-opus-5` at high
  effort (their transcripts record it). The reviewers, skeptics and this session ran on
  `claude-opus-5-5`.

Deploy (needs operator approval, and only while no recheck or collector is running):

```
cd /Users/qaxlaptop567423/Documents/chicago_stolen_car
git fetch origin && git merge --ff-only origin/feat/d1-recheck && git push origin build/initial-platform
python3 -B -m unittest discover -s tests -p 'test_*.py' -q
```

No server restart is needed, because nothing under `server/` or `src/` changed.

Next: unchanged from the entry above. Watch the recheck to its exit, then put the deploy and the
undated-tail decision to the operator.

### Recheck launch 1: 16 dates verified, then a halt after an unreadable date; launch 2 running (2026-09-28, 11:30Z)

**Launch 1** (run `74d38c9e`, 09:08:26–10:57:25Z, deploy `62146b0`) took up 21 of its 85 dates:

- **16 verified**, with 98 new rows over 221 pages. The largest gains were 2025-10-05 (39),
  2025-08-01 (19), 2025-07-14 (17) and 2025-06-29 (10).
- **4 unreadable:** 2025-05-10, 2025-06-14, 2025-08-14 and 2025-10-06.
- **1 left without a status:** 2025-10-17, the date being located when the run halted. It is
  offered again.
- 20 dates were concluded in 1 h 49 min, about 11 an hour.
- Request time rose during the run:
  - about 11 s at the start (2025-06-28's "295s read" is 21 requests);
  - about 31 s by the end (2025-09-01's "614s read" is 16 requests).

**The halt.** 2025-10-06 was given up at page 8,482. The next date's first locating read then
went out at 10:57Z, inside the :56:30–:01:30 band. It got the error page, and so did its
neighbour read, so the run ended `failed`/`source_fault` with exit 5. This is the defect
`167a3df` fixes, recurring mid-run as the 09:10Z entry warned it could.

- Both mid-run halts so far came straight after an unreadable date: this one, and `ca7a3ce9`'s
  at 21:57:27Z on 2026-09-25, after 2025-06-14.
- The group-read estimate does not budget for giving a page up. That path is the client's
  bounded retries, a neighbour read, a 60 s wait and a second try. It can run the clock past
  the window the read was scheduled into, and the next date's locate then starts late.
- For an unrenderable record, which answers HTTP 500, the give-up path ends only its own date,
  even inside a band. A neighbour read there leaves the all-500 failure to stand, so the date
  is `failed`. A second try there becomes `unreadable`. Both are offered again.
- The run halted on the next locate, and `167a3df`'s wait before every locate covers that.

**Launch 2** (run `09cb1149`) started at 11:01:45Z, after the wrapper had waited out the band
(260 s).

- Its dry run lists **69 dates**: 773 pages, 1,118 requests, estimated at 16,770 s (4.7 h).
- Request time is back to about 10 s: 2025-10-17's "192s read" is 15 requests. That fits the
  source throttling a long-running client (SOURCES.md), which a fresh process escapes.

**The unreadable dates, read again:**

| Date | `ca7a3ce9` (09-25) | launch 1 (09:xxZ) | launch 2 (11:xxZ) | Pages of the date |
| --- | ---: | ---: | ---: | --- |
| 2025-05-10 | page 6,836 | 6,838 | 6,832 | 13 pages |
| 2025-06-14 | 7,208 | 7,207 | 7,199 | about 7,198–7,212 (2025-06-15 begins on 7,212) |
| 2025-08-14 | not offered | 7,917 | **verified**, 7,917–7,927 | 7,917 is shared with 2025-08-13 |
| 2025-10-06 | not offered | 8,482 | 8,477 | about 8,476–8,484 (2025-10-05 ends on 8,476) |

- **2025-08-14 is verified.** Launch 2 read all 11 pages, 187 served, 187 distinct, 0 new.
  - Launch 1 had failed on page 7,917. That is the date's first page, which it shares with the
    tail of 2025-08-13. The blank pass skipped page 7,910 just after 2025-08-13.
  - The range did not shift between the two launches. Launch 2's read ended on 7,927, the page
    launch 1 found 2025-08-15 beginning on.
- **Within each date, the failing page moves between reads**, by up to eight pages.
- **Not obviously the list shifting.** SOURCES.md (2026-09-24) says a failing page moves
  because the list shifts as tows are added and released.
  - 2025-08-14's pages come later in the list than 2025-05-10 and 2025-06-14, and launch 2
    found them where launch 1 had left them.
  - A shift that carried those two dates' failures six and eight pages back would therefore
    have to have come before launch 1 read the 2025-08 dates.
- **An explanation that fits.** Each of these dates holds one record the source cannot render.
  Its place among that date's own rows changes from rebuild to rebuild, so whichever of the
  date's pages holds it fails.
  - A date that only shares a boundary page with such a date fails only when the record lands
    on that shared page. That would explain 2025-08-14.
  - This is not proven. Either way, an `unreadable` date is worth offering again, which
    `--auto` already does.

Restart and stop commands are unchanged from the 09:10Z entry, except that each launch has its
own recheck python. Launch 2's is PID 33126. `pgrep -P 90670` names the current one; TERM it by
that PID, after the wrapper.

Next:

1. Watch launch 2, and any further launches, to the wrapper's last `=== recheck exit` line.
2. Then:
   - confirm `/api/meta` lists no recheck run;
   - count verified, unreadable and unverified dates over runs `74d38c9e`, `09cb1149` and any
     later ones;
   - re-run the dry run.
3. Put these to the operator:
   - mains power;
   - deploying `167a3df` (only while nothing collects);
   - the undated tail.

### Recheck finished: 192 of 209 dates verified, 1,344 rows recovered; two locate defects found (2026-09-29, 00:50Z)

**Launch 2** (run `09cb1149`, 11:01:45–17:42:34Z, deploy `62146b0`) took up all 69 of its dates
and ended `partial`/`dates_unverified`. The wrapper exits 1 on that and does not relaunch, so
the recheck is over.

- **52 verified**, 499 new rows, over 633 date pages; 1,280 pages committed.
- **15 unreadable:** 2025-05-10, 06-14, 10-06, 11-04, 12-04, 12-21; 2026-01-03, 01-22, 02-08,
  03-18, 04-07, 05-09, 05-31, 06-29, 07-11.
- **1 failed:** 2025-11-23. **1 unlocated:** 2026-09-06. **0 unverified.**
- 69 dates in 6 h 41 min, about 10.3 an hour, with no halt.
- The largest gains were 2026-08-15 (57), 2026-08-14 (45), 2026-07-26 (42), 2026-05-30 (38),
  2025-11-12 (35) and 2026-07-22 (30). 26 of the 52 verified dates gained nothing.
- 2026-06-13 verified on its second attempt, after page 10,882 "came back in a different order"
  on the first, a read across a rebuild.
- By `first_seen_at`, launch 1 added 108 rows and launch 2 added 602. The two counts differ
  from the runs' `new` totals (98, 499) because a date's boundary pages also add rows of the
  neighbouring dates. `cpd-find-my-car` now holds 242,038 rows.

**Over every recheck run** (`ca7a3ce9` and the others before it, `74d38c9e`, `09cb1149`): 209
dates offered, **192 verified**, 15 unreadable, 1 failed, 1 unlocated, and **1,344 new rows**.

**Checks after the exit:**

- `/api/meta` names no recheck run and contains no `recheck` string.
  - `lastUpdated` is 17:42:34Z; `dateRange` is 1991-08-29..2026-09-27.
  - The `cpd` source status reads `failed`. That comes from coverage run `979e18b8`
    (`failed`/`source_fault`, resumable), not from the recheck.
- `python3 -B -s -m ingestion recheck --auto --dry-run` lists **17 dates**: the 15 unreadable,
  2025-11-23 and 2026-09-06. It estimates 190 pages, 275 requests and 4,125 s (1.1 h).

**Where the unreadable pages fell**, set against the pages the blank pass skipped:

| Date | Failing page (launch 2) | Nearest blank-pass skip |
| --- | ---: | --- |
| 2025-05-10 | 6,832 | 6,836 |
| 2025-06-14 | 7,199 | none nearby |
| 2025-10-06 | 8,477 | 8,478 |
| 2025-11-04 | 8,759 | 8,761 |
| 2025-12-04 | 9,060 | 9,066 |
| 2025-12-21 | 9,236 | 9,236, 9,241, 9,243 |
| 2026-01-03 | 9,362 | 9,358 (after 2026-01-02) |
| 2026-01-22 | 9,534 | 9,530 |
| 2026-02-08 | 9,679 | 9,675 |
| 2026-03-18 | 10,047 | none nearby |
| 2026-04-07 | 10,253 | 10,254 |
| 2026-05-09 | 10,546 | 10,550 |
| 2026-05-31 | 10,778 | 10,778 |
| 2026-06-29 | **10,931, not a page of the date** | 10,935 (after 2026-06-18) |
| 2026-07-11 | 11,178 | 11,177 |

- 12 of the 14 failures within their own dates lie within six pages of a blank-pass skip.
  2025-06-14 and 2026-03-18 have none nearby.
- Page 9,358, skipped by the blank pass, read cleanly in launch 2 as 2026-01-02's last page.
  This fits the 11:30Z entry's reading that the unrenderable record moves within its date.

**Defect 1: a locate probe that lands on another date's unrenderable page makes the date
`unreadable`.**

- 2026-06-28 was verified on pages 11,023–11,038, so 2026-06-29 begins on page 11,038. Its
  failing page, 10,931, is about 107 pages earlier.
- 10,931 is the locate's first guess, `held_before(date) // 20 + 1`. That guess falls short:
  over launch 2's verified dates it was 73 to 113 pages before the date's first page (median
  105). So the first probe usually lands on an earlier date's pages. The cause of the
  shortfall is not yet established.
- `locate` calls `read_page`, and `read_page`'s give-up path raises `UnreadablePage`.
  `read_date` then records the whole date as `unreadable`, although no page of it was read.
- `read_page`'s neighbour read had just rendered page 10,932, which a probe could use instead.

**Defect 2: a probe landing inside a date walks back one page at a time.**

- When a probe's page begins on the date itself, `locate` steps back by
  `held_between(date, first_date) // 20 + 1`. That is `held_between(date, date) // 20 + 1`,
  which is 1. This holds even when a probe before the date has already set `low`, so the
  search could bisect.
- The pages saved during 2026-09-06's locate (16:46:34–16:48:32Z, by `last_seen_at`) match
  this. The first probe fell on 2026-08-28/08-29 and the second on 2026-09-05. The next
  fourteen, about 7.5 s apart, each held only 2026-09-06 rows. The run then logged "could not
  be located within the probe bound".
- The date holds 355 rows now (331 before the run), about 18 pages. A probe that lands near
  its end cannot walk back to its first page within `MAX_LOCATE_PROBES` = 16.

**2025-11-23 failed** at about 12:50Z, after the client's bounded retries. The recheck's line
names no reason (`62146b0` added one to the driver's line only), so the cause is not recorded.
It is offered again.

Restart state:

- Nothing collects. Coverage run `979e18b8` rests at committed page 12,205 with frontier
  2026-09-27; `--continue-undated` resumes it.
- The server (PID 76148) runs `62146b0` code from the main checkout. `167a3df` is not deployed.
- The machine is on battery.

Next:

1. Fix both locate defects on `feat/d1-recheck`, and name the reason on the recheck's `failed`
   line. Do not deploy.
2. Put these to the operator:
   - mains power;
   - deploying `167a3df` and the locate fix, only while nothing collects;
   - re-running `recheck --auto` for the 17 dates (about 1.1 h);
   - the undated tail through `--continue-undated`: about 15,700 pages, about 70 awake hours,
     on mains power.

### Fix: locate carries on past unreadable probes and steps back by whole groups (2026-09-29, `88d86f2`, not deployed)

This fixes both locate defects in the entry above. It also names a failed date's reasons on the
recheck's own line. The fix is committed and pushed on `feat/d1-recheck`, but it is **not
deployed**. The main checkout and the server still run `62146b0`, and `167a3df` is not
deployed either.

**Defect 1: an unreadable probe decided the date.**

- `locate` now absorbs an `UnreadablePage` from a probe instead of raising it. The page and what
  it cost are kept in `self.absorbed`, which each search resets.
- The search carries on from page + 1, which the neighbour read has just shown renders. If the
  bracket has no room for page + 1, it uses the nearest unread page inside the bracket
  (`unabsorbed_page`; a tie goes to the later page). If nothing unread is left in the bracket,
  it hands `high` on to `group_start`.
- Each absorbed probe still counts against the 16. At most `MAX_UNREADABLE_PROBES` = 2 are
  absorbed in one search. A third raises as before, with a log line of its own saying so. That
  limit is a judgement, not a measurement.
- An absorbed page is never probed again in the same search. It would say no more the second
  time, and it would cost another 60 s recheck.
- After an absorbed probe, the next probe waits for a fresh locate window, because the absorbed
  probe's retries, neighbour read and 60 s wait overrun the window reserved for it. A stop seen
  in that wait raises `_StopRequested`, and the date leaves no record.
- **Budget.** `read_budget` adds the cost of an absorbed page that the step-back or the read can
  reach, from `located − 1 − MAX_BACKSTEPS` to `located + held // 20 + 4`. The page would be
  paid for a second time.
- **Too wide.** `refuse_too_wide` also tests the read a re-locate schedules. Before, only the
  first search's read was refused as `too_large`.

**Defect 2: walking back one page at a time inside a date.**

- A second probe whose page begins on the date the search already met now steps back by that
  group's held rows, `(held_between + held_on(group)) // 20`.
- The step is measured from `entered`, the page the search met the group on, and is never
  shorter than twice the stretch already walked.
- The undated tail, which holds no dated size, bisects instead. So does a page past the
  listing's end.
- A whole-group step that leaves the bracket bisects, even while `low` is still 0.
- What remains of the page-at-a-time walk is the forward step from a probe short of the date,
  where this database holds few rows between the two.

**Failed line.** It now names what each attempt answered, for example
`(500, 500, no response)`, through `describe_statuses`. 2025-11-23's cause went unrecorded for
lack of this.

**Unchanged:** statuses, exit codes, the CLI and the dry run. `TransientSourceFault` is still not
caught per date.

Tests (`tests/test_recheck.py`, synthetic fixtures):

- `python3 -B -m unittest discover -s tests -p 'test_*.py' -q`: **572 tests OK** (536 at
  `0799b5a`).
- New tests cover:
  - absorbed probes, the third one, and never re-probing an absorbed page;
  - the window wait and the stop inside it;
  - the per-search reset;
  - the budget's reach, both ends;
  - the second search's re-estimate and its `too_large` refusal;
  - the whole-group step, its doubling floor, and the undated and past-the-end bisection;
  - `unabsorbed_page`;
  - the failed line's statuses.
- Nine pinned request sequences were re-derived for the new search.
- One test was moved to a new fixture and renamed `..._does_not_probe_it_again`, because a
  bisection can no longer land on an absorbed page with room to move off it.
- Two fixtures were changed, so that each still reaches the case its test names.

Review:

- Round 1 was a workflow with one implementer, three review lenses (search correctness,
  timing/stop/operations, tests and docs), a skeptic per lens, and one fixer. The skeptics
  confirmed 14 of 15 findings and refuted 1.
- Round 2 had the same shape: 8 agents. The skeptics confirmed all 11 findings. Among them:
  - the whole-group step was measured from the probe, which counted the walked pages twice and
    turned verified dates `unlocated`;
  - a re-located read was not refused as `too_large`;
  - the undated tail was still walked a page at a time;
  - the statistics had been measured against round 1 rather than HEAD;
  - five test gaps;
  - `read_budget`'s lower bound;
  - an unsupported claim about run `ca7a3ce9`.
- Models: the implementer and fixer were requested as, and ran on, `claude-opus-5` at high
  effort. The reviewers, skeptics and this session ran on `claude-opus-5-5`.

My own check of the final tree against HEAD `0799b5a`, on synthetic fuzz fixtures in `/tmp`:

- **Fault-free, 4,800 listings.** This includes 1,200 wider listings with 2–6 dates, undated
  tails, and rows the database is missing or holds that the source lacks.
  - 246 dates that ran the probe bound out now verify, and none go the other way.
  - On dates both trees verify, mean requests fall from 23.70 to 22.96 (from 22.10 to 21.37 on
    the wider set). The largest increase is +6, in 4 cases.
- **Fault fuzz, 1,500 listings** with broken pages and requests timed into bands:
  - verified rises from 869 to 929;
  - invocations ended on the error page fall from 37 to 19;
  - unlocated falls from 27 to 0;
  - requests inside a band fall from 129 to 75.
- **Correction to the commit message:** `too_large` rose from **90** to 120, not from 108.
  `failed` rose from 64 to 73, mostly among dates HEAD gave up `unreadable`.
- Five dates HEAD verified are lost. I replayed each one:
  - **Three to `failed`.** A second broken page lies beside the first, or past the listing's
    end, so the neighbour read fails. Both trees share that policy; the new search only probes
    different pages.
  - **One to `too_large`.** The widened budget counts an absorbed page that the step-back could
    reach but never reads. That takes the estimate to exactly 1,500 s. The effect is
    conservative, and live it matters only within about 200 s of the limit.
  - **One to the error page.** A 70 s-per-request client meets a group that begins exactly on
    a page boundary. The whole-group step from `entered` overshoots the group's head, and
    bisecting back takes 8 probes where HEAD took 3. The first search's window, sized from the
    15 s seed, then runs into a band.
- The fixtures over-represent both shapes:
  - every fixture group is a multiple of the 4-row page, so every group starts on a page
    boundary, where about one source group in twenty would;
  - broken pages are far denser than the 15 unreadable dates over 12,000+ pages.
- `docs/SOURCES.md` records these figures and trade-offs.

Open items:

- The low side still steps forward by `held_between // 20`, a page at a time where the database
  holds few rows between.
- `read_estimate` understates a read where the source holds far more rows than the database.
- `read_page`'s 60 s give-up recheck is not scheduled against the bands.
- The first locate is sized from the 15 s seed, which is too short for a client much slower
  than the live 7–11 s a request.
- A group that begins exactly on a page boundary, met on its second page, costs extra probes.
- Why the first guess falls 73 to 113 pages short (median 105) is still unexplained.

Deploy (needs operator approval, and only while no recheck or collector is running). It
fast-forwards the main checkout over both `167a3df` and `88d86f2`:

```
cd /Users/qaxlaptop567423/Documents/chicago_stolen_car
git fetch origin && git merge --ff-only origin/feat/d1-recheck && git push origin build/initial-platform
python3 -B -m unittest discover -s tests -p 'test_*.py' -q
```

No server restart is needed, because nothing under `server/` or `src/` changed.

Restart state (10:43Z):

- Nothing collects or rechecks.
- Coverage run `979e18b8` rests at committed page 12,205 with frontier 2026-09-27.
  `--continue-undated` resumes it.
- The server (PID 76148) runs `62146b0` code from the main checkout, which is at `5a54d95`.
- The machine is now on mains power: AC, 99%, finishing charge.

Next (each needs the operator's approval):

1. Deploy `167a3df` and `88d86f2` with the commands above, while nothing runs.
2. Re-run `recheck --auto` for the 17 dates (about 1.1 h). Start with
   `python3 -B -s -m ingestion recheck --auto --dry-run`, then run
   `caffeinate -is python3 -u -B -s -m ingestion recheck --auto >> data/research/recheck.log 2>&1`.
3. The undated tail through `--continue-undated`: about 15,700 pages and about 70 awake hours.
   It needs mains power, the lid open and a stable network.
4. Later: check the date bounds against advertised counts, geocode, and write the final docs and
   PR.

### Coverage audit: the dated range is continuous, and nine public statements mislead (2026-09-29, 18:20Z)

This entry covers the plan item "verify actual loaded date bounds and gaps". It was read-only:
the database was opened `mode=ro`, `/api/meta` was read a few times, and no ingestion command
ran and no process was signalled. Nothing is deployed and nothing changed in code.

**How it ran.** Workflow `wf_98ae4e98-057` used 8 agents: four auditors (dates, mapping, public
claims in the API and UI, and the recheck) and one skeptic per audit. Each skeptic re-ran the
figures and tried to refute each finding. All of them inherited this session's model,
`claude-opus-5-5`. The skeptics confirmed 17 of 30 findings. Below, "skeptic-raised" marks
points a skeptic added that nobody checked a second time.

Measured, and reproduced by the skeptics:

- **Find My Car:** 242,038 rows, of which 241,476 are dated and 562 undated.
  - Every day from 2022-11-12 to 2026-09-27 has rows: 1,416 of 1,416.
  - The last 14 days are 1.004 of a same-weekday baseline, or 0.984 against an 8-week
    same-weekday mean. Either way, there is no recent shortfall.
- **Contiguous starts:**
  - PVTTOW from 2022-11-12.
  - TOW from 2024-07-19, 801 of 801 days.
  - Before 2022-11-12 there are only 1,326 rows, on 1,021 of 11,398 days.
  - The 1991-08-29 lower bound is one CTYTAG row. The earliest TOW is 2000-01-06 and the
    earliest PVTTOW is 2013-12-28.
- **The frontier day, 2026-09-27,** holds 64 rows. All were read 07:50:37–07:51:27Z, about 02:50
  CDT. No Find My Car row is dated later.
- **Crimes:** 447,609 rows, dated 2001-01-01 to 2026-09-11. The last run was `4d6304e6` on
  2026-09-21, and nothing is dated after 09-11, 18 days ago.
- **Undated rows:** the 562 loaded are about 0.18% of the roughly 313,688 advertised (the per-type
  sum of 2026-09-21).
  - Loaded against advertised, by type: STLVEH 76 / 178,524, REPOSS 325 / 72,224, STLPLT
    101 / 21,889, CTYTAG 16 / 16,408, LSTPLT 20 / 10,974, SIRVEH 20 / 227.
  - FLNYVEH and FRGNREC are not loaded at all.
- **Unmapped Find My Car rows:** 4,990.
  - 706 have a block that already has a centroid. They wait only on a geocode pass. The last pass
    ran at 2026-09-27T07:57:24Z, with the coverage run's final chunk.
  - 3,796 have no centroid.
  - 488 have no parsable block.
  - All 710 rows first seen since that pass are unmapped.
- **Crime rows at a block centroid:** 3,389 (0.76%) have no published coordinates and are drawn at
  a derived block centroid.
- **Recheck state** matches the entry at 2026-09-29 00:50Z:
  - 209 dates offered and 192 verified.
  - 15 unreadable, 1 failed (2025-11-23) and 1 unlocated (2026-09-06).
  - 1,344 is the sum of the cursors' `new`; 1,506 rows were first seen inside the recheck
    windows.
  - The 17-date plan reconstructs to 3,645 held, 190 pages, 275 requests and 4,125 s.
- **Blank-pass skipped pages:** the 49 in `979e18b8`'s cursor split three ways.
  - 2 fell inside a verified date's re-read: pages 7,224 and 9,358.
  - 14 are on open target dates.
  - 33 are on dates the band-only recheck never targets. Examples: 2025-05-13, 2025-08-09,
    2025-12-11, 2026-01-23, 2026-02-25, 2026-04-14/15, 2026-06-15, 2026-07-18 and 2026-09-26.
  - About 39% of rows on 2025–26 dates were already held from the TOW pass, so a skip loses about
    12 net rows. That is roughly 400 rows on the untargeted dates and 560 in all.
  - The public warning's "up to 1260" bound and the entry at line 1485 disclose the loss.
    Nothing in the plan recovers it.
- **Freshness:** the 20,011 Find My Car rows that count as fresh are all rows the 09-28 rechecks
  re-read. What freshness reflects is which dates a recheck covered.

Confirmed findings, public (API and UI):

1. **The backfill warning is wrong.** It says records after 2026-09-27 are only partially
   collected, and that recent months are underrepresented.
   - The text is in `server/catalog.ts:151-161`, `src/lib/backfill.ts:144-156` and
     `docs/API.md:51`.
   - The dated range is complete up to the boundary. `crawl.log:509` records "DATED BOUNDARY
     REACHED at page 12205".
   - What is left is the undated tail. Dated rows since 2026-09-27 are not collected at all, and
     finishing the backfill will not collect them either (see the first skeptic-raised point
     below).
   - `backfill.ts:25/67` still counts PVTTOW as a pending type.
2. **The status badge says the run failed.** CPD shows `status: "failed"` with a critical
   "Coverage run failed" badge. In fact `979e18b8` stopped at the dated boundary by design.
   - Its `failed/source_fault` comes from chunk 46's :57 rebuild band, which came after page
     12,205 was committed. No page was lost.
   - `meta.ts:424-438` projects that exit faithfully. What misleads is the label.
3. **Run labels carry no scope.** "Latest attempt" (`latestRun`) and "Last completed run"
   (`lastCompletedAt`) both name the TOW-only DESC pass `61e59c40`, with no scope.
   - `latestRun` is ordered by `started_at`, but the source-wide run started earlier and ran three
     days longer.
   - `PublicRun` (`server/meta.ts:65-75`) has no scope field. Nothing public carries the
     coverage run's reason, pages or finish.
4. **The crimes lag text is out of date.** It says "exclude the most recent seven days" and "daily
   refresh".
   - The text is in `catalog.ts:101-102`, `shared/schema.sql:31`, `README.md:79` and
     `MethodologyPanel.tsx:137-138`.
   - This copy stops at 2026-09-11 and has not been refreshed since 09-21.
   - Crimes has no freshness TTL, so `staleCount` stays 0.
5. **The undated count reads as rare.** 562 undated rows are shown without saying that the
   undated tail is uncollected. So REPOSS, STLPLT, CTYTAG, LSTPLT and SIRVEH read as rare when
   they are simply not loaded.
6. **The unmapped wording is wrong for some rows.** The methodology text says "blocks that cannot
   be matched stay unmapped", and the per-record label says "No usable location".
   - The text is in `MethodologyPanel.tsx:111-114`, `src/lib/geo.ts:86` and `README.md:105`.
   - 706 of the 4,990 could be matched now. This is the user-facing side of confirmed operator
     finding 13.
7. **Minor: crime coordinates.** The map footnote (`MapPanel.tsx:387-389`) and the methodology
   bullet say official crime rows use the publisher's coordinates. 3,389 do not.
8. **Minor: open dates are undisclosed.** The 17 unverified rebuild-affected dates are not
   disclosed. Four of them are not among the unreadable-pages warning's 48 near-dates:
   2025-06-14, 2026-03-18, 2026-06-29 and 2026-09-06.
9. **Minor: stale labels come from recheck coverage.** The stale/fresh labels follow recheck
   coverage, and the API does not disclose it. The labels are accurate by their documented
   definition.

Confirmed findings, operator docs:

10. **The README snapshot is out of date.** The "Verified snapshot" (`README.md:129-139`, and the
    same figures at `docs/SOURCES.md:62`) still gives the 2026-09-20 figures. It is clearly
    labelled as a snapshot, but it says "174 CPD rows" and "not three years of tow history",
    and both are now wrong.
11. **Overstated history.** `SOURCES.md:159` says a traversal "yields decades of tow history". It
    should give the contiguous starts above.
    - `SOURCES.md:221-223` still states the boundary as 12,126 dated pages plus 15,755 undated.
      The boundary was reached at 12,205.
12. **The boundary line overclaims.** The line says "every dated record is collected"
    (`traverse.py:490-493`). The recheck later added 710 dated rows, dated 2025-06-14 to
    2026-09-21. That line is a stop condition, not a completeness check.
13. **The recheck never geocodes.** `recheck.py` has no geocode call and `recheck` has no
    `--geocode` flag. The only automatic pass is the traverse driver's, which runs after a chunk
    that advances.
    - No recheck entry or `SOURCES.md` section says so.
    - Line 769's "the remaining gap is entirely rows waiting on the next geocode pass" is wrong:
      those 369 rows have no centroid (269) or no block (100). This point is skeptic-raised.
14. **The Next list leaves out 47 unrecovered skipped pages.** It reads as if the 17 open dates
    were the dated range's only repair work.

Refuted, among others:

- The 2026-09-27 end bound, which is a correct bound and makes no completeness claim.
- The README mapped figures, which are labelled as a snapshot.
- The historic mapped percentages in PROGRESS, which were right when measured.
- The FilterPanel undated number.
- "Tow collected across every date".
- The budget and pages-committed labels, and `lastUpdated`.
- The 1,610 in `WhyTowsLookLow`, which was exact on 23 September.
- The `API.md:45` rationale.
- The claim that no indicator shows crimes aging.
- The 1,344 figure, and the skip warning's bound.
- The schema reason comment. It already lists `source_fault`; only `no_results` and
  `dates_unverified` are missing.

Skeptic-raised, not re-verified, with consequences for the plan:

- **The dated data is frozen at 2026-09-27, about 02:51 CDT.** `--continue-undated` resumes at page
  12,205. The listing sorts ascending with undated rows last, so each new dated tow lands before
  that page, and the tail pass never reads it. The recheck skips the frontier date by design
  (`recheck.py:378-380`). Collecting 2026-09-27 onward needs a separate dated pass.
- **The tail is not stable.** `SOURCES.md:165` says "Sorted ASC, new rows append past the end and
  pages already traversed keep their contents". That does not hold in the undated tail.
  - New dated rows, about 200–340 a day, push the tail forward by 10–17 pages a day. That gives
    repeats, which are harmless.
  - Dated rows that drop out upstream pull the tail back, and undated rows are then skipped.
  - At about 7.7 wall days, this matters for the tail decision.
- **The 17-date re-run will probably verify at most about 3 dates**: 2026-06-29, 2026-09-06 and
  2025-11-23.
  - 14 of the 15 unreadable dates failed on a page of their own date. Repeat reads failed every
    time, for example 2025-05-10 in 3 of 3 attempts.
  - `88d86f2` changes only the locating reads, not how a date's own pages are read. The re-run
    is still cheap, and partial reads still recover rows (90 so far on the open dates).
- **The first guess's shortfall has a likely cause: duplicate listings.** The database stores each
  record once.
  - The coverage cursor counts 1,570 repeats from page 4,186, about 78 pages. Skip losses account
    for about 28 more.
  - So `SOURCES.md`'s "because the source holds rows this database does not" is largely wrong.
  - Page-anchor brackets are inflated by about 1.1 duplicates per day of span, so the open dates'
    likely shortfall is about 150 rows, not up to 400.
- **The default map is a narrow slice.**
  - It draws the newest 3,000 mapped rows (`server/query.ts:241, :357`). Today all of them are
    Find My Car tows dated 2026-09-16..27, so it shows no official theft report.
  - Find My Car rows sit on centroids, so the 3,000 markers fall on 1,509 positions, up to 72 on
    one spot.
  - Nothing says the sample is the newest records, or that markers stack.

Restart state (18:20Z):

- Nothing collects or rechecks.
- The main checkout and the server (PID 76148) are at `5a54d95`, running `62146b0` code.
  `167a3df` and `88d86f2` are not deployed.
- Coverage run `979e18b8` rests at committed page 12,205, frontier 2026-09-27.
- The machine is on battery: 89%, discharging.
- Audit scratch is in `/tmp/cva_audit/` (not kept).

Next (each needs the operator's approval unless marked otherwise):

1. Deploy `167a3df` and `88d86f2` with the commands in the entry above.
2. Run a geocode pass: `python3 -B -s -m ingestion geocode`. It is local SQL, about 1.5 s, but it
   writes the database. It maps the 706 matchable rows.
3. Correct public findings 1–9 and operator findings 10–14 on `feat/d1-recheck`. This is code and
   docs work for review; it has no effect until deployed. Deploying it needs a server restart,
   because `server/` and `src/` change.
4. Re-run `recheck --auto` for the 17 dates, as in the entry above. Expect few to verify.
5. Refresh crimes past 2026-09-11.
6. Before the undated tail, decide two things:
   - how to handle the tail's drift;
   - how 2026-09-27 onward gets collected, for example a dated pass that starts just below page
     12,205.
7. Then the undated tail through `--continue-undated`: about 15,700 pages and about 70 awake hours,
   on mains power.
8. Later: decide whether to target the 33 untargeted skip dates. Most such reads end unreadable.

## 2026-10-01: data operations, honest public status, `recheck --recent`, a representative map (05:10Z)

The operator approved three operations (deploy the locate fixes, a geocode pass, a crimes refresh)
and declined none; they did not approve the 17-date recheck, a server restart or a deploy of what
is below. Everything below the "Operations" heading is committed on `feat/d1-recheck` and pushed,
and **none of it is deployed**.

### Operations (all done, all verified)

- **Deploy of `167a3df` + `88d86f2`** (about 04:20Z): `git merge --ff-only origin/feat/d1-recheck`
  and `git push origin build/initial-platform` moved the main checkout `5a54d95` to `cceea27`.
  No collector ran, nothing under `server/`, `src/` or `shared/` changed, so no restart. 572 tests OK.
- **Database backups** (`data/backups/`, ignored; SQLite backup API, `integrity_check` ok):
  `vehicles-pre-geocode-20261001.sqlite` (689,647 events) and `vehicles-verify-20261001.sqlite`
  (690,212 events, taken after the operations below). Disk was at 94% with 12 GB free; delete with
  `rm data/backups/vehicles-*-20261001.sqlite*` once they are no longer wanted.
- **Geocode pass #1** (04:21Z): assigned **706** Find My Car rows, 0 invalidated; unmapped Find My Car
  4,990 to 4,284.
- **Crimes refresh** (`python3 -u -B -s -m ingestion crimes --since 2001-01-01 --max-pages 100 --refresh`,
  04:22:39Z to 04:39:08Z, 90 pages, exit 0, run `36d198ad`): 448,171 rows seen; the table now holds
  **448,174** rows dated 2001-01-01..**2026-09-21** (was 447,609, to 2026-09-11). The three extra rows
  were held already and not served this time; nothing is ever expired by a run.
- **The refresh reset derived centroids**: `chicago-crimes` unmapped went 260 to 3,651 until
  **geocode pass #2** (about 04:41Z) restored it to 260 (mapped 447,914). Always pass `--geocode` or
  run `geocode` right after a crimes import. Four new block centroids (33,081 to 33,085) also mapped
  four more Find My Car rows (4,284 to 4,280).
- State now: Find My Car 242,038 rows, 237,758 mapped, 4,280 unmapped (3,792 have a block and no
  centroid, 488 no usable block, none waiting only on a pass), 562 undated.

### Design and verification of the code work

- Four read-only designs (Opus 5.5, xhigh) each went to a skeptic (Sonnet 5.5, medium) that tried to
  refute its facts; **all four came back `needs_changes`** (5, 3, 5 and 8 confirmed corrections), and the
  corrections were written into the implementers' instructions. Models were checked in the agent
  transcripts: 4 designers `claude-opus-5-5`, 4 skeptics `claude-sonnet-5-5`. Effort is as requested; the
  transcripts do not record it.
- Implementation, adversarial review and fixes ran on Sonnet 5.5, medium, in the sibling worktree
  `/Users/qaxlaptop567423/Documents/chicago_stolen_car-frontier`. I re-ran every suite myself after each
  stage; the figures below are mine, not the agents'.

### What was built (commits on `feat/d1-recheck`)

- `c84aadb` **public status**: `backfill.stage` (`dated`/`undated`/`null`) read from the coverage run's
  cursor with the traverse driver's own pause test; a coverage run that faulted after passing the dated
  records reads `partial` instead of `failed`, and its coverage note says when it last ended; `PublicRun`
  gains `scope`/`recordType`/`order`; `SourceMeta` gains `coverageRun`/`lastCompletedRun`; new warnings for
  the crimes lag, tow dates no re-read verified, and what freshness reflects; MonthlyTrend shows a
  "not collected" band instead of zeros. Every sentence is derived from run state and stays true after a
  `--recent` refresh. Checked on the real data (port 3101 server, verify copy): CPD `status: partial`,
  `stage: undated`, the warnings read as designed.
- `e7913ea` **`recheck --recent [--lookback N] [--geocode]`** (Change A of the frontier design): derives the
  dates from the frontier through today that no recheck settled, reads each whole inside a clear window,
  sizes reads from a 90-day row ceiling, retires a date after three verdicts against it (a transient
  failure counts as nothing: I narrowed this rule after review), and leaves `--auto`/`--dates` untouched.
  **`recheck --auto --dry-run` output is byte-identical to the deployed commit** (cmp, 1,519 bytes).
  Read-only dry run on the live database: 8 dates 2026-09-23..09-30, 200 pages, 240 requests, estimated
  3,600 s, floor 484 rows, 0 retired. **It has not run against the source.**
- `4d806a5` **map sample**: above 3,000 matches the points are an evenly spaced, id-ranked sample of
  exactly 3,000 instead of the newest 3,000 (which on the default selection were all Find My Car tows
  dated 2026-09-16..27, so the default map showed no theft report). Heatmap and response shape unchanged.
  The first version ranked by the events order; it was about twice as slow, so id order is used and the
  newest matching row is no longer guaranteed to be drawn.
- `b25d06a` **client wording**: records at one exact position share one marker; the footnote states shown
  and total counts from the response and that the colour mix is not a ratio between two sources; a record
  picked in the table is ringed even if the sample does not draw it; "No usable location" is now "Not
  mapped" with a three-case reason; undated-type hints gated on `backfill.stage`; crime rows described
  as sitting at published coordinates or at a derived block centroid; the badge describes the coverage run.
- `59b2986` **docs**: the boundary facts (first all-undated page **12,184**; **12,205** is the last committed
  page after a 22-page overshoot), measured and dated README figures, the `recheck --recent` design in
  SOURCES.md, the declined undated tail, and the 2026-10-01 operations above.

### Verification (mine, on the final tree)

- `python3 -B -m unittest discover -s tests -p 'test_*.py' -q`: **616 OK** (572 at the start of the day).
- `npm test`: **349 passed in 22 files** (252 at the start of the day). `npx tsc --noEmit -p .` clean.
  `npm run build` passes.
- Chrome (Playwright, headless) at 1440x900 and 390x844, light and dark, against the worktree server on
  the verify copy: 0 console errors, 0 page errors, no horizontal overflow, header not overlapping. The
  default map returned 3,000 points of 685,611 spread across 2001-2026 and both sources. Screenshots are
  in `data/research/shots/` (ignored); I looked at the desktop, mobile-dark, methodology and unmapped views.
  Not verified on real data: the monthly "not collected" band (it cannot appear until data passes the
  frontier month; seen only on an intercepted response).
- Review defects fixed after the first pass include: a retire rule that a source outage could trip; a
  public sentence claiming the sample spans every period; five factual errors in the new docs (for
  example "only 76 undated rows carry a block", which is 81).

### Measured performance (a finding, not caused by this work)

Warm, five runs, quiet machine, 2026-10-01: production (old code, live database) `/api/meta` 837 ms,
`/api/summary` 810 ms, `/api/map` points 542 ms, `/api/events` 489 ms. The worktree HEAD on the verify
copy: 851, 803, **614**, 482 ms. Only the map request moved (+72 ms, the sampling). The server is
single-threaded and synchronous, so one page load blocks it for about 2.7 s. An agent-run timing that
disagreed by 3x was taken while three agents ran test suites; it is not used.

### Not deployed, and what each deploy needs

Production (PID 76148, port 3001) still runs `62146b0` code from the main checkout at `cceea27`.
Deploying the five commits above needs the operator's approval of all of:

1. The default map's point set changes meaning (`docs/API.md` map-points sentence).
2. A server restart and a client rebuild, together (an older client against the new server shows the
   new status next to the old pending-type text; `docs/API.md` has the compatibility note).
3. Optionally updating the live `sources.coverage` text of `chicago-crimes` (still "Daily refresh
   excluding the most recent seven days") and of `cpd-find-my-car` ("many stolen-vehicle rows carry no tow
   date"): the schema seed is `INSERT OR IGNORE`, so only fresh databases get the new text. The computed
   warnings are already correct; only the source card's static blurb is stale.

Commands, only while nothing collects (check `ps -axo pid,command | grep 'ingestion'` first):

```
cd /Users/qaxlaptop567423/Documents/chicago_stolen_car
git fetch origin && git merge --ff-only origin/feat/d1-recheck && git push origin build/initial-platform
python3 -B -m unittest discover -s tests -p 'test_*.py' -q && npm test && npm run build
kill 76148        # the listener from lsof -tiTCP:3001 -sTCP:LISTEN; by PID, never by pattern
nohup npm start >> data/server.log 2>&1 < /dev/null &
```

### Next (each needs the operator)

1. Approve the deploy above.
2. Run the frontier refresh, on mains power with the lid open: `python3 -B -s -m ingestion recheck --recent --dry-run`
   then `caffeinate -is python3 -u -B -s -m ingestion recheck --recent --geocode >> data/research/recheck.log 2>&1`
   (about 1 h; exit 1 is expected if 2026-09-26 ends unreadable). Its first run measures the lookback
   assumption (rows added late to 2026-09-24 and 09-25) that the design left open.
3. The 17 still-open recheck dates (`recheck --auto`, about 1.1 h); the audit expects only about three to verify.
4. The undated tail stays declined. `tail-probe` (at most 15 requests; spec in `data/research/specs/frontier-pass.spec.md`
   Change B) is designed but **not built**; only a `stable` verdict would reopen the tail.
5. ~~Performance~~ Done on the branch, see the 2026-10-01 entry below (`269c33f`); it deploys with the rest.
6. Refresh crimes again when the publisher's window has moved (loaded through 2026-09-21): same command,
   always with `--geocode`.

## 2026-10-01: the page-load cost was repeated scans; a data-version memo fixes it (`269c33f`, not deployed)

**Cause (profiled, not guessed).** An instrumented run of the real app on the 690,212-event copy
(`data/research/specs/perf-profile.ts`) showed about 100% of every request was SQL: each response
recomputed per-source totals (40-80 ms), type counts (~117 ms), date bounds (50-75 ms) and, for the
chart, monthly counts (~168 ms) for its `warnings` block, 19 to 30 statements before its own query. A page
load (meta, summary, map points, events) blocked the single-threaded server for about 2.7 s, and the data
changes only when a collector commits.

**Fix.** A per-connection memo of pure `SELECT` results, valid for one database state: the key is
`data_version`, `schema_version` and `total_changes()`, read as the first statement inside each request's own
read transaction. A commit from any other process moves `data_version` and drops every entry. Clock-derived
values (freshness labels, `staleCount`, the Chicago month cap) are still computed per request, so no field is
stale. Bounded LRU (2048 entries, an estimated 48 MiB, which measured 0.7-1.4x the real heap). Design by Opus
5.5 (xhigh) with its own experiments, checked by a Sonnet 5.5 skeptic who reproduced the cross-process
`data_version` result, implemented and reviewed by Sonnet 5.5 (medium). **No index was added**: a covering
index measured 30-60% faster only on the cold path and is a production-database write.

**Verification (mine, on a /tmp copy; HEAD served by a `git archive` of `1cf4fd8` on another port):**

- `npm test` 363 passed (349 + 14 new), `npx tsc --noEmit -p .` clean, `npm run build` passes.
- **26 URLs byte-identical** between HEAD, the new server cold and the new server warm (views, types, source,
  date ranges, search, paging, both map modes).
- **A commit from a separate process is visible on the very next request**, with the cache warm: moving one
  crime row STLVEH to REPOSS gave REPOSS 325 to 326 and STLVEH 448,189 to 448,188 immediately, and the restore
  came back the same way. (The uncached server agreed.) The copy was scratch and has been deleted.
- Full four-request page load, five runs, quiet machine: **HEAD 2,719-2,804 ms; new 24-26 ms warm**; the first
  load after a collector commit is about **1.2 s** (1,195, 1,197, 1,206). Each commit costs the next visitor
  that 1.2 s once; nothing is warmed eagerly, because that would block the server on every collector commit
  whether or not anyone is looking.
- Residual risks, both guarded by tests and comments: a clock-derived parameter must go through the
  non-memoizing helpers (a source scan test fails on `now`/`Date`/`cutoff` in a memoized call), and a
  `readSnapshot` callback must be synchronous (it throws on a thenable).

**Deploy.** Same as the five commits above, and it needs the same restart; it changes no response. Nothing
else is required. State of the branch: `feat/d1-recheck` at the commit after this entry, pushed. Production
(PID 76148, port 3001) still runs `62146b0` code and is untouched; the machine is on battery or mains as it
was; nothing collects.

## 2026-10-01: deployed `956d814` (operator-approved, 17:55Z)

The operator approved the full deploy of the five commits and the page-load memo, and approved a recheck
**dry run only**. Nothing collected; no source was contacted.

- **Merge and push.** Nothing under `ingestion` was running. `git merge --ff-only origin/feat/d1-recheck`
  moved the main checkout `cceea27` to `956d814`, and `git push origin build/initial-platform` published it.
  `feat/d1-recheck` and `build/initial-platform` now point at the same commit.
- **Verification on the main checkout (mine):** 616 Python tests OK, 363 frontend/API tests passed in 23
  files, `npx tsc --noEmit -p .` clean, `npm run build` passes.
- **Restart.** The listener (PID 76148, started 2026-09-25, cwd the main checkout) was stopped by PID and
  `npm start` relaunched it as PID 70366 on port 3001. `/api/meta`, `/summary`, `/map` points and `/events`
  returned HTTP 200 and the UI returned 200. CPD reads `status: partial`, `backfill.stage: undated`;
  crimes reads `ready`.
- **Timings, warm, two page loads:** 1-8 ms per request (was 0.5-0.8 s each). The first request after the
  restart took 1.98 s for `/api/meta` (cold), as expected for the memo.
- **Not done:** the live `sources.coverage` text for `chicago-crimes` and `cpd-find-my-car` is still the old
  seeded blurb (`INSERT OR IGNORE`, and the operator did not approve a database write). The computed warnings
  are correct. The geocode and `recheck --recent` live run were not started.
- **Dry run** (`recheck --recent --dry-run`, read-only): 8 dates 2026-09-23..10-01, 200 pages, 240 requests,
  estimated 3,600 s, floor 484 rows, 1,073 held, 0 retired.

State (17:55Z): nothing collects; the machine is on battery (about 62%); production is PID 70366 running
`956d814` code.

Next (each needs the operator; the first two need mains power with the lid open):

1. Frontier refresh: `caffeinate -is python3 -u -B -s -m ingestion recheck --recent --geocode >> data/research/recheck.log 2>&1`
   (about 1 h; exit 1 is expected if 2026-09-26 ends unreadable).
2. The 17 still-open recheck dates: `recheck --auto` (about 1.1 h; expect about three to verify).
3. Refresh crimes (loaded through 2026-09-21), always with `--geocode`.
4. Optionally update the two live `sources.coverage` blurbs (a database write).
5. Final docs and a pull request into `main`; `main` is still at `656b4a6`.

## 2026-10-08: design and local data-quality milestone, baseline

User requested a website redesign and continued data-quality improvement, routing design/planning through the gateway's GPT 6.1 Sol entry at xhigh, implementation through Gemini 3.8 Flash at xhigh, and independent review through GPT 6.1 Sol at low. The coordinator identifies as Fable 5. Gateway discovery maps those display names to `claude-fable-5-dd-los-1.6-tpg` and `claude-fable-5-dd-hgih-hsalf-8.3-inimeg`; selectable IDs and transcript metadata are verifiable, underlying provider identity is not. The initial Explore default selected Haiku 4.5 and produced no assistant turns; that workflow was stopped and resumed with an explicit discovered ID. No global model/profile configuration was changed.

Baseline at `a74cdec`, `build/initial-platform`, clean before this entry:
- `npm test`: 363 tests passed in 23 files. `npm run build`: typecheck and production build passed.
- `python3 -m unittest discover -s tests -v`: 616 tests passed; ignored log `data/research/design-2026-10-08/python-baseline.log`.
- Read-only SQLite `PRAGMA quick_check`: `ok`. Consistent private backup: `data/backups/vehicles-before-design-quality-20261008T180847Z.sqlite` (398,053,376 bytes).
- Existing production listener PID 70366 on localhost:3001 remains running, with its tsx wrapper PID 70365. `/api/health` returns `{"ok":true}`. Desktop, phone and dark-mode baseline screenshots are in ignored `data/research/design-2026-10-08/`; browser reported no page errors or horizontal overflow on the default desktop view.
- Read-only `python3 -m ingestion recheck --recent --dry-run`: 12 dates 2026-09-27..2026-10-08, 300 estimated pages, 360 requests, 5,400 seconds, 64 held records, 0 retired dates. No upstream request or database write.
- Read-only `python3 -m ingestion recheck --auto --dry-run`: 17 outstanding dates, 190 estimated pages, 275 requests, 4,125 seconds, 3,645 held records. No upstream request or database write.

**Collection blocker:** `pmset -g batt` reported Battery Power, 8%, discharging, about 42 minutes remaining with an Early warning. Do not launch the 90-minute frontier refresh or 69-minute historical recheck on this battery, or try to solve power/lid loss with `caffeinate`. This milestone is limited to the design and bounded local quality work; remote refresh remains pending mains power with the lid open.

**Resume:** inspect git status and this entry before edits. Existing app: `http://127.0.0.1:3001`; restart only if necessary, by verified PID, using `npm start`. Verification: `npm test && npm run build`, then `python3 -m unittest discover -s tests -v`. At this baseline checkpoint no redesign code had been applied.

### Design step completed

The bounded planner returned the map-first design, accessibility and read-only quality plan recorded in `docs/DESIGN.md`. Its assistant transcript reports `gpt-6.1-sol`, selected through the discovered `claude-fable-5-dd-los-1.6-tpg` ID, with xhigh requested. The design was critiqued before coding: a navy header alone was not distinctive enough; the revision emphasizes the actual map, compact civic hierarchy and explicit per-source evidence rather than a hero-stat/card reskin.

Read-only inspection confirmed 690,212 raw / 690,151 analytics records with 61 suppressed overlaps, 685,611 mapped / 4,540 unmapped / 501 undated analytics records. Find My Car's 4,280 unmapped records comprise 3,792 without matching centroid support and 488 without usable blocks; zero are merely awaiting geocode. There is therefore no evidence for rerunning geocode as a supposed mapping improvement. Crime reports remain loaded through 2026-09-21 and Find My Car dated records through 2026-09-27. All 242,038 retained Find My Car observations now exceed the 48-hour TTL. No collector or record mutation ran.

Implementation ownership is disjoint: frontend/configuration/browser tests versus the read-only Python quality command/tests/README. Coordinator-owned docs are preserved. A separate Vite preview is running on localhost:5173 (PID 67814), proxying the existing API; coding builds target ignored `data/research/design-2026-10-08/build` so unfinished UI is not deployed to the production `dist/`. Existing production PID 70366 remains untouched. Power recheck: 7%, battery, about 35 minutes estimated; long collections remain blocked.

Next verification after the implementation/review workflow: all unit suites, isolated production build, deterministic synthetic browser scenarios, actual local light/dark/phone screenshots, retained-palette validation, and fixed-as-of read-only quality report plus immutability checks. Do not infer that implementation or review passed from this planning checkpoint.

Palette verification (coordinator): the retained three map-category colors passed the dataviz JavaScript validator with `--pairs all` against light `#fcfcfb` and dark `#1a1a19` surfaces. Light mode reports a contrast warning for aqua (2.74:1); visible category labels and the records/table alternatives are required and retained. Both modes pass color-vision and normal-vision separation gates. Implementation stages select `claude-fable-5-dd-hgih-hsalf-8.3-inimeg` (gateway display name Gemini 3.8 Flash) with xhigh requested; their assistant transcript metadata reports `gdm-safety-le` and `gdm-safety-le2`, not an independently verifiable Gemini version. No stronger provider claim is made.

Power checkpoint during implementation: battery fell to 4%, about 15 minutes estimated remaining. A terminal notification was sent, and both coding stages were told to prioritize a complete safe tested slice and explicitly disclose any deferred acceptance case. No collector, production restart or real database mutation was authorized or started. Frontend edits are in progress; do not treat them as verified until the final results below are recorded. The existing production build remains available on port 3001 and the private backup remains intact. If this session loses power, resume with `git status`, `npm test`, an isolated build, and the Python suite before deploying or collecting.

### Frontend implementation and independent verification completed

The UI stage returned the map-first implementation, native phone filter dialog, compact selection/source-wide coverage, expandable full methodology, single-entry keyboard monthly chart, bounded records region, TSX discovery fix and synthetic Playwright suite. A screenshot review caught an overbroad claim that no complete tow archive exists anywhere; it was corrected to refer only to this database.

Coordinator reran `npm test`: **369 tests passed in 24 files**, including MonthlyTrend.test.tsx. `npm run build -- --outDir data/research/design-2026-10-08/build` passed typecheck and production bundling. `PLAYWRIGHT_BASE_URL=http://127.0.0.1:5173 ./node_modules/.bin/playwright test --workers 1`: **4 synthetic scenarios passed** (geometry/h1; coverage/warnings/methodology; modal/desktop filters and keyboard restoration; chart keyboard/records region). Five actual local viewport/theme checks found one h1, no horizontal overflow, no page errors and no API failures. Default 390×844 map starts around **311px** (baseline 923px), is 420px high, and the page is about **2,324px** high (baseline 7,723px). Desktop map starts around 304px and is 620px high. Screenshots are ignored under `data/research/design-2026-10-08/`; phone-light and desktop-dark were visually inspected. API, shared schema, map sampling and read memo remain untouched.

### Mains gate cleared; bounded crime refresh completed

A later observed power check reported **AC Power, charging**, and `AppleClamshellState = No` (lid open). No ingestion process was active. This is an environmental observation, not a new user message or approval. Under the original data-quality request, the coordinator ran a bounded, non-destructive recent-period refresh:

`python3 -u -B -s -m ingestion crimes --since 2026-09-14 --until 2026-10-08 --max-pages 5 --page-size 5000 --refresh --geocode --delay 2 --timeout 30 --retries 2`

Exit **0**; one page committed, **805 rows processed/upserted**, `complete / traversal_complete` for that requested period. This is not a full-history reconciliation. The source now has **448,547** retained crime rows, a **net gain of 373**, and reports dated through **2026-09-29** (previously 2026-09-21). `lastCompletedAt = 2026-10-08T21:19:36Z`. Follow-up geocode: 33,091 centroids, 4,385 assignments, zero invalidations, 4,540 raw unmapped records. Assignments are not net newly mapped rows; the total mapped gain is 373.

After-refresh API totals: **690,585 raw; 690,524 analytics; 61 suppressed; 685,984 mapped; 4,540 unmapped; 501 undated analytics records**. Find My Car is unchanged at 242,038 raw rows through 2026-09-27, with all observations past TTL. The existing private consistent backup remains the pre-refresh comparison snapshot. No rows were reset/deleted, no CPD collection ran, and no unsupported locations were invented. The long CPD frontier/rebuild/skipped-page/undated work remains outside this bounded milestone.

### Local quality implementation and independent verification completed

Added `ingestion/quality.py`, the `ingestion quality` CLI branch, synthetic `tests/test_quality.py`/CLI regressions and README instructions. The implementation completed **all nine planned invariants and four warning checks**, despite the earlier contingency scope adjustment; `deferred_checks` is empty. It reports versioned aggregate-only JSON, exact raw/analytics/suppression semantics, per-source coverage/freshness/mapping facts and exclusive unmapped reasons. It uses read-only encoded-URI access, query-only mode, one read snapshot and a bounded default 30-second budget; it does not initialize/recover/write the database or contact a source.

Coordinator reran the full Python suite: **634 tests passed**. `python3 -B -s -m ingestion quality --db data/vehicles.sqlite` exited **0**, with 9/9 invariants passed and zero failures; three warning checks remain active (unsupported locations, incomplete source coverage, stale observations). The pass explicitly does not certify archival completeness or current vehicle status. Live counts match the post-refresh API. Whole-copy unmapped reasons: 4,052 without supported centroids and 488 unusable blocks; the CPD subset remains 3,792/488. Zero rows are awaiting assignment.

Independent fixed-as-of backup runs (`--as-of 2026-10-08T18:08:47Z`) both exited 0 and produced **byte-identical JSON**. The backup SHA-256 stayed unchanged; no `-wal`/`-shm` sidecars were created. A nonexistent-database invocation exited **2 / database_missing** and did not create the path. Synthetic tests cover invalid schema, URI paths, invariant failures, timezone/TTL edges, timeout/interruption, forbidden writable/network entry points and privacy sentinels. Runtime reports stay ignored under `data/research/design-2026-10-08/`.

Additional live browser checks passed: heatmap cell sum **685,984 = mapped total**; records next page returned offset 25 and 25 rows; no selected types produced total 0; coverage navigation revealed methodology; no page errors. A clearly synthetic HTTP-500 interception rendered the honest metadata-unavailable state.

The combined implementation workflow returned both coding reports, but its quality-stage completion was not recorded in the workflow journal after the report arrived. It was stopped after independent implementation verification, before a review stage had started. A fresh, explicitly low-effort GPT 6.1 Sol-entry reviewer is checking the complete actual diff; no review result is implied yet. Coordinator also removed one trailing blank line reported by `git diff --check`.

### Independent review and pre-release hardening

The explicitly low-effort reviewer returned two P2 findings, both in the new audit: the ordinary SQLite open precedes unsafe-WAL-layout checks, and unchecked conversion of stored run counters can expose a nonnumeric value in an uncaught traceback. Equivalent TTL conversions also require guarding. No verified UI defect was reported; the review was bounded, not an exhaustive audit or an independent rerun of every test.

Coordinator synthetic reproductions confirmed that **an existing WAL without SHM gains an SHM file**, and that a stored nonnumeric counter produces a traceback containing a clearly synthetic private sentinel. Fully sidecarless WAL-file creation was **not reproduced on this platform**; the absent-companions-to-immutable inference is nevertheless unsafe because absence does not establish an offline database. No production row was changed for these reproductions. A narrow GPT-entry/xhigh planner → Gemini-entry/xhigh fix → GPT-entry/low check workflow is hardening preflight ordering, removing implicit immutable fallback, validating stored integer/configuration values and adding disk-backed/privacy regressions.

The separately reviewed frontend was deployed locally with `npm run build`; the existing API listener **PID 70366 was not restarted**. `http://127.0.0.1:3001` now serves the redesign. A deployed 390×844 browser smoke returned h1 `Chicago Vehicle Atlas`, map top **311px**, no overflow and no page errors; `/api/health` returned ok. The CLI milestone is not considered released/verified after hardening until its final results are recorded. A separate deployed UI check at CSS zoom 200% and forced-colors mode reported no horizontal page overflow; the enlarged screenshot was visually inspected. This is a CSS-zoom/reflow check, not a claim of screen-reader or every browser/OS zoom-mode certification.

### Hardening verified; milestone acceptance

The safety planner/fix/check workflow completed. Unsafe WAL layouts are checked before any SQLite open; implicit immutable fallback is removed. WAL files need existing regular/readable WAL and SHM companions; standalone sidecarless WAL-format files now fail closed with **exit 2 / wal_sidecar_missing**. Header/layout/file identity is checked around snapshot establishment. This is not atomic protection against external journal-mode changes, file replacement or companion deletion; ordinary WAL commits and coordination through existing SHM remain supported. Stored run counters require nonnegative SQLite INTEGER storage, invalid/overflowing TTL configuration returns sanitized incomplete JSON, and a final value/type/overflow safety boundary prevents private exception text escaping. Malformed date bounds and run-status text are also omitted rather than serialized.

The requested low-effort hardening reviewer reported **no verified remaining findings** in the targeted fixes. Static review did not rerun tests or certify every concurrent-filesystem scenario. Coordinator directly rechecked the two reproduced cases: WAL-without-SHM now exits 2 before creating SHM, with unchanged companion presence and empty stderr; nonnumeric stored counters now return valid JSON **exit 1 / fail**, without the synthetic sentinel or traceback. A malformed event-date sentinel also returns fail without exposing the value. Two initial ad-hoc event-date fixture attempts failed before the audit because required SQLite fields were omitted; the corrected fixture supplied an auto-generated integer id and required observation timestamps and verified the privacy outcome.

The original pre-refresh backup retains a WAL header without companions. Its hardened refusal is intentional, not evidence that the backup is corrupt. Original backup hash remains unchanged. To verify successful offline audits without unsafe inference, coordinator made an additional **private offline copy**, converted only that copy to rollback journal mode, explicitly closed its writer, and cleared the conversion's leftover SHM only on that new closed copy. One preparation attempt correctly failed preflight because the converter had left a companion; that was not an audit-created file. The accepted copy is `data/backups/quality-rollback-closed-ykvyq34y/vehicles.sqlite`. Two fixed-as-of audits then exited 0 with byte-identical output, 9/9 invariants passed, baseline counts unchanged, no companions before/after audit, unchanged copy hash and unchanged original hash. Never remove WAL/SHM files from a live database to make a diagnostic run.

**Final coordinator verification:**
- `npm test`: **369 passed**, 24 files, including TSX component tests.
- `npm run build`: typecheck and deployed production build passed.
- `PLAYWRIGHT_BASE_URL=http://127.0.0.1:3001 ./node_modules/.bin/playwright test --workers 1`: **4 synthetic scenarios passed against the deployed build**.
- `python3 -B -s -m unittest discover -s tests -p 'test_*.py' -q`: **642 passed** (26 more than the 616 baseline).
- `python3 -B -s -m ingestion quality --db data/vehicles.sqlite`: exit **0**, 9/9 invariants passed, 0 failures, with 3 active warnings. Totals remain 690,585 raw / 690,524 analytics / 61 suppressed; 4,540 records remain unmapped because local support or usable blocks are missing, with zero pending assignments.
- `git diff --check`: clean. API listener remains **PID 70366**, health ok. The temporary Vite process was stopped by its tracked task id; port 5173 is no longer listening. No API restart or new hosting.

**Runtime/restart commands:** app is already available at `http://127.0.0.1:3001`; if its verified listener has stopped, run `npm start` from this checkout. Unit/build/audit commands are above. Browser regressions use the deployed API/app URL explicitly, so no additional Vite/API process or collector is needed. Data/reports/screenshots/backups remain ignored; schema/API/read memo/sample/collector behavior is unchanged.

**Remaining source work, not a release claim:** Find My Car still ends at 2026-09-27, its 242,038 observations are stale, 17 rebuild-affected dates and 47 skipped pages remain, and its undated tail is uncollected. The recent crime refresh covered 2026-09-14 onward, not older corrections. Full-database invariant success cannot settle those external coverage gaps. Continued collection requires mains, open lid, no competing collector and the recorded bounded/recheck controls.

### Publication and CI portability follow-up

Milestone commit **`e6635a3`** was created and successfully pushed to `origin/build/initial-platform`; all 26 staged paths were source/tests/docs/configuration, with no runtime data or secrets. The checkout was clean and synchronized immediately after the push.

GitHub run **37852955724** for that commit passed npm tests and the production build, but its Ubuntu/Python 3.12 collector suite failed **five assertions**. Four failures came from new WAL fixture setup assuming companions persist after closing the writer; Linux deleted them. The fifth was the existing recheck dry-run test expecting a sidecarless WAL read to fail, while that SQLite build allowed it. The latter is **confirmed pre-existing** in run 36902756952 for `a74cdec` (616 tests, one identical failure). Local macOS success was not presented as CI success.

A narrow requested-model planner → coder → low-effort reviewer workflow is making disk fixtures explicitly construct their intended layouts and enforcing safe read-only layout refusal before the recheck dry-run opens SQLite. It must not pin runners, skip tests, weaken assertions, change real collection/checkpoints/API/schema, or touch the live database. Publication acceptance awaits the corrected tests and a successful new GitHub run. The locally deployed UI and refreshed data remain healthy.

### CI portability correction and contrast finish verified locally

The follow-up planner/coder/low-effort checker completed. Quality fixtures now checkpoint and save synthetic companion contents while their writer is open, close it, and explicitly reconstruct their intended temporary layout rather than rely on platform persistence. Tests also simulate close-time cleanup; no skips, weaker assertions or runner/version pins were added. The recheck dry-run reader now reuses the guarded read-only snapshot opener, preserves URI escaping/missing-database behavior, refuses unsafe layouts before SQLite can create companions, and gives accurate operator guidance. Its fixtures use explicit rollback-format offline databases or intentionally prepared WAL layouts. Real collection/HTTP/recovery/checkpoint/API/schema behavior is unchanged.

Coordinator reran the full Python suite: **643 passed**. A live `recheck --recent --limit 1 --dry-run` succeeded without collecting: first date 2026-09-27, 64 held rows, 25 estimated pages/30 requests/450 seconds. These are estimates, not hard ceilings. The low-effort checker reported no concrete remaining defects; Linux CI still needs an actual new passing run.

A final color-space-aware deployed text check found light muted text at 4.41:1 and two status-label foregrounds just under 4.5:1. A separately scoped Gemini-entry coding stage changed only three CSS foreground declarations, preserving chart palettes and geometry: light muted `#5f6e7f`, good mix 72% and warning mix 48%. Independent low-effort calculation found the minimum muted contrast 4.57:1 on the sunken surface and status-label contrast 4.88:1/4.97:1 on the normal surface; dark contrast improves or is unchanged. The complete deployed check (with disclosures open, SVG labels, links and active buttons included) also identified the selected preset's white text on blue at 4.42:1 light / 3.64:1 dark. A final one-rule correction darkens only that control's fill with an 82% accent/black mix, preserving data palettes and geometry; a separate low-effort calculation verified 6.08:1/5.12:1 white-label contrast and sufficient fill contrast.

**Final combined local verification after both follow-ups:** 369 TypeScript tests, 643 Python tests, production/typecheck build and all four synthetic browser scenarios against port 3001 passed. The deployed color-space-aware scan reported **no below-threshold application text** in either light or dark, including opened disclosures, links, active controls and chart SVG labels; disabled controls/visually hidden text/third-party map content were excluded. This is scoped computed contrast verification, not universal accessibility certification. `git diff --check` is clean. Existing API PID 70366 and retained data are unchanged by these code fixes.

### Final publication and successful CI

Follow-up commit **`d4e7eb2`** was successfully pushed to `origin/build/initial-platform` after milestone commit `e6635a3`. GitHub **Verify run 37857749358** completed **success** for full SHA `d4e7eb2d0eaf41b963e96a0aa98fb892ed532e73`: https://github.com/emoryPW/chicago-stolen-car/actions/runs/37857749358. This is the actual Ubuntu/Node 24/Python 3.12 result, not an inference from local tests or the earlier failed run.

The reviewed client build with final contrast corrections is deployed at `http://127.0.0.1:3001`, on the existing API process without restart. Code/tests/docs are pushed; real data, consistent backups, reports and screenshots remain private/ignored. Temporary Vite was stopped; no collector or verification server remains running. The milestone's final state is **369 TypeScript tests, 643 Python tests, successful production build, four passing deployed-browser scenarios, nine passing live quality invariants with honest coverage/staleness/location warnings, and successful GitHub CI**.

Model routing was applied through the discovered requested gateway entries: GPT 6.1 Sol-labelled planning at xhigh and review at low; Gemini 3.8 Flash-labelled coding at xhigh. Transcript metadata reports `gpt-6.1-sol` and `gdm-safety-le`/`gdm-safety-le2`; underlying provider/version identities are not independently verified. The coordinator remains Fable 5, and no global model/profile setting was changed.

For restart or local verification, use the explicit port-3001 build/browser/audit commands above. Remaining external source work and coverage limitations are unchanged by a passing CI run; do not start the long CPD or undated work as part of reopening the app.

## 2026-10-09: richer analysis, modern point-map and filter milestone — baseline

The user requested more database visualizations/analysis, a more modern point-map effect and stronger source/data-kind filters. Requested routing remains GPT 6.1 Sol-labelled planning at xhigh, Gemini 3.8 Flash-labelled coding at xhigh, and GPT 6.1 Sol-labelled review at low. The same previously discovered selectable IDs are used, with transcript verification and no independent native-provider claim. A read-only Explore capability inventory precedes architecture planning; it does not implement or choose the design.

Starting checkout: **`b56f5ac`**, `build/initial-platform`, clean and synchronized. Resume docs/PLAN, API contract, latest PROGRESS/SOURCES and current DESIGN were read. The existing production app at localhost:3001 is healthy under PID 70366 (tsx wrapper 70365); no collector or Vite preview is running. Initial power check reports 100% battery, not mains. This is an existing-database visualization milestone: no source collection, geocode, production database mutation or migration is planned.

Baseline verification: `npm test` **369 passed / 24 files**; isolated `npm run build -- --outDir data/research/visualization-2026-10-09/baseline-build` passed; four synthetic Playwright scenarios passed against port 3001; full Python suite **643 passed**. Local API counts remain **690,585 raw / 690,524 analytics / 61 suppressed / 685,984 mapped / 4,540 unmapped / 501 undated analytics records**. Crimes: 448,547 through 2026-09-29; Find My Car: 242,038 through 2026-09-27, all observations expired and coverage partial. No scope/filter/representation may reinterpret these as unique crimes/vehicles, current locations or calibrated risk.

A consistent private database copy for an isolated new-API preview is saved at `data/research/visualization-2026-10-09/preview.sqlite`; the original database is unchanged. Desktop/phone/dark baseline screenshots and sanitized aggregate baseline JSON are in that ignored directory. Default desktop map starts at 304px, phone at 311px; no overflow. The screenshot's dense circles are the existing deterministic 3,000-record sample, not a full-data cluster view.

Next coding gate: the concrete architecture/design/public-contract plan from the active workflow. New read endpoints and additive filters may be introduced for this request, preserving legacy semantics, global exact-case suppression, privacy allowlists and source warnings. Any new aggregation must use every matching record in its declared scope, not silently analyze only the point sample or reuse type-facet counts as selection composition. Stage new API/client against the private copy and explicit separate ports; restart the actual API by its verified PID only after review and final verification of the changed backend. Update this entry for each completed step and final CI/publication outcome.

Baseline local timings (three sequential observations, not a controlled cold benchmark): default summary 6.7/1.0/0.8ms; sampled points 6.2/6.1/6.0ms; heatmap 2.6/2.1/2.1ms; first tow-only summary 206.7ms then 1.1/0.8ms. Points return exactly 3,000 of 685,984 matching mapped records with truncation disclosed; 2,502 heatmap cells cover all matching mapped rows. Sanitized observations are ignored in `data/research/visualization-2026-10-09/baseline-performance.json`. New full-data visualizations must preserve this distinction and avoid unnecessary scans per redraw. The initial cheaper inspection route selected Sonnet 5.5 but produced no assistant turns before being stopped; inspection was resumed through the already verified GPT-labelled entry at xhigh, followed by the requested architecture planner. No source files or database records were changed by the stopped inspection, and no global routing/profile setting was edited.

### Architecture and shared-contract step completed

The requested planner returned the bounded four-view analysis and full-population Areas design recorded in `docs/VISUALIZATION.md`. The additive contract is frozen in `docs/API.md`: combinable `sources`, `locations`, `dated`; source marginal facet; fully selected `/api/analysis` with explicit monthly/weekday omissions; `mode=clusters` with complete mapped weights, typed/source composition, and resolution coarsening rather than truncation. Legacy point-sample/grid semantics remain compatible. Vehicle/hour/bbox/playback/freshness membership features are intentionally outside this milestone, not silently implied.

The first Gemini-entry coding stage created canonical `shared/api.ts` and a compatibility re-export from `src/types/api.ts`, preserving existing exports and optional legacy filter additions. Its `npm run typecheck` and `npm test` passed (369 tests/24 files). Backend and frontend implementation now have disjoint ownership; source schema/ingestion and real data remain untouched. Backend is to publish an isolated port-3002 API with explicit preview database and candidate client path, never the production defaults.

A private rollback backend/client pair at revision `b56f5ac` is preserved in `data/research/visualization-2026-10-09/rollback-source` (58 tracked source/config files plus the baseline client build), with no database copied into that source folder. Preview database quick_check passed and contains 690,585 events/two sources. Ten sanitized legacy-response baselines are ignored in the same runtime directory for semantic compatibility checks; the new API verification harness is prepared to check 18 filter populations and all zoom bands without exposing private fields, but those new-endpoint checks have not run yet. No production restart or dataset modification has occurred.

### Isolated API integration checks completed during implementation

The backend stage launched a new preview listener on port 3002, observed PID 81753; production remains port 3001/PID 70366. The prepared real-copy harness ran successfully across **18 filter populations** (all/raw/source subsets and none/type none/location none/tow/geography/known and unknown dates/recent/unconfirmed and safe unknown types) and **10 zoom values covering every band**. For unchanged preview data, selected summary/events/analysis totals agree; map totals equal mapped summary; composition/mapping/date partitions and monthly/weekday denominators reconcile; every area weight and type/source split is complete and the response stays at/below 1,200 areas. The full-range default monthly dated sum is **690,023**, including the two pre-2001 records. Default Areas represents **all 685,984 mapped records in 209 .02-degree bins**, with coarsening disclosed, not a cluster of the point sample.

Ten saved legacy endpoint responses compared equal in their existing fields; only the documented additive summary.bySource was new. No old event/private field was added to map or analysis. First-request/new-filter observations were below 1s for the new endpoints in this run (about 892ms analysis/669ms areas on the first full selection); these are not the required warm/cold performance certification. Runtime JSON evidence is ignored under `data/research/visualization-2026-10-09/`. Frontend preview/complete-diff review/final performance and release checks are still pending; a successful API harness alone is not milestone acceptance.

### Backend/frontend implementation and review returned

Both disjoint Gemini-entry stages returned completed work. Backend added filter validation/predicates/source facet/warnings, selected analysis, full-population clusters, optional DIST_PATH and synthetic privacy/cache/consistency/cluster regressions. Frontend added source/geography/datedness controls/presets/chips, Chicago calendar presets, raw metadata denominators, Areas/table/quantitative bubble legend, four source-faceted Chart/Table views and coherent presentation fixtures. Staged typecheck/full Vitest reported **419 tests / 28 files**, candidate build passed, and **six synthetic browser scenarios** passed. These stage reports are not substituted for coordinator final verification.

Coordinator's initial in-flight phone capture showed overflow while the worker was still adjusting responsive CSS. The current rebuilt 390px preview is **390px wide with no overflow, 2,986px high, map top 311px**. All four real-data analysis buttons rendered their intended heading without page errors; one initial ad-hoc driver incorrectly looked for a tab role instead of the actual pressed-button switcher, timed out, and was corrected. Actual computed light/dark text contrast checks returned no below-threshold own-text findings. Production/ingestion remained unchanged: full Python suite **643 passed**, live audit all nine invariants passed with the same three coverage/staleness/location warnings and unchanged counts.

Thirty warm requests per case on the private preview: default analysis p95 **5.59ms**, Areas **1.06ms**; tow analysis/Areas **1.39/0.82ms**; unmapped analysis **1.44ms**; unknown-date Areas **0.49ms**; existing summary **0.54ms**, sampled points **3.36ms**. Payloads were about 52.6KB for default analysis and 57.9KB for Areas, versus 807.9KB for sampled points. These measured warm observations meet the recorded targets; no rate/risk or source completeness conclusion follows from performance.

The requested low-effort independent reviewer found two map interaction defects: programmatic first-fit/focus suppresses the zoom callback without synchronizing the parent's requested resolution, and stale area bubbles/table/actions remain usable during new-filter reloads. A narrow requested-model plan/fix/check workflow is correcting zoom synchronization and explicitly disabling/labeling obsolete-scope interactions with browser regressions. No release is implied until that check and final integration/CI/deployment complete.

### Map lifecycle hardening and candidate acceptance

The first narrow planner failed with a gateway stream-disconnect before returning a plan; its journal contained a failure, not a usable result. The same requested route was retried with structured output and completed, followed by Gemini-entry coding and GPT-entry low-effort verification. The final reviewer reported no concrete remaining issue in the two targeted map defects.

Map zoom reporting now reads actual Leaflet zoom, deduplicates synchronous/final zoom events and synchronizes initial/manual fit and record/area focus without replaying movement or refetching analysis. Old-scope map data is visibly updating and noninteractive; fit/area actions/pagers/popups/focus are gated, and filter/mode/error/empty changes clear obsolete focus. Regressions cover reduced/normal motion, initial fit, programmatic focus, repeated actions, delayed map/events responses, rapid filters and error recovery. No API/count/schema/palette change was used to conceal the interaction issues.

**Coordinator final candidate checks:** `npm test` **423 passed / 29 files**; candidate production/typecheck build passed; `PLAYWRIGHT_BASE_URL=http://127.0.0.1:3002 ... playwright test --workers 1` **seven passed**; Python suite **643 passed**; the real-copy 18-population/10-zoom API reconciliation passed again; actual light/dark text scan found no below-threshold own text; `git diff --check` is clean. Source warnings, unknown types, exact global suppression, model-year/event-year distinction and privacy allowlists remain. Default preview Areas covers every matching mapped row; selected charts/tables share the same scope.

The completed code is ready for its authorized non-default-branch commit/push and actual Ubuntu CI check. Production had not restarted at this acceptance checkpoint; coordinated release follows a successful CI run. Rollback backend/client and unchanged data are preserved as described above.

### Published and coordinated production release verified

Milestone commit **`8b29859`** was created and successfully pushed to `origin/build/initial-platform`, staging 49 source/tests/docs paths only. GitHub **Verify run 37902434284** completed **success** for SHA `8b298593f12ec664abea90bcbc9316f1af33577c`: https://github.com/emoryPW/chicago-stolen-car/actions/runs/37902434284. No schema, dependencies, ingestion behavior or actual stored event records were changed.

Before release, coordinator verified the real listener **PID 70366**, its command/cwd, and its open `data/vehicles.sqlite` file—not a remembered/pattern-matched process. That identified old API was stopped by SIGTERM, the reviewed production client was built, and the matching new API was started with explicit HOST=127.0.0.1, PORT=3001, DATABASE_PATH pointing to the original database, and DIST_PATH pointing to the reviewed dist. New production listener is **PID 56794**, tracked launch task `bhfp2qi6q`, log `data/server.log`. The backend/client were released as a pair; the data was not restored or replaced.

**Production acceptance:** health ok; 18 real-data filter populations plus all 10 zoom-band tests reconcile across summary/events/analysis/map; full area/type/source weights remain complete; monthly includes the two pre-2001 records; all **seven browser scenarios passed against the deployed app**; actual light/dark application text/control contrast checks passed. Deployed screenshots were captured and phone view visually inspected: 390×844 has one h1, no overflow, map top **311px**, page height **2,986px**; 320px has no overflow (map top 343px/page 3,150px with longer wrapping), desktop/dark have no overflow. No falsely universal accessibility claim follows from these scoped checks.

Warm production observations, 30 requests each: analysis p95 **6.69ms**, Areas **1.67ms**, summary **1.04ms**, sampled points **5.36ms**. Cold/new-filter full-data responses during concurrent browser verification reached about **1.45s** analysis / **1.09s** Areas on the first selection, above the aspirational 1s cold target; preview quiet cold was about 0.89/0.65s. This difference is disclosed rather than claimed away; record counts/payloads were not sampled or dropped to hide it. Warm targets and legacy warm regression bounds passed.

Post-release read-only audit passed **all nine invariants**, with the same three honest warnings. Counts stay **690,585 raw / 690,524 analytics / 61 suppressed / 685,984 mapped / 4,540 unmapped / 501 undated analytics**. Crime copy still ends 2026-09-29 and Find My Car 2026-09-27, with expired observations, 17 unresolved dates, 47 skipped pages and unread undated tail. New visualizations describe retained source records and their recorded dates, not unique vehicles/incidents, current status or calibrated risk.

Cleanup: isolated preview listener **PID 82398** was verified on port 3002 with its open private preview database, then stopped by that PID; production remains running. No source collector or extra Vite server was launched. Existing tests/schema/source privacy and bounded collection rules remain. Runtime responses/snapshots/screenshots/performance evidence and rollback pair are ignored under `data/research/visualization-2026-10-09/`.

**Restart/verification:** app is already at `http://127.0.0.1:3001`; if the verified process has stopped, run `npm start` from this checkout. `npm test`; `npm run build`; `python3 -B -s -m unittest discover -s tests -p 'test_*.py' -q`; `PLAYWRIGHT_BASE_URL=http://127.0.0.1:3001 ./node_modules/.bin/playwright test --workers 1`; `python3 -B -s -m ingestion quality --db data/vehicles.sqlite`. Do not start a duplicate server or the long collection jobs just to reopen the site.

Model routing used the requested gateway entries/efforts throughout planning, coding and low-effort checks; transcript IDs report GPT-labelled `gpt-6.1-sol` and implementation `gdm-safety-le`/`gdm-safety-le2`. Native provider/version identity is not independently verified and the coordinator remains Fable 5. The initial cheap inspection produced no assistant turns and one later planning stream failed; both were explicitly retried through the verified requested route, not silently represented as successful work.

## 2026-10-11: publication readiness — baseline and source verification

The user requests modern/direct UI/maps, richer analysis and filters, economical original-source accuracy/freshness checks, daily/every-three-day refresh tooling and preparation for GitHub/website release. Coordinator runtime identifies as Fable 5, not GPT. Planning uses the previously discovered GPT 6.1 Sol-labelled gateway entry at xhigh; initial assistant transcripts actually report `gpt-6.1-sol`. Coding will use the discovered Gemini-labelled entry at xhigh, with transcript verification rather than a native-provider claim. No global configuration changed.

- Clean non-default branch `build/initial-platform` at `50d9e11`; repository remains private and `main` is not the current release. No visibility/license/paid-hosting decision is made implicitly.
- Baseline: **423 TypeScript tests**, **643 Python tests**, isolated typecheck/production build and **seven synthetic browser scenarios passed**. `npm audit` now reports three advisories (critical shell-quote/concurrently chain and high source-map-js); dependency remediation is a release gate, not a passing audit.
- No app/collector was running. The closed WAL-format database had no WAL/SHM companions; guarded quality returned **exit 2 / wal_sidecar_missing**, correctly not a pass. With no open database handles or collectors and no companions, preserved a byte copy `data/research/release-2026-10-11/before-refresh.sqlite` (398,053,376 bytes, SHA-256 `54f4ba6aaa412420dbc8766559cad5324cd2888d13d9b4f83b810d3b787020e6`). Started the normal app with explicit live database and isolated baseline client on localhost:3001 (launch task `b0r44ehs2`); normal SQLite startup establishes its expected companions. Quality then passed all nine invariants, unchanged 690,585 raw / 690,524 analytics / 61 suppressed records.
- Actual screenshot check: no JS errors/overflow at 1440, 390 and 320px; real long coverage copy puts the map at 408px on 390px and 456px on 320px, despite the shorter synthetic fixture passing its 320px map-top target. This is a real-content design improvement target. Screenshots/reports are ignored in the release directory.
- **Bounded upstream audit completed** 10:23:49–10:24:30Z: exactly 12 requests/12 attempts, all succeeded, no pagination/database writes. Find My Car advertised 563,000 blank / 561,590 ten-type sum, the recurring unexplained difference 1,410; TOW 59,064 / PVTTOW 187,512. Official crimes aggregate: 448,632, dates 2001-01-01 through **2026-10-02**. Local crimes still ended 2026-09-29; local Find My Car 2026-09-27 and all 242,038 observations expired. These populations/counts are not equivalent and advertised counts do not certify completeness.
- `recheck --recent --dry-run`: 15 dates 2026-09-27..10-11, 375 estimated pages/450 requests/6,750 seconds. Estimates are not hard ceilings; the undated tail and full crawl remain out of scope.
- Verified AC power/charged battery and open lid, no active collector. Started a backed-up bounded recent crime refresh: `python3 -u -B -s -m ingestion crimes --since 2026-09-08 --until 2026-10-11 --max-pages 5 --page-size 5000 --refresh --geocode --delay 2 --timeout 30 --retries 2` (task `bpy76dnsv`). Result is pending, not marked successful. No deletion/reset or CPD collector ran.

Restart: inspect `git status --short --branch` and listener before starting another server; baseline app is http://127.0.0.1:3001. Re-run `npm test`, isolated `npm run build -- --outDir data/research/release-2026-10-11/build`, Python suite and quality commands above. Next: receive architecture plan, freeze additive contracts and disjoint ownership, implement safe recurring refresh/source comparison + release/UI improvements, independently review and verify before coordinated deployment/commit/push/CI.

### Recent crime refresh verified

Task `bpy76dnsv` exited **0**: one page, **1,178 upserts**, run `6ff8f646`, complete for 2026-09-08..10-11. Stored crime count is **448,638** (net **91**), loaded through **2026-10-02**, completion 10:25:27Z. Default analytics total **690,615**, raw **690,676**, suppression **61**; Find My Car unchanged at 242,038. Geocode: 33,092 centroids / 4,748 assignments / zero invalidations / 4,540 unmapped. Quality rerun passed; no deletion or historical reconciliation is implied. The six-record difference from the immediately preceding full-source aggregate remains a comparison target, not a reason to remove historical rows. Docker engine 29.7.2 is available for actual deployment-image validation.

Dependency remediation: `npm audit fix` upgraded only concurrently 9.2.4→9.2.5, shell-quote 1.9.0→1.12.0 and source-map-js 1.2.1→1.2.2 within existing ranges; no force upgrade. Audit now **zero vulnerabilities** and all **423 TypeScript tests pass**. Both retained three-category palettes pass light/dark all-pairs separation validation; light aqua retains its known 2.74:1 warning, requiring labeled/table alternatives. Created a consistent online preview snapshot `data/research/release-2026-10-11/preview.sqlite` and a baseline `git archive 50d9e11` rollback source tree; live data remains separate. `PRAGMA quick_check` after refresh returned `ok`.

### Design/architecture gate completed; implementation started

Workflow `wf_c80d604c-e69` returned all three independent assessments and the final planner. Adopted its incremental Leaflet design, bbox/weekday filters, calendar matrix/proportional marks, no schema/public-refresh-state migration, bounded private operational state and four disjoint coding lanes. The original planner return was more expansive; the continued final recommendation explicitly removes operational schema/public metadata changes. `docs/RELEASE.md` is the adopted bounded contract; `docs/API.md` freezes exact filter/ready/cache semantics. Explicit weekdays none + unknown dates remains a valid empty population per that contract (nonempty is incompatible).

Implementation/check workflow `wf_33c67698-227` runs a shared DTO gate, then backend/runtime, frontend, ingestion/compare/refresh, and deployment/package/backup/CI lanes, each independently reviewed at xhigh. Coding selects the discovered Gemini-labelled ID, not a native-provider assertion; planning/review select the GPT-labelled ID at xhigh. No worker is authorized to commit, contact sources, write the real database or restart production. Final source collection, screenshot/container/CI/deployment acceptance remains pending; code generation alone is not verification. Baseline app remains port 3001; candidate will use port 3002/private snapshot and candidate build path. No laptop timer or paid host was installed.

### Four implementation lanes returned; integration and hardening

Shared DTO gate preserved compatibility and passed typecheck/423 TS/643 Python tests. Backend added common bounds/weekdays, readiness/preflight, safe serving/cache/CSP and input limits. Ingestion added private durable bounded refresh, fair recent/repair planning, guarded aggregate/sample comparison, shared workflow locks, budgeted clients and visible missing-timezone failure. Deployment added production tsx dependency, deny-by-default Docker context, non-root image/Compose/TLS/systemd templates, online backup verification, real-service smoke/CI and README. Frontend added explicit area/weekday controls, inspector/collapsed area list and calendar matrix. Actual coding assistant metadata now reports `gemini-3.8-flash-exp-a`/`gemini-3.8-flash-n`; check metadata reports `gpt-6.1-sol`. These are gateway transcript labels, not independent native-provider certification.

Started isolated strict candidate API on **port 3002**, task `bvzttsa4m`, using the private preview DB/candidate build; baseline port 3001 remains PID **21541**, unchanged. `/api/ready` returned all four checks true. Coordinator real-copy reconciliation passed **29 populations/10 zoom bands**, full area/grid weights, legacy point sample size and public-field checks; default total/mapped **690,615/686,075**, bounded weekday area total **107,205**. Actual new offset 500,001 returned 400 despite more retained rows; this confirms a normal-pagination regression.

Independent backend review reproduced two defects: proxy-address rate limiting becomes a site-wide quota, and the 500,000 offset cap blocks advertised table pagination. Independent operations review reproduced six defects: corrupt newer backup can evict the valid backup; online backup expectations race a concurrent commit; private root-owned bind mount denies Node UID; fixed daily timer skips 24/72-hour completion-based eligibility ticks; RuntimeMaxSec does not bound Type=oneshot; failed smoke assertion bypasses cleanup and leaks its API process. Workflow `wf_64ac42e4-f3e` is applying/rechecking narrow fixes. No real refresh or production release is accepted before these finish.

Integrated unit/typecheck/build/audit check passed **462 TS tests / 664 Python tests / zero npm advisories**, but actual candidate browser run failed: **4 failed / 1 skipped / 6 passed**. Standard fixture and long metadata miss map-top target; stale-map test needs the collapsed area list reopened after remount; removing last bbox chip removes its container; inspector feature-presence skip masks a regression. Real screenshots: 390px map starts **453px** (baseline408), desktop418px, 320px497px; no JS errors/overflow. Visual inspection found still-overlapping grey area circles and dense technical copy. These are release blockers, not a successful redesign. Narrow planner/coder/reviewer workflow `wf_56010841-e3c` is reclaiming the first screen with readable text, meaningful area styling/scale and stricter candidate-only tests; geometry assertions must not be weakened.

New `refresh --dry-run` and `compare --dry-run` succeeded without source calls/state writes. Refresh plan selects recent dates interleaved with repair dates (first batch October11, May10 2025, October10, June14 2025, October9), not a permanent oldest-only slice; backlog32/selected5. Comparator plans8 logical/16 attempt/360-second maximum and60 stratified IDs. Coordinator started the actual guarded read-only comparator as task `brbg8rfri`; result pending. No CPD ingestion ran. Data directory is now0700, live and this session's SQLite copies0600. Filename history scan found no database/credential/cookie candidates; current tracked secret-pattern scan found no matches. These scoped scans are not a comprehensive historical secret certification.

Restart: inspect current diff and these active workflow outcomes before edits; app3001 remains baseline, app3002 is candidate and must be restarted by verified identity for changed backend fixes. Do not overwrite production `dist/` before full acceptance. Runtime evidence stays ignored in `data/research/release-2026-10-11/`. Full final suites, all browser cases with zero feature skips, new screenshots/contrast, source comparison/bounded refresh, backup/timer/container drills and actual GitHub CI remain acceptance gates.

### Final UI, runtime and source-sampling checks

The UI finish uses compact selected-record and source-date headers, 14px body/controls and at least12px support, lake-blue quantitative areas with one projected-spacing-aware radius/legend scale, transparent hit targets, explicit count/type mode, scope-safe selected-area inspection, collapsed full area/method tables and default long-range calendar matrix. Matrix roving keyboard/polite readout, frontier-only partial status and quantitative color beneath partial-coverage markers were corrected. Coordinator reran **479 TypeScript tests**, typecheck/build, **all11 candidate browser scenarios with zero skips**, and the **29-population/10-zoom real-copy reconciliation** successfully. Actual loaded-tile light/dark captures: desktop maptop285px, 390pxphone304px (baseline408), 320px337px; no page errors/overflow, body14px and15desktop/6phone loaded tiles. Source dates and incomplete-tow badge remain visible; full warnings/methodology are accessible. Computed own-text contrast scan (opened disclosures, excluding disabled/hidden/third-party map text) found no below-threshold values in either theme. This is scoped verification, not universal accessibility certification.

Candidate was restarted after verifying PID35513, cwd and open private preview database; stopped only that PID. New launch task `bzd2syppp`, port3002, explicit strict startup and API_RATE_LIMIT_MAX=0. Baseline PID21541/3001 unchanged. Proxy opt-out and normal pagination now pass; private/percent-encoded paths and strict built-client preflight passed independent29-case checks. Source/API schemas remain unchanged. Non-root Node24/Python/tzdata production-only image built; coordinator synthetic-volume smoke passed empty-production rejection, empty-development readiness, runtime-dependency/context exclusions, complete endpoint/security/cache/privacy smoke and clean SIGTERM. Synthetic container/volume were cleaned; image is local only, not registry-published.

Actual original-source comparator at **11:31:13Z** completed **8 logical requests/8 attempts in43.3s**, read-only. All **60/60 history-stratified crime samples** matched normalized datetime/block/description/private-case/category/source-coordinate fields; **5/5 shared CPD sample rows** matched, while35of40 newest tow/private-tow sampled rows were not held. Publisher moved during this session: latest crime date now **October3**, recent-window source1091 vs local1048; full source448678 vs local448638, **24of26 yearly counts equal**, differences2024-1 and2026-39. These are observed non-atomic aggregates/samples, not completeness or deletion evidence. Data refresh remains pending reviewed transport/runner completion.

Independent refresh review and targeted rechecks found/fixed obsolete partial-scope resumption, unfair verified/repair date history, exception-path mapping debt, restored phantom success, ignored quality failure, hard header/body/suspend deadlines, shared pacing, recent sizing floors, no-work cadence and cancellation classification. The final wire/fairness pass adds strict chunk separators/trailers/framing bounds, fail-closed redirects/real-opener injection, persisted FIFO fairness for max-dates1 and exact-ledger exception verdict recovery. Full coordinator Python suite now **720 passed**; seven temporary fixture-marker errors during an in-flight edit were fixed without weaker assertions. Final targeted check `wf_b2387e1d-fb6` is still pending; no source import is accepted from test counts alone. A real read-only strict-transport comparator is running as task `bt22kg4w7` with16-attempt/360s caps.

Operations independent rechecks now report no remaining issues in the scoped backup/retention/cancel/deadline, owned-smoke-process and query-log protections: **24 operations tests** plus signal/deadline/replacement/retention and private-mode probes passed. Eligibility timer checks every15minutes with durable24/72h source cooldowns; Type=oneshot TimeoutStartSec4080 plus stop120s enforces the4200s envelope. No timer installed. First proxy reviewer could only do static/direct-API checks because its role forbade fixture writes; actual disposable Nginx TLS/log/limit verification is delegated to a scratch-enabled agent (`wf_2903f6ec-0e8`) and is not yet a claimed pass.

Remaining acceptance at that checkpoint: final targeted wire check, real bounded refresh/source reconciliation and post-write quality, actual proxy/runtime checks, final image rebuild after transport changes, final all-suites/contrast/browser/data checks, safe milestone commit/push and actual GitHub CI, then coordinated localhost release. Public hosting/domain/license/visibility remain owner decisions; no private data/raw responses/cookies/secrets have been staged.

### Final candidate, Linux portability and proxy checks verified

The final xhigh wire/fairness reviewer returned **zero remaining findings**, including25 targeted regressions,12 additional real-loopback framing/deadline cases and persisted scheduling/exception-path checks. The strict real-source comparator described in SOURCES completed successfully; neither result certifies historical completeness.

Final integrator reran **479 TypeScript tests in30 files**, typecheck, isolated production build, **zero npm advisories**, synthetic self-contained release smoke, **all11 candidate E2E scenarios with zero skips**, **29 real-copy API populations/10 zoom values**, full area/grid reconciliation and light/dark own-text contrast; all passed. Candidate remains port3002/PID44918 with its private `preview.sqlite`; baseline port3001/PID21541 and original database remain separate.

A supplemental non-root Linux/Node24/Python3.11 image run caught one **test-fixture portability error**, not a production defect: the cadence fixture closed a WAL database and assumed its companions survived final close. Converted only that private synthetic fixture to explicit rollback journal mode and removed the stale SHM only after its sole connection closed. An initial macOS rerun exposed that platform's lingering SHM; the final fixture explicitly establishes and asserts its intended offline layout. Current macOS full discovery is **722 passed**, with **26 operations tests passed separately**, including the actual Nginx runtime test. Linux full discovery/ops passed with one disclosed runtime-test skip because Docker CLI is intentionally absent inside the application image; Nginx runtime is verified on the host, not inferred from that skip. No live SQLite companions or privacy permissions were weakened.

Actual disposable **Nginx1.28.0 TLS runtime** now passes syntax and nonduplicated security/cache headers for API200, proxy-generated403/413/414/429, blocked404, HTML revalidation and immutable fingerprinted assets. The narrow fix adds server-level always headers and restrictive fallback CSP while preserving exact upstream CSP and HTML/asset cache policies. The earlier broader runtime drill verified private query-free access logs, suppressed request-bearing error logs, redirects, limits and guards; its missing generated-error headers were a genuine blocker and are now covered by the passing runtime regression. Native systemd execution was unavailable on this macOS host; cadence/deadline semantics are tested/static, not claimed as an actual Linux service launch. No timer was installed.

The final local Docker image `chicago-vehicle-atlas:release-20261011` was rebuilt after the last ingestion transport changes. Non-root production-only Node24/Python/tzdata startup, private-context exclusions, strict missing/empty-data rejection, honest empty-development readiness, synthetic-volume endpoint/security/cache smoke and clean SIGTERM passed; owned fixtures were cleaned and no image was pushed. The before-refresh online backup `data/backups/cva-backup-20261011T185936Z-9cbff91e.sqlite` independently verifies **ok**; data/backups directories are0700 and live/backup/state files0600.

That real backed-up refresh subsequently exited **1 / partial / budget_reached** at19:29:46Z; its actual writerPID66710 is gone and stderr is empty. **52attempts /1,810.5seconds including mandatory post-network maintenance** against252attempt/1,800upstream-second caps. Crimes completed September6..October11 (one page/1,338upserts, net52), now448690 throughOctober3. CPD five-date scope committed44pages/880upserts, net405: September27 verified, May10 2025 unreadable, remaining three dates have no completed verdict. It is not a completed daily synchronization. No CPD or whole-job success timestamp advanced; maintenance_pending=false only after geocode/quality passed.

Separate post-write quality at19:30:21Z passed **9/9 invariants**, zero failures and three warnings. **691133raw /691072analytics /61suppressed /686526mapped /4546unmapped /501undated analytics**; CPD242443raw, dates1991-08-29..2026-09-30, still partial with historical frontierSeptember27 and unread undated tail. CPD241826stale/617recent observations, not current vehicle status. Current warnings disclose63unreadable pages and17unverified dates; no rows merely await geocode. No reset/deletion/live WAL/SHM removal, migration, parallel source writer or production restart occurred.

Post-refresh economical comparison at19:30:49Z completed **8requests/8attempts/19.6s**, max16attempts/360s. All60crime samples and5sharedCPD samples match;35/40newestCPD samples remain unheld. Crime source448678/local448690 (+12), recent1091/1100 (+9), both latestOctober3,24/26year counts match. Retained-minus-source2024-1/2026+13 is unresolved drift, not deletion evidence. README/SOURCES now distinguish this current dated snapshot from earlier measurements and preserve source gaps/owner decisions.

All66 explicit source/tests/config/docs paths passed scoped filename/credential-pattern and diff whitespace checks, with no data/database/env/cookies/raw files/screenshots/secrets. The authorized candidate milestone was committed/pushed as **`d511207e8c5a41e7e70f8d2704f9328191cd3011`** on `build/initial-platform`; repository remains private and default `main` unchanged. Publication is not production acceptance: the matching-SHA GitHub CI result below blocks the paired localhost release.

### Actual GitHub CI failed; production release deliberately blocked

GitHub **Verify run38168720077** completed **failure** for the exact published SHA above: https://github.com/emoryPW/chicago-stolen-car/actions/runs/38168720077. Actual Ubuntu/Node24/Python3.12 npm install/audit/tests/build and collector/operations suites passed. Chromium E2E returned **9passed /2failed**, not the locally observed11passed: `tests/e2e/atlas.spec.ts:1056` measured phone mapTop **323.109375px**, and the real-length metadata test at`:1761` measured **337.5px**, both exceeding the unchanged **320px** gate. Release smoke in that step and the subsequent Docker CI step were **not reached**. Failed log is ignored at `data/research/release-2026-10-11/ci-milestone-failed.log`.

This is a genuine Linux-browser responsive-layout acceptance defect; the precise font/wrapping mechanism is not established by the CI log alone. A frontend layout fix is required around the phone header/coverage/selection spacing in `src/styles/app.css` and its compact header components, then independent verification with the same strict geometry tests on Ubuntu Chromium. **Do not raise thresholds, pin away the Linux platform, skip tests or claim green from the local run.** The final integrator has not changed product logic/CSS to conceal it and returns this precise blocker for the planned coding route.

Production remains **baselinePID21541 at http://127.0.0.1:3001** with the original refreshed database and baseline client; candidate **PID44918/3002** retains its private preview identity. Neither was stopped/restarted, `dist/` was not replaced, and no data rollback/migration, timer, hosting, visibility/license/domain change occurred. The refresh writer is gone; refreshed data and verified private backup remain intact. Resume by fixing the narrow Linux phone layout, rebuilding the isolated candidate, rerunning all11 unchanged E2E/actual-content checks and publishing a new matching-SHA green CI before any paired3001 release. Then verify the listener PID/cwd/open DB fresh, deploy backend/client together, rerun29API populations/11E2E/contrast/screenshots/performance and clean only the identified private candidate. Restart verification commands: `npm test`; `npm run typecheck`; `npm run build -- --outDir data/research/release-2026-10-11/build`; `python3 -B -s -m unittest discover -s tests -p 'test_*.py' -q`; `python3 -B -s -m unittest discover -s tests/ops -p 'test_*.py' -v`; `node scripts/smoke-release.mjs --dist-path data/research/release-2026-10-11/build`; `PLAYWRIGHT_BASE_URL=http://127.0.0.1:3002 ./node_modules/.bin/playwright test --workers 1`; `npm audit`. Always verify listener PID/cwd/open database before stopping exactly that process.

### Portable Linux phone layout fix and full CI-sequence verification

Reproduced the exact GitHub Actions failure locally using `mcr.microsoft.com/playwright:v1.63.0-noble` (Node 24.20.0) with Ubuntu `fonts-dejavu-core` (`fc-match sans-serif` → `DejaVu Sans`). Pre-fix 390×844 Linux Chromium component bounds matched the CI failure to the sixth decimal place:
- Standard fixture (`tests/e2e/atlas.spec.ts:1056`): `mapTop = 323.109375px` (`.masthead` 35.30px; `.headline` 99.05px because `.selection-details` wrapped to a 3rd row at 20.48px and `.headline__caveat` wrapped to 2 lines at 28.78px; `.coverage-strip` 85.00px with 3-row `.coverage-strip__brief` at 53.00px and `.coverage-strip__details` at 21.00px; `.warnings` 23.98px; `.map-panel .panel__head` 65.78px with 1-line status at 14.39px).
- Real-length coarsened fixture (`tests/e2e/atlas.spec.ts:1761`): `mapTop = 337.5px` (`.map-panel__short-state` wrapped to 2 lines at 28.78px, adding 14.390625px so `.map-panel .panel__head` reached 80.17px).

Implemented structural phone layout and concise visible copy in `src/components/HeadlineStats.tsx`, `src/components/CoverageStrip.tsx`, `src/components/MapPanel.tsx`, and `src/styles/app.css`, with targeted component regressions in `src/components/HeadlineStats.test.tsx`, `src/components/CoverageStrip.test.tsx`, and `src/components/MapPanel.test.tsx`:
- `HeadlineStats`: placed label/count and `Selection details` on one phone grid row, moved view/date metadata onto a dedicated full-width row, and shortened the visible caveat to `Source records—not unique crimes or current locations.` (`.headline` height on 390px Linux: `59.78px`, saving `39.27px`).
- `CoverageStrip`: placed each source on a deliberate row inside `.coverage-strip__sources` and moved `Tow history incomplete` alongside `Source details (2)` while preserving full source names, denominators, narratives, and methodology link in the expanded disclosure (`.coverage-strip` height on 390px Linux: `63.00px`, saving `22.00px`).
- `MapPanel`: placed heading `Map` beside the mode selector at 390px with status on a full-width row underneath and shortened area status to `0.002° areas · all mapped matches.` / `Coarser 0.05° areas · all mapped matches.`, preserving point-sampling numbers, resolution banner, and `Map method` details (`.map-panel .panel__head` height on 390px Linux: `48.69px` for both fixtures, saving `17.09px` / `31.48px`).

**Post-fix verification (release not yet claimed pending actual GitHub Actions run):**
- `npm test`: **484 passed in 32 files**; `npm run typecheck` and isolated `npm run build -- --outDir data/research/release-2026-10-11/build` passed.
- All **11 byte-for-byte unchanged** E2E scenarios in `tests/e2e/atlas.spec.ts` passed with zero skips on both Ubuntu 24.04 Chromium (`Playwright 1.63.0`, `DejaVu Sans`) and macOS Chromium against both candidate port 3002 and an isolated ephemeral CI server (`PORT=3109`, temporary SQLite database, `REQUIRE_DATA=false`).
- Separate browser diagnostic probe verified 390×844 `mapTop = 243.9375px` on Linux Chromium and `243.84375px` on macOS Chromium across both standard and real-length coarsened fixtures (both well below the `<= 285px` target and `<= 320px` E2E gate).
- Real-preview settled geometry (Linux DejaVu Sans, light and dark): 390×844 `mapTop = 243.94px`, `mapHeight = 405.11px`, `visibleMapHeight = 405.11px`; 320×720 `mapTop = 335.61px`, `mapHeight = 345.59px`; 1440×1000 `mapTop = 280.64px`, `mapHeight = 620.00px`; zero horizontal overflow across 320px/390px/1440px and expanded disclosures; `14px` body/controls and `12px` supporting text preserved.
- `node scripts/smoke-release.mjs --dist-path data/research/release-2026-10-11/build` and all four `.github/workflows/ci.yml` Docker build/runtime guard checks passed; temporary test images/containers were removed.
- Baseline listener **PID 21541** on port 3001 and candidate listener **PID 44918** on port 3002 remain untouched, and `dist/` was not modified. Next task: independent diff review, commit and push on `build/initial-platform`, confirm green matching-SHA GitHub Actions CI, then execute the paired localhost 3001 release.

Final-integrator rerun before commit (unchanged tree, no further code edits): `npm test` 484/484 in 32 files, `npm run typecheck`, isolated rebuild byte-identical to the candidate build served on 3002, 722 Python tests, 26 operations tests, `npm audit` zero vulnerabilities, `smoke-release.mjs` all gates, all 11 unchanged E2E on the 3002 candidate, and all 11 unchanged E2E in a fresh Playwright 1.63.0 Ubuntu 24.04 container (Node 24.20.0, `fc-match sans-serif` = DejaVu Sans, `npm ci`, isolated empty-DB server exactly as the CI step does) with zero skips. That container is arm64; the real x86 GitHub run remains the arbiter and is recorded below once finished.

### Actual green CI and paired localhost release completed (`f98fc87`)

Portable phone-layout commit **`f98fc87df36985bb93153b874365a0bc29ebd0e9`** (trailer `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`) was pushed to `build/initial-platform`. Real GitHub **Verify run 38181431698** (https://github.com/emoryPW/chicago-stolen-car/actions/runs/38181431698) concluded **success**: npm ci, audit, 484 tests, build, collector and operations suites, Playwright Chromium install, **all 11 unchanged E2E plus release smoke**, and the Docker build/runtime-guard step all passed on the x86 runner. The earlier failing run 38168720077 for `d511207` stays recorded above; no threshold, test or platform was changed to obtain green. Step log: `data/research/release-2026-10-11/ci-fix-watch.log`.

Paired release to real localhost **3001** (after green CI):
- Fresh online backup of the post-refresh production database, verified (`quick_check`/`foreign_key_check` ok, 691,133 events, 468,091 case keys, 33,092 centroids, 23 import runs, 2 sources): `data/backups/cva-backup-20261011T224524Z-56c6214d.sqlite`. Earlier pre-refresh backup `cva-backup-20261011T185936Z-9cbff91e.sqlite` remains.
- Old `dist/` moved to `data/research/release-2026-10-11/dist-before-final-release` for rollback (the previous baseline client also remains in `baseline-build`); `npm run build` rebuilt `dist/` from `f98fc87`, byte-identical to the verified candidate build (`index-BCc3n8-k.js`, `index-BTYh681k.css`).
- Baseline listener **PID 21541** (with its `tsx`/`npm start` parents 21536/21517; verified cwd, open `data/vehicles.sqlite`, old baseline client, no other DB holders) received SIGTERM by PID and exited cleanly. New backend **PID 82378** (detached, parent 1, cwd repo root, open `data/vehicles.sqlite`, `HOST=127.0.0.1 PORT=3001 DIST_PATH=<repo>/dist REQUIRE_DATA=true API_RATE_LIMIT_MAX=0`, log `data/research/release-2026-10-11/server-release.log`). `/api/ready` returns ok for database/schema/client/data. The older baseline server did not have `/api/ready`.
- Private candidate **PID 44918 / port 3002** (verified preview database, `build/` client) stopped by PID; its `preview.sqlite*` copy removed. Only listener now: PID 82378 on 127.0.0.1:3001.

Post-release checks against the real 3001 data and client: **29 API filter populations and 10 zoom bands pass** with no private fields and `Cache-Control: no-store`; default total **691,072**, mapped **686,526**; all **11 E2E pass**; contrast zero low-contrast own text in light and dark; API p95 0.6 to 6.1 ms (cached, 30 samples); screenshots with zero page errors in `data/research/release-2026-10-11/release-shots/` (390 px mapTop 243.84, 320 px mapTop 298.61, 1440 px mapTop 280.55, zero horizontal overflow, 14px body).

Current data facts (unchanged by the release, partial coverage is still the truth): **691,133 raw / 691,072 analytics / 61 suppressed / 686,526 mapped / 4,546 unmapped / 501 undated**; Chicago crimes **448,690 through October 3, 2026** (ready); CPD Find My Car **242,443 through September 30, 2026**, status **partial**, only September 27 verified, May 10, 2025 unreadable and three requested dates unfinished, so the tow history remains explicitly incomplete and unproven. Post-write quality is 9/9. No data rollback, timer, hosting, visibility, domain, license or model/global setting change; repository private, `main` unchanged.

Restart commands: stop only the verified listener PID (`lsof -nP -iTCP:3001 -sTCP:LISTEN`, then check cwd/open DB, then `kill -TERM <pid>`), then `HOST=127.0.0.1 PORT=3001 DATABASE_PATH="$PWD/data/vehicles.sqlite" DIST_PATH="$PWD/dist" REQUIRE_DATA=true API_RATE_LIMIT_MAX=0 node --import tsx server/index.ts` detached. Verification: `npm test`; `npm run typecheck`; `npm run build`; `python3 -B -s -m unittest discover -s tests -p 'test_*.py' -q`; `python3 -B -s -m unittest discover -s tests/ops -p 'test_*.py' -v`; `node scripts/smoke-release.mjs --dist-path dist`; `PLAYWRIGHT_BASE_URL=http://127.0.0.1:3001 ./node_modules/.bin/playwright test --workers 1`; `npm audit`. Rollback: restore `dist-before-final-release` as `dist/` and restart on the same database (the schema is unchanged). Next task: continue the bounded CPD frontier (September 28 and older gaps) only by explicit owner decision.

## 2026-10-11: colorful seasonal official-area UI — baseline and contract

User requests more modern colorful UI/animations, every-year/season selection, corrected incomplete-item presentation, official Chicago divisions instead of grid Areas, and logarithmic/percentile yearly heatmaps. Created non-default branch `feat/seasonal-district-ui` from clean `1c7bb86`. Original application is healthy at3001; no source collection or original event/schema change is part of this application-only milestone.

Baseline coordinator checks: **484 TypeScript tests /32files**, **722 Python tests**, **11 synthetic browser cases**, typecheck/production build and `git diff --check` passed. Loaded-tile real desktop/phone/dark screenshots were inspected and saved ignored under `data/ui-upgrade-before-*.png`. First ad-hoc screenshot capture preceded tile loading; a later capture waited for the full basemap. A mistaken SVG-only paint selector timed out because legacy areas use Canvas, then the corrected response/canvas check succeeded. No failed browser probe is represented as a passing test.

On AC100%, created an online consistent SQLite backup at `data/ui-upgrade-verify-plp0haz0/vehicles.sqlite`, containing691133raw rows and passing `quick_check`. Opening the new WAL-format copy read-only without companions failed on this host; only the offline private copy was converted to DELETE journal mode, after inspection, and reverified. Original WAL/SHM/event rows were untouched. Preview ports4311/4312 are free; candidate builds must use this ignored directory, not overwrite the live client during coding.

Three read-only Workflow readers on the recalled `claude-sonnet-5-5` route stalled for over15minutes after zero to two assistant turns; stopped taskw8pmm7r17. An inherited-reader retry and a primary-model fork returned no usable investigation and were stopped, as was an unresponsive `claude-opus-5-5` planner attempt. No stopped agent is credited with findings. Recovered the project's previously verified selectable architecture entry `claude-fable-5-dd-los-1.6-tpg`; workflow `wf_aa50ee47-1ea` completed with assistant metadata `gpt-6.1-sol`. This is gateway routing evidence, not native-provider identity; coordinator remains Fable5 and no global model/profile setting changed. Generic Opus/Sonnet routing was not asserted to be working.

Coordinator verified official public boundary metadata and downloaded each response into its own new ignored directory, running Python with `-I`. `fthy-xz3r` is a visualization: its unusable resource returned25empty-geometry features and was rejected; metadata points to real dataset `24zt-jpfn`. That real source returned25valid MultiPolygon features:22numbered police districts and three `31ST` features. The additional group's meaning is NOT verified (do not call it Airport); preserve/merge it as Source area31, yielding23groups. Community `igwz-8jzy` returned77valid MultiPolygons IDs1–77. All rings closed, coordinates finite/in geographic bounds: police27564vertices/3holes, community52641vertices/1hole. Original response hashes: police8e6e70087936f59bfce4d0596c72ff247d00746d8c3ae9541e4a6427884f9d81; community3468ac30bd813fa17d755b12a911a43c44f251465604bbe8e1ca1b1b540dca66. Polygon publisher updates2013/2025 are distinct from acquisition2026-10-11.

Adopted bounded planner mechanism—shared cached scalar membership, no event migration, global authoritative date bounds, complete accounting and continuous colors—but froze simpler backward-compatible names/shapes in `docs/SEASONAL-DISTRICTS.md`, `docs/API.md` and `shared/api.ts`: `areas/areaScheme`, `/api/geography`, `mode=districts&scheme`, `areas/geography` result fields. Coordinator correction overrides the planner's unverified airport label. Design critique replaced a generic tinted-card idea with the real Chicago boundary silhouette and compact transit-inspired period navigation. Retained three categorical palettes pass light/dark all-pairs validation; light aqua's2.74:1 warning requires labeled/table alternatives.

Current data remain691133raw/691072analytics/61suppressed/686526mapped/4546unmapped/501undated; crimes throughOctober3 and CPD throughSeptember30, with63unreadable pages,17unverifieddates and an uncollected undated tail. Zero rows merely await geocode. Dates, make/model year and unsupported locations must not be invented to make fields look complete.

Next: disjoint backend/geography, frontend and synthetic-browser coding against the frozen contract; independent diff review; full candidate/live-copy/palette/contrast/phone/Linux/performance/packaging verification; safe commit/push and actual CI; paired3001 deployment only after acceptance. Restart/test commands remain above; candidate uses explicit private DATABASE_PATH and isolated DIST_PATH with PORT4311. No timer/hosting/visibility/license change.

### 2026-10-11: source-integrity correction for police group 31 (geography assets)

Coordinator correction applied to the vendored assets, contract comments and docs; no source request was made. Police `dist_num=31` has only the official `dist_label=31ST` and one of its three polygons lies far south near 41.695, -87.693, so **"Airport" is not verified and is not used anywhere** (asset, code, docs or tests; a test now fails if the word appears in the public catalog). The group is `id 31`, `name "Source area 31"`, original `sourceLabel "31ST"`, displayed as "31ST (source area)" and kept visibly separate from the 22 numbered districts: **23 groups = 22 numbered districts + Source area 31**.

Accounting verified against the ignored raw snapshots (`data/geo-police-boundaries-_ixmdntg`, `data/geo-community-boundaries-z93cupno`): police 25 source features/polygons, 28 rings, 3 holes, 27,564 vertices all present, and every merged group geometry is exactly equal to its source polygons (three components under 31, none dropped or duplicated); community 77 features, 79 polygons, 80 rings, 1 hole, 52,641 vertices exactly equal. Content-derived versions are unchanged (police `56bbd3df6e0b7987`, community `00b55b2281bfab6c`); only `source.note` text changed.

Date semantics: police metadata says current boundaries are updated when revised and implemented (as needed); publisher geometry update (`rowsUpdatedAt`) is 2013-02-13 (the 2024-12-02 `viewLastModified` is a view-metadata edit); community geometry update is 2025-04-22. `snapshotDate` 2026-10-11 is the acquisition date, not a boundary revision, and historical records are not reconstructed historical police assignments.

Files: `scripts/normalize_geography.py` (notes), `shared/geography/{police,community}.json` (regenerated, same geometry), `shared/api.ts` (comments only, no shape change), `docs/API.md`, `docs/SEASONAL-DISTRICTS.md`, `docs/SOURCES.md`, `tests/server/geography.test.ts` (new accounting test, passes). Open item for the backend coder, not caused by this change: `server/app.ts` imports `aggregateDistricts` from `server/areas.ts`, which currently exports `listMapDistricts`, so `npm run typecheck` fails and the `/api/map?mode=districts` HTTP test returns 500 until the two files agree. Next: finish backend mode wiring, then frontend and e2e against the frozen contract.

### Implementation, independent review and real-copy verification

Implementation/review workflow `wf_23e35c7c-176` completed three disjoint coding lanes and three independent reviews. Coding selected `claude-fable-5-dd-hgih-hsalf-8.3-inimeg`; actual assistant metadata reports `gemini-3.8-flash-exp-a` / `gemini-3.8-flash-n`. Reviews selected the recovered architecture entry and report `gpt-6.1-sol`. These remain gateway labels, not certified native providers. Generic requested Opus/Sonnet attempts were not represented as completed coding.

Backend now exports/wires `aggregateDistricts` correctly; the earlier in-flight name mismatch is resolved. It registers bounded indexed scalar membership, full-area selected composition, strict filters and immutable safe catalogs without event/schema changes. Backend independent review found no concrete defect; 269 server tests/typecheck passed and its independent 10000-coordinate-per-scheme reference classification agreed. Coder also reported exact indexed-vs-full-ray equivalence for all263955distinct copied mapped coordinate pairs, full535unit/722Python/26operations passes. No visual acceptance follows from those reports.

The private offline copy initially failed guarded quality with `open_failed`: conversion to DELETE mode left a stale SHM on this macOS SQLite build. Fresh lsof found no copy holders, rollback header was verified and no WAL existed. Only that owned offline copy's SHM was renamed to `vehicles.sqlite-shm.offline` (not deleted); original companions were untouched. Two fixed-as-of `2026-10-12T03:15:00Z` quality runs then returnedexit0, 9/9invariants, zero failures/three warnings, byte-identical reports and unchanged database SHA256. Copy mode0600.

Launched isolated candidate on4311, task`b1scmwgah`, observedlistenerPID39054, explicit private DATABASE_PATH and `frontend-build` DIST_PATH with REQUIRE_DATA=true. Readiness allfourchecks true. Coordinator `node data/ui-upgrade-verify-plp0haz0/verify-api.mjs` passed **32filterpopulations**, alllegacy map modes and bothofficial schemes, complete weights/partitions/suppression/publicallowlists/masked blocks, and **14strict invalid requests**. IncludesAutumn2026(9290selected/9121mapped), cross-yearWinter, leapFebruary, sparse1991, futureemptyWinter, multi-police/community, source/type/bbox/weekday combinations and explicitnone. Full default map counts unchanged686526; police assigned684295/outside2231/unmapped4546. Runtime aggregate evidence is ignored in that directory.

Thirty warm requests/case: policeallp951.72ms/9607bytes; communityall2.02ms/22164bytes; Autumnpolice2.46ms; subsetpolice2.06ms; analysis8.26ms; legacypoints6.49ms. No sampling or dropped district records was used to meet these timings; cold/RSS/final browser measurements remain separate gates.

Initial actual-content candidate captures had zero JSerrors/overflow and scoped own-text contrast failures in neither theme, but **390mapTop384.23px** (desktop352.94,320phone435.30), violating the unchanged390<=320gate. Exact culprit: headerstarts228.16 with153.08height; mode/appearance controlblock118.59px. Modernization was also still visually close to baselinegray chrome; no successful redesign/release was claimed from a passing build. These earlier screenshots remain ignored as evidence, not the accepted design.

Initial independent review found five UI P2s (fresh inspector selection ignored, geography errors affecting legacy modes, geometry-version mismatch not gated, stepped future year absent from dropdown, tied-percentile legend false endpoints) and three browser P2s (missing actual version/late-geometry states, conditional multi-area feature assertion, incorrect shared-edge fixture classification). Fix/recheck workflow`wf_38a018c8-4cd` corrected them; **545units/typecheck/isolatedbuild and17browsercases passed**. Its actual latest390mapTop304.5/nooverflow/body14/support12passed. Remaining independent findings: cached-catalog Tryagain cannot fetchnew version, defaultloglegend uses observedmin/median at mathematically wrong axispositions, and stalepolygon test checks popup instead of actualinspector. Coordinator strengthened the latter's actualinspector/selection/action gate and added true cachedV1-to-V2Tryagain recovery without page reload.

Read-only visual planner`wf_f981aa32-58f` returned structural below-map appearance controls, stronger navy/lake/type hierarchy, motion-reduction constraints and faithfullogaxis plan. Current finish/review workflow`wf_45e94f55-76c` owns src only to implement that plus recoverablegeo cache retry and truthful22districts+Sourcearea31wording, preserving the preceding fixes; coordinator owns the final E2E guard. No production restart/collection/commit/push occurred. Next exact gates: receive/review finish, rebuild isolatedfrontend-build, rerun17E2E/newcached-versionguard, actual light/dark/320/390/desktop/Linux screenshots/contrast/reducedmotion, unit/Python/ops/security/container/API checks, private staging scan, commit/push/matchingSHAgreenCI, paired3001release by freshly verified PID.

### 2026-10-12: visual finish, quantitative/reduced-motion corrections and final timing blocker

Finish workflow `wf_45e94f55-76c` implemented the stronger navy masthead/lake period navigator, 24px desktop/15px phone heading, secondary appearance controls below the map, exact log reference axis with separate observed-count readouts, per-scheme geography retry epochs, and truthful 22districts+Sourcearea31 wording. Its independent reviewer reproduced two remaining defects despite550unit/17browser passes: universal reduced-motion transform removal collapses Leaflet tile/layer positioning (P1), and a flex-layout midpoint tick sits beyond the gradient (P2).

Coordinator fixed those small scoped defects: global reduced-motion suppresses animation/transition only while press/hover transforms remain scoped to application controls; Leaflet positioning is preserved. Continuous scale is a two-row grid and midpoint labels are positioned at the actual normalized value, including rounded logarithmic ticks. New browser coverage checks four distinct reduced-motion tile positions, no application press movement, physical legend-tick alignment, actual inspector/selection invariance during held/mismatched geography, and cached V1-to-V2 retry without reload. Independent final check `wf_b68a7db9-c93` reported no remaining scoped findings, 32focused unit tests/three browser cases and additional SVG/Canvas/pane probes passed. Coordinator full550unit/typecheck/build and18browser cases passed at that checkpoint;722Python and26operations also passed, npm audit zero advisories.

Actual-content final screenshots were inspected: navy/lake hierarchy, official area/heat views, no JSerrors/overflow, body14px; 390phone mapTop292.94<=320,320phone329.61,desktop358.73. Main default full-history page heights are3358phone/3114desktop (not the smaller synthetic fixture). The refreshed light-text token initially failed scoped contrast3.78–4.17:1; changing only light `--muted` to#53677d restored zero below-threshold own-text findings in both themes. Exact Autumn2026 real-data interaction preserved9290selected records across police/community/heatmap views with percentile mode and no page errors; pictures remain ignored in `shots/`.

Non-root production image `chicago-vehicle-atlas:seasonal-20261012` built. Runtime asset/scalar probe passed23police/77community and district1 lookup, no .env/database/cookie image files, strict missing-data startup correctly failed. An initial ad-hoc probe used nonexistent getGeography export and failed; corrected probe used actual getGeographyResponse, not a product change. Ten complete legacy responses match the still-running original3001server exactly, including source/type/date/none/unknown/bbox/weekday/points/fullgrid/bubbles/records queries and no-store headers. Original3001PID82378 and private4311PID39054 remain identified; no production restart/data write.

First Ubuntu Chromium archive test was blocked before E2E by macOS AppleDouble `._atlas.spec.ts`; retry archive uses COPYFILE_DISABLE=1/--no-xattrs, not a test/platform waiver. Actual Ubuntu24.04/Node24.20.0/DejaVu Sans then built successfully and passed17of18browser cases, but seasonal request assertion saw intermediate January bounds instead of Autumn. A parallel macOS rerun failed the same immediate-request assertion plus strict duplicate popup DOM in legacy Grid bubbles (16of18). Previous passes are not substituted for these failures; no matching-SHA CI/publication/release is yet claimed.

Continuation planner/coder/reviewer workflow `wf_2bde1c96-639` is narrowing those two timing issues without weakening date/uniqueness/geometry/stale/privacy checks, `.first()` workarounds or automatic test retries. Its initial script had an unescaped inline backtick causing ReferenceError before any agent ran; corrected and resumed. Next: complete that reviewed timing fix, rerun18macOS/Ubuntu E2E and final suites/contrast/API/container checks, stage only source/public-boundary assets, commit/push, verify actual matching-SHA greenCI, then paired3001release and fresh live checks. Runtime logs/copies/images remain ignored; source collection/schema/visibility/hosting/license remain unchanged.

### Ubuntu 390px synthetic page-height and masthead Filters contrast fix verified

Diagnostic measurement in `mcr.microsoft.com/playwright:v1.63.0-noble` (Node 24.20.0, `fonts-dejavu-core` → `DejaVu Sans`) reproduced the exact `3092px` vs `< 3000px` failure at `tests/e2e/atlas.spec.ts:1749–1795` (while macOS measured `2973px`):
- Pre-fix 390×844 Linux vs macOS section heights (saved in `data/ui-upgrade-verify-plp0haz0/linux-before-geometry.json` and `macos-before-geometry.json`):
  - `.count-legend--continuous`: `216.28px` on Linux vs `173.50px` on macOS (`+42.78px`), because `.legend--continuous` wrapped to `131.34px` vs `88.56px` (`flex: 1 1 220px` on `.continuous-ramp` plus `14px` column gap prevented the ramp from sharing a row with `0 (no records: 12)` at `364px` inner width under `DejaVu Sans`) and `.count-legend__note` wrapped to 5 lines (`80.94px`).
  - `.table-panel`: `619.03px` on Linux vs `592.64px` on macOS (`+26.39px`), with `.table-panel .panel__head` at `162.34px` (title `18px`, 6-line introduction `104.34px`, and a separate `30px` row for the `Rows` selector) and `.table-panel .pager` wrapping to 2 rows at `68.69px` vs 1 row (`41.30px`) on macOS (`+27.39px`).
  - `.analysis-panel`: `990.06px` on Linux vs `955.67px` on macOS (`+34.39px`).
  - `.site-footer`: `145.34px` on Linux vs `127.95px` on macOS (`+17.39px`).

Applied minimal below-map layout and copy refinements plus the masthead `Filters` button specificity fix across `src/components/RecordsTable.tsx`, `src/components/CountLegend.tsx`, and `src/styles/app.css`, with unit regressions in `src/components/CountLegend.test.tsx` and `src/components/RecordsTable.test.tsx`:
- `src/components/RecordsTable.tsx`: added `.table-panel__head` / `.table-panel__intro` hooks and shortened the visible records introduction while preserving event-date ordering (undated last), single-source-record semantics, omitted crime vehicle make/year, manufacturer model-year vs event-year distinction, and honest retention of missing dates/blocks (`.table-panel .panel__sub` height on 390px Linux: `104.34px` → `86.95px`, 6 → 5 lines; all per-record notes unchanged).
- `src/components/CountLegend.tsx`: expressed the continuous scale note (`log1p(count) / log1p(max)` and empirical mid-rank percentile semantics, filter/year rescaling, cross-year/rate/uniqueness/current-location cautions) in 4 lines instead of 5 on 390px Linux (`.count-legend__note`: `80.94px` → `64.75px`, saving `16.19px`; reference ticks, observed readouts, and map occurrence-geography caveat in `src/components/MapPanel.tsx` untouched).
- `src/styles/app.css`:
  - Scoped `.masthead .masthead__filters` (and `:hover:not(:disabled)` / `:active:not(:disabled)`) so later `.button` / `.button--ghost` rules do not override the light-on-navy `Filters` button foreground (`#fcfcfb`, computed contrast `10.34:1` light / `10.67:1` dark idle and `7.97:1` / `8.19:1` hover/focus).
  - Under `@media (max-width: 720px)`, placed the records title and `Rows` selector on one grid row with `.panel__sub` spanning row 2 (`.table-panel .panel__head`: `162.34px` → `114.95px`, saving `47.39px`), tightened `.legend--continuous` / `.continuous-ramp` flex basis so the ramp shares the zero-swatch row on 390px Linux (`.legend--continuous`: `131.34px` → `97.95px`, saving `33.39px`), kept `.table-panel .pager` on one row (`68.69px` → `37.30px`, saving `31.39px`), and trimmed phone-only vertical gaps in `.analysis-panel` (`-24.00px`) and `.site-footer` (`-16.00px`).

Post-fix measurements and verification (saved in `data/ui-upgrade-verify-plp0haz0/linux-final-geometry.json`, `macos-final-geometry.json`, `linux-18-tests.log`, and `browser-live-final.log`):
- 390×844 synthetic `pageHeight`:
  - Ubuntu Chromium (`DejaVu Sans`): **`3092px` → `2918px`** (`-174px`, `82px` below the unchanged `< 3000` assertion at both the test evaluation point and settled render); `mapTop = 292.70px` (`<= 320`), `mapHeight = 405.11px` (`>= 320`), `visibleMapHeight = 405.11px`, `overflow = false`, body `14px`, support `12px`.
  - macOS Chromium: **`2973px` → `2834px`** (`-139px`, `166px` below `< 3000`); `mapTop = 293.60px` (`<= 320`), `mapHeight = 405.11px`, `overflow = false`.
  - 320×720 and 1440×1000 (light and dark): `overflow = false`, `h1Count = 1`.
- `npm run typecheck` and `npm test`: **558 passed in 37 files** (including 553 passed in 36 client/shared files); isolated `npm run build -- --outDir data/ui-upgrade-verify-plp0haz0/frontend-build` passed; Python collector (`722 passed`) and operations (`26 passed`) suites green.
- All **18 unchanged E2E tests** in `tests/e2e/atlas.spec.ts` passed with 1 worker and 0 retries/skips on both macOS Chromium (against candidate 4311) and Ubuntu 24.04 Chromium (`Playwright 1.63.0`, Node 24.20.0, `DejaVu Sans`, isolated port 3109 server), plus 5 consecutive passes each of the stale-map (`:2142`) and seasonal navigation (`:2823`) suites on Ubuntu.
- Live-copy candidate 4311 browser & Canvas-based contrast verification (`verify-browser-live.mjs`) passed across desktop light/dark, 390×844 phone (`mapTop = 292.94px`), and 320×720 small phone with **0 contrast findings** across 882–1,075 checked text nodes per view and 0 page errors.
- Candidate 4311 (PID 39054) and baseline 3001 (PID 82378) remain running and untouched; `dist/` and databases were not modified. Next task: independent review of the layout/contrast and timing diff, commit and push on `feat/seasonal-district-ui`, confirm green matching-SHA GitHub Actions CI, then execute the paired localhost 3001 release.

### 2026-10-12: assembled-font verification and cold-area performance

Independent layout reviewer `wf_8ac8ef1b-10f` found a stock-Ubuntu 320px ramp overflow in the served `index-DkXa7ouz.css`: its fixed 140px minimum allowed the grid to shrink below its labels. The source had already removed that minimum, but a SendMessage-resumed coder continued working after the outer workflow handoff, leaving source/build snapshots inconsistent. Coordinator identified/stopped that exact resumed actor and rebuilt the isolated client. Its useful additional 19th synthetic test sweeps 320–420px in both scales and protects intrinsic sizing; temporary DBG logging was removed. Independent recheck `wf_0264b1ed-361` and its resumed read-only review verified the actual source/served `index-BoHCW0pP.css`: no remaining ramp defect, 320px scrollWidth320 in both stock WenQuanYi and installed DejaVu, endpoints contained, midpoint error <0.016px, 390px mapTop294.94/292.03 and synthetic pageHeight2757/2918. Minimum body14/support12 and idle/hover/active Filters contrast remain green.

Real-copy API reconciliation again passed all32 populations/14invalid requests, but exposed first-area summary latency around21seconds rather than the earlier warm millisecond figures. Performance workflow `wf_4adec1d7-18b` added conservative, epsilon-expanded component bounding-box candidate ranges before the unchanged global scalar, using lazy SQL CASE to prevent out-of-candidate classification. No cache enlargement, persistent memberships, rounding, geometry/schema/data changes or lost records. Three fresh-process means: police1 789.17ms (previous21,057ms), community1 167.45ms (20,770ms), Source31 78.76ms (20,714ms), multi-police1/2/12 2,863.28ms (20,704ms); warm means1.7–3.6ms. These are measured populations, not a blanket latency promise. Independent review found no scoped defect:274server tests,24pruned/unpruned SQL comparisons and160,194 geometry-derived boundary probes, zero candidate false negatives, bounded original65,536-coordinate cache retained.

Coordinator rebuilt/typechecked and passed558units/37files,722Python,26operations, zero npm advisories, public-path/credential/catalog allowlist scans, original read-only quality9/9 with0failures/3warnings, and non-root final image/runtime guards/security/synthetic smoke. Image source digests are saved; rebuild it if later product source changes. Scoped actual-content contrast (CSS color functions converted via Canvas) passes both themes and320/390/1440, with9290Autumn records preserved across police/community/heatmap. Screenshot readiness now waits for tiles covering the viewport rather than one transient scaled old tile. These corrections do not create missing source records.

The resumed coder also left owned detached probe services and a real-copy temporary SQLite directory with non-private permissions. Coordinator traced their launch, tightened only that copy to0700directories/0600files, and stopped exact PIDs76318/76703 after fresh identity checks; original3001/4311 remain healthy. No live original WAL/SHM was removed. Reviewed optimized backend now runs on **127.0.0.1:4312, PID84685, task b5n96zv0w**, explicit original verification-copy DB and isolated frontend-build, REQUIRE_DATA=true. `api-optimized-accepted.log` confirms32populations/alllegacy modes/bothschemes/14invalid requests reconcile unchanged with public allowlists/no-store. Original service remains PID82378/3001; no milestone commit, push, matching-SHA CI or production release yet.

Remaining blocker is genuinely repeatable normal-motion polygon inspection: stock full19 passes, but repeated membership clicks sometimes select District10 instead of1; exact title/count assertions now catch it (not a substring workaround). Stable pane snapshots alone do not prove the requested geographic center. Planner `wf_686ec70c-0f6` identified the initial animated fit completing over a later nonanimated inspection pan as a plausible product race; initial full-fit synthetic center is District10. Focused finish/review `wf_779b8224-3d3` owns only MapPanel and its unit/E2E tests to confirm/defer latest inspection intent across public zoom events, cancel obsolete intent, and click/assert an exact synthetic geographic point while preserving normal motion and all endpoint/count/geometry gates. No unrelated edits or source imports. Next: accept that independently reviewed finish, rebuild candidate/image, run all19+ cases and repeats on macOS/stock Ubuntu/DejaVu, final live visuals/counts/scan, then authorized feature-branch commit/push, actual matching-SHA green Verify CI and paired3001 deployment with a fresh verified online backup.

Restart gates: `npm test`; `npm run typecheck`; `npm run build -- --outDir data/ui-upgrade-verify-plp0haz0/frontend-build`; `PLAYWRIGHT_BASE_URL=http://127.0.0.1:4312 npx playwright test --workers 1`; `ATLAS_VERIFY_URL=http://127.0.0.1:4312 node data/ui-upgrade-verify-plp0haz0/verify-api.mjs`; `node scripts/smoke-release.mjs --dist-path data/ui-upgrade-verify-plp0haz0/frontend-build`. Stop only freshly identified owned PIDs/tasks; never start a duplicate listener or alter original3001 before greenCI.

### 2026-10-12: final interaction correction and green local acceptance

Confirmed the inspection race: Leaflet's pending initial zoom completed over a subsequent inspection pan. The final tracker retains only the latest fresh/open intent and applies it after public zoomend; closing, stale/error/scope/scheme/mode changes and dragging cancel it. Exact synthetic EPSG:3857 tile-coordinate clicks and viewport checks replace the invalid assumption that the screen centre always equals District1. Normal and reduced motion remain covered. Independent review `wf_779b8224-3d3` found two further P2s: newer Fit to results must cancel inspection intent, and same-zoom fits must not create a phantom zoom lifecycle. `wf_78cecb49-6e2` fixed both with public getBoundsZoom/padding/cap checks and two explicit regressions; its independent review reported no remaining scoped findings.

Additional strict Linux repeats exposed a 3–6px residual pixel-origin offset from issuing the inspection pan *during* an active zoom even when public getCenter reported the correct citywide centre. Coordinator now queues without performing that immediate pan, preserving instant panning when no zoom is active. `wf_925853d3-433` verified the small logic and identified one remaining old unit assertion, corrected to require zero in-flight pans. No camera tolerance was raised: the regression still polls the original absolute5px city-centre check, exact District1/70, all four endpoint membership values and no-bbox semantics. A temporary reference-viewport experiment was removed; synthetic diagnostic hooks exist only in owned disposable copies, never product code.

A further repeated legacy zoom test observed all retained Leaflet tile levels and returned null despite the correct requested zoom. Its observation now requires fully loaded foreground-level tiles and no active zoom animation, not removed/obsolete tile layers; the requested zoom/resolution, popup uniqueness/content, focus ring and no-analysis-refetch assertions remain unchanged. Final actual test files contain no DBG logging, skips, automatic retries or weakened geometry assertions.

**Final local acceptance:**564TypeScript tests/37files, typecheck/production build,722Python,26operations, zero npm advisories;21/21 full E2E on macOS and Ubuntu24.04 Chromium with both stock WenQuanYi and installed DejaVu. Final repeated cases: macOS20/20, stock Linux20/20 and DejaVu30/30, zero retries/skips. `linux-green.log` also completes synthetic release smoke; earlier failed logs remain evidence, not substituted passes. Real-copy32populations/14invalid requests and10 complete legacy responses match original3001 exactly; outside/unmapped/suppression/public allowlists/no-store remain correct. Original quality passes9/9,0failures/3warnings; event/schema data unchanged. Non-root image `chicago-vehicle-atlas:seasonal-20261012-frozen` passes bundled23/77geography/scalar, private-file exclusion, strict missing-data rejection, dev/synthetic readiness/security/cache and clean shutdown. Source digests match the accepted build.

Final actual-content light/dark/390/320/desktop captures and scoped contrast are green, no page errors/overflow;390mapTop292.94/body14px. Autumn2026 stays9290selected/9121mapped across official schemes and percentile heatmap. Unavailable-field notes now distinguish no *verified* date/no *usable* block/no *valid* coordinates from claiming a source published nothing; this includes quarantined unverified future dates without fabricating replacements. Publication scan covers43explicit intended paths and exact public geometry allowlists, with no data/databases/raw source/cookies/credentials/images staged. Review/code routes continue to report GPT6.1Sol/Gemini3.8Flash gateway labels, not certified native providers; coordinator remains Fable5 and no global setting changed.

Local coding milestone is accepted; next exact action is authorized commit/push on feat/seasonal-district-ui with the Fable5 trailer, verify actual matching-SHA GitHub Verify CI, then fresh verified online backup and paired backend/client3001 release by freshly checked PID. Production remains82378/3001 and private candidates39054/4311,84685/4312 until that release; no public hosting, license, visibility, scheduler, source refresh or data rollback is implied.

### 2026-10-12: green GitHub CI and seasonal paired release completed

Published **c3abac5155af4e5ae02b52b8542797cce2890bdb** on private `feat/seasonal-district-ui`, with the required Fable5 co-author trailer; default main and repository visibility unchanged. Staged43 explicit source/tests/docs/public-geometry paths passed credential/path/allowlist checks. One newly staged blank EOF in server/areas.ts was removed before commit (whitespace only). Actual matching-SHA **Verify run38305102883** concluded **success**: https://github.com/emoryPW/chicago-stolen-car/actions/runs/38305102883 . All npm install/audit/564tests/build, Python/operations,21browser scenarios/release smoke and Docker build/runtime guards passed on the real x86 GitHub runner; local green was not substituted for CI.

After greenCI, made a fresh bounded online backup, independently verified: `data/backups/cva-backup-20261012T203841Z-1e19a6b6.sqlite`,398053376bytes, quick_check/foreign_key_check ok, schema1/public-ID salt preserved;691133events/468091casekeys/33092centroids/23importruns/2sources. Backup directory0700/file0600. No backup pruning or data restoration ran.

Freshly verified old production PID82378/cwd/open originalDB, sent SIGTERM only to that PID, and preserved its dist at `data/ui-upgrade-verify-plp0haz0/dist-before-paired-c3abac5`. Copied the accepted isolated client to dist, then launched the matching backend **PID80519**, detached parent1, explicit `HOST=127.0.0.1 PORT=3001 DATABASE_PATH=<repo>/data/vehicles.sqlite DIST_PATH=<repo>/dist REQUIRE_DATA=true API_RATE_LIMIT_MAX=0`; readiness has allfourchecks true. Launch/rollback guard is ignored `deploy-paired.py`, startup log `server-paired-release.log`. No mixed live backend/client or schema migration; rollback source/client remain private and rollback was not invoked.

Post-release against **http://127.0.0.1:3001**:32actual-data populations/alllegacy modes/bothofficial schemes/14invalid queries pass; all21synthetic browser scenarios and live security/cache/private-path smoke pass. Actual light/dark/390/320/1440 loaded-tile captures,9290Autumn police/community/percentile heat interaction, no page errors/overflow and zero scoped text-contrast findings pass. 390mapTop292.94,320329.61,desktop358.73, body14px. Separate originalDB quality passes9/9,0failures/3warnings and exact before/after totals agree. Thirty warmed requests/case measured p95:police map5.74ms/community107.80ms/police1summary27.48ms/Autumnheat8.86ms; cold selection benchmarks above remain separate, not a universal latency claim.

Stopped only freshly identified private preview tasks/PIDs39054/4311 and84685/4312; their copied DB and evidence remain private, original live companions untouched. Only application listener is **80519 on127.0.0.1:3001**. Data remain691133raw/691072analytics/61suppressed/686526mapped/4546unmapped/501undated; crimes448690 throughOctober3 andCPD242443 throughSeptember30, partial.63unreadable pages/17unverified dates/uncollectedundated tail and genuinely absent attributes remain disclosed, not fabricated or claimed repaired by UI work. No source refresh, scheduler, paid/public hosting, domain, license, visibility or global model setting changed.

Restart: verify current3001PID/cwd/open originalDB before stopping it, then launch `HOST=127.0.0.1 PORT=3001 DATABASE_PATH="$PWD/data/vehicles.sqlite" DIST_PATH="$PWD/dist" REQUIRE_DATA=true API_RATE_LIMIT_MAX=0 node --import tsx server/index.ts` detached. Verify `/api/ready`, `PLAYWRIGHT_BASE_URL=http://127.0.0.1:3001 npx playwright test --workers 1`, `ATLAS_VERIFY_URL=http://127.0.0.1:3001 node data/ui-upgrade-verify-plp0haz0/verify-api.mjs`, and `python3 -B -s -m ingestion quality --db data/vehicles.sqlite`. Application rollback uses preserved original client and rollback-source backend on the same original database; do not restore data for this schema-unchanged release. This UI milestone is complete; additional upstream collection remains a separate explicit owner scope.

### 2026-10-12: area heat-scale outlier fix and main publication

- Pushed `c5c6242` to `origin/main` as a fast-forward of `feat/seasonal-district-ui` (no force push). Production PID 80519 was found gone (port 3001 empty); restarted the identical backend as **PID 87752** with the documented command, `/api/ready` all four checks true. Cause of the exit was not investigated.
- Heat report: no data fault. All-data police districts span 108 (Source area 31) to 47,908 (District 8), median 29,894. In 2023-2025, District 1 is about 3x the median because Find My Car private tows repeat at a few occurrence blocks (e.g. `011XX S CANAL ST` 6,025 rows, `048XX N BROADWAY` 6,930 rows, all block-centroid). These are real repeated source records, not corruption; they are not crime rates.
- Rendering cause: the default log scale was zero-anchored (`log1p(c)/log1p(max)`), and one tiny area (14 rows in 2024) plus one dominant area compressed the rest into the top of the ramp (2024 median t=0.87). Changes: log scale now anchored at the smallest positive count (`logRangeNormalized`), legend ticks/notes updated to match, and the **default color scale is now percentile** (rank-based, outlier-proof). Log stays selectable. 565 unit tests, typecheck and 21 browser scenarios pass against the live server; no page errors.
- Deployed to `dist/` (previous client kept at `data/dist-before-logscale`). Rollback: `rm -rf dist && cp -R data/dist-before-logscale dist`.
- Not deployed: systemd/Nginx/Docker templates (no systemctl/nginx on this macOS host; no scheduler installed).

## 2026-10-14: bounded CPD refresh and rolling heatmaps — preflight

The user explicitly authorized continuing bounded recent CPD collection and historical gap verification, and requested scheduled CPD reads with last-7/30/60-day heatmaps by grid and official zone. Created `feat/cpd-rolling-heatmaps` from clean, synchronized `fix/heat-scale-percentile` (`0f40648`). This is not authorization for a full/undated crawl, guessed locations, deletion, paid hosting or publication of private data.

- Baseline `npm test`: **565 passed / 37 files**; `npm run typecheck` passed. Existing localhost listener remains PID87752/3001; no backend restart or database write occurred.
- Environment: macOS, `/usr/bin/python3` 3.9.6, `/opt/homebrew/bin/node` v26.7.0. No existing Chicago/vehicle/CPD launch agent was found. Power preflight reported battery37%, then36%, lid open. The user said the laptop can be charged; a subsequent measurement still reported battery, so long collection has not started. A bounded background power wait will report AC/open-lid readiness; charging intent is not treated as measured AC power.
- `python3 -B -s -m ingestion refresh --db data/vehicles.sqlite --sources cpd --interval-days 1 --max-dates 5 --max-requests 120 --max-seconds 1200 --dry-run` succeeded read-only, with no locks/state writes/upstream calls. It reports34eligible dates (17recent/17repair); selected September28, June14 2025, October11, September29 and October14. Estimated139requests/2085seconds exceeds this deliberately smaller120/1200 budget; a real attempt under those limits may be partial, never a promised completed refresh.
- A fixed read-only `source-audit --delay 2 --timeout 10 --retries 1 --until 2026-10-14` stopped with exit5/request_failed on its first blank-results request after about10seconds. One of12planned logical checks was attempted; the other11were skipped. No source total was observed or database touched. The public search form separately returned HTTP200 in0.184seconds, so the short query timeout does not establish a site-wide outage or access denial. The bounded retry with `--timeout 30 --retries 1` **completed at2026-10-14T22:56:00Z:12logical/12attempts/12successes**, no pagination or database writes. CPD advertised563625; ten type totals summed562215 (unexplained non-atomic difference1410). Crimes advertised448806 throughOctober5. Advertised counts are not loaded coverage/completeness denominators; no retained rows were removed or refreshed by this audit.
- Planning is read-only. Intended semantics are Chicago calendar-day rolling windows including today, existing full-count grid/official-zone aggregation, explicit CPD scope and actual retained-date/partial-coverage warnings. Do not anchor “last7days” to the newest retained record to hide lag, and do not label uncovered empty windows as no events.

### Adopted incremental contract and isolated verification

The read-only planner did not return a usable report within the bounded wait and was stopped; no findings are credited to that attempt. Coordinator inspected the actual App/PeriodNavigator/dates/filter/resource hooks and refresh cadence/systemd entrypoints, then froze this additive approach for the coder:

- Existing Period navigator gains recent-7/recent-30/recent-60 options, not another above-map row. Explicit rolling intent selects CPD-only and known dates while preserving unrelated filters, uses inclusive Chicago calendar bounds, advances at Chicago midnight and clears on manual date or non-CPD source override. Existing grid heatmap and official police/community zones count the same full selected population; no event/schema/server endpoint migration.
- Recent views poll only local selected API resources every5minutes when visible, with foreground catch-up and in-flight/stale-response protection; immutable geography is not repeatedly fetched. A below-map Recent CPD coverage region shows actual requested/retained dates, lag/partial/empty cautions and does not claim an OS scheduler is installed.
- User-local macOS launchd will check every15minutes and delegate to existing CPD-only `ingestion refresh` with interval1day, max5dates/252attempts/3780upstream seconds. Existing `check_source_cadence` anchors eligibility to max(attempt/check/success), so failed/partial attempts do not cause15minute upstream retry loops; operator-review latches remain honored. No force/full/undated/reset or new collector engine.
- Wrapper requires measured AC/open lid and an existing DB, checks power during the owned child, maintains private atomic status/logs/lock, supports exact-job install/status/uninstall, and cancels only owned PIDs with bounded cleanup. It must not turn waiting/partial/failure into source success, initialize missing data, touch unrelated launch agents, or expose private operational state through the API. Login/awake/power limitations remain explicit.
- Coordinator added `tests/e2e/recent-cpd.spec.ts`:5synthetic scenarios discovered successfully by Playwright, covering selected endpoint/window parity, grid/both zones, preserved filters/manual overrides, midnight/source overrides, visible/hidden polling with stable camera and honest lagged phone emptiness. These tests are not yet a claimed browser pass.
- Created an online consistent candidate snapshot `data/research/cpd-recent-20261014-2_87rcdb/preview.sqlite`:398053376bytes/691133events, quick_check/foreign_key_check/schema/salt checks pass. Directory0700/file0600 and Git ignored. It is an isolated working preview, not a replacement for the original database. Candidate client build target is sibling `frontend-build`; preview port4313 was confirmed free. Original3001/PID87752 is untouched.

Restart: inspect `git status --short --branch`, current3001listener and active collectors before edits/collection. Recheck `pmset -g batt` and lid state before a long bounded refresh. Existing read-only preflight command above is safe to repeat; a real refresh must retain existing locks, backup, checkpoints and post-write geocode/quality. Candidate build: `npm run build -- --outDir data/research/cpd-recent-20261014-2_87rcdb/frontend-build`; candidate launch must use explicit private DATABASE_PATH/DIST_PATH and PORT4313. Next: finish implementation, independently verify/review all changes, run new/existing browser and unit/operations suites, confirm actual CI, then safely release paired backend/client and install only the reviewed user-local scheduler. No scheduler is installed yet.

### Candidate UI accepted locally; scheduler review fixes required before installation

- Coder delivered rolling-window UI, stdlib macOS scheduler, unit/operations tests and API/plan/README updates without changing production/dist/originaldata or installing anything. Coordinator independently passed **590TypeScript tests/39files**, typecheck/isolated build, **772Python tests**, **76operations tests**, and **zero npm advisories**. The new scheduler contributes50mocked tests; a passing count alone is not installation acceptance.
- Isolated candidate4313 passes readiness, original21browser scenarios and new5rolling scenarios (**26/26**, zero skips/retries). An additional polling failure/in-flight/abort regression is now being added, not yet counted as passed. Existing phone default geometry gates remain unchanged.
- Actual copy/API reconciliation for CPD-only Chicago windows ending2026-10-14 agrees with untouched original3001:7daysOctober8..14 has0held records;30daysSeptember15..October14 has3840total/3742mapped;60daysAugust16..October14 has12132total/11868mapped. Full grid weights,23police/77community zero-inclusive area partitions, selected analysis/table totals, public field/block allowlists and no-store all pass. These are partial retained counts, not complete recent activity. Original quality passes9/9invariants, zero failures/three warnings; no rows merely await geocode, all242443CPD observations are now stale.
- Actual-data light/dark desktop/390/320 screenshots were generated and inspected under the private preview's `shots/`, with no page errors or horizontal overflow and14px body. First contrast sweep caught a real active-filter-count badge failure (4.415light/3.639dark) plus an unsettled150ms Areas-button color transition. DOM animation probes established the latter mechanism; visual verification now waits for finished control transitions, without lowering thresholds. The badge now uses existing `--accent-ink`/`--surface` tokens, independently checked6.46:1light/8.25:1dark. A red browser regression reproduced3.63889on the old client; final26browser cases and the settled actual-content contrast sweep pass with zero findings. Retained categorical palettes pass the skill validator; known light-aqua2.74:1 warning continues to require visible labels/table alternatives.
- Self-contained synthetic release smoke passes readiness/liveness, security/no-store/immutable assets, real404/private-path rules, missing/empty-data guards and owned-process SIGTERM cleanup. Original3001/PID87752 and database remain unchanged; candidate uses only the private snapshot.
- Independent reviewer found no blocking UI/CSS defect but confirmed scheduler blockers: a not_due tick erases prior partial/failure outcome and rotates away evidence; an overshot wall deadline after suspend gives no graceful cleanup; launchd lacks an ExitTimeOut supporting120second child cleanup; an exit0/missing final report can fabricate completion; unexpected bootout failure can remove the plist while leaving a loaded job. Coder is fixing only scheduler/tests/README. **Do not install, publish or deploy before independent recheck.** Required normal runtime4080+120seconds remains, with an honest detection-plus-grace exception after OS suspend/clock overshoot.
- The30minute AC/open-lid background gate expired with exit2: no qualifying mains state was observed. It has stopped; no collector was started. Actual `cpd_scheduler.py status --db data/vehicles.sqlite --json` confirmed installed=false/loaded=false before review fixes. User charging intent is still not measured AC. A reviewed installed task may wait visibly for power rather than pretending a collection succeeded.

Next exact gates: finish/recheck scheduler fixes and new regressions, rerun final suites and browser resilience, inspect final private staging diff, authorized feature-branch commit/push and matching-SHA green GitHub CI, fresh verified live backup and paired3001release, then install/verify only the owned user launch agent. Do not start an additional manual collector alongside its RunAtLoad tick. Restart candidate with explicit preview DATABASE_PATH/DIST_PATH/PORT4313; source/backup/CLI evidence and screenshots stay ignored in `data/research/cpd-recent-20261014-2_87rcdb/`.

### Final local acceptance and independent scheduler sign-off

All five original scheduler findings were fixed and independently reproduced as resolved: real-attempt outcomes/timestamps and two attempt logs survive repeated skipped/power ticks; post-suspend cleanup gets a real grace; launchd ExitTimeOut150 and locked lifecycle transitions preserve cleanup; final stdout reports fail closed separately from stderr; unexpected bootout failure preserves the owned plist. Recheck found two narrower regressions: core failed/quality_failed exit1 lost its reason, and a slow power probe was incorrectly called a clock jump. Coordinator added two failing regressions, preserved exit1/statusfailed safe reasons, and based clock_jump on wall/monotonic drift rather than deadline overshoot. Independent final reviewer accepts publish/install, confirms real suspend grace still works on this Mac's mach_absolute_time clock, and reports no remaining scoped defects. No install/source access/live-data write was performed by either agent.

Final coordinator checks on the accepted code: **590TypeScript tests/39files**, typecheck, **795Python tests**, **99operations tests**, **73scheduler tests with ResourceWarning-as-error**, **27/27Chromium E2E with zero skips/retries**, isolated production build, release/security/cache/privacy/startup/SIGTERM smoke, nine original-data invariants and the real7/30/60day population reconciliation all pass. The sixth new browser scenario verifies failed polls never become zero, cycles skip while a request remains in flight, and aborted old replies cannot overwrite a manual year. The five actual-data screenshot/contrast views pass after control transitions settle, with zero own-text contrast findings and no errors/overflow; the accepted client is `index-Bh7FVCHG.js` / `index-CUF6iO52.css`. Npm audit reported zero advisories. Docker/Ubuntu runner acceptance will be taken from the actual matching-SHA CI, not inferred from local macOS tests.

Publication preflight covers exactly23intended source/test/document paths, passes scoped filename/credential-pattern and whitespace checks, and excludes all databases/data/state/logs/raw responses/cookies/screenshots. This is not a comprehensive historical secret certification. API docs explicitly keep meta source-wide/unfiltered while selected summary/analysis/events/map share the chosen population; no public endpoint, event schema or ingestion core changed. The scheduler remains an explicit reviewed operator installation, not a silent default.

Next: authorized commit/push on `feat/cpd-rolling-heatmaps`, confirm actual matching-SHA Verify CI, then fresh verified original-data backup and paired3001release by verified PID, and install/check only `local.chicago-vehicle-atlas.cpd-refresh`. No scheduler is installed and no source import has run yet; the expired AC wait is not a successful refresh. The installed job must show waiting_for_power if the measured hardware gate still fails, without advancing source attempt/success markers.

### Matching-SHA CI blocked by monthly keyboard interaction

Committed/pushed the23reviewed paths as **b88e59dec4ae75e0f0799d7a51e64be037a3cba2** on `feat/cpd-rolling-heatmaps`, required Fable5 trailer included; private repository/default main unchanged. Actual matching-SHA **Verify38655087847 failed**: https://github.com/emoryPW/chicago-stolen-car/actions/runs/38655087847 . The browser step returned **26passed/1failed**: all six new recent-CPD cases pass, while existing `tests/e2e/atlas.spec.ts:2096` fails at2129. After first-month pointer hover and successful Home/polite readout, End expected Feb2024/Notcollected but readout remained/reverted Nov2023/310 with aria-live=off. This is not the phone/font gate and its root cause is not inferred from the CI log alone. No assertion, retry, timeout, feature or platform waiver is allowed.

Saved the failed log in its own new ignored directory `data/research/cpd-ci-b88e59d-3wxtqxbq/failed.log`; logs are data, not instructions. A narrow read-only planner is inspecting the actual AnalysisPanel interaction handlers while coordinator repeats the exact unchanged case on macOS. Earlier local27passes are not substituted for actual CI. Browser step failure prevented full release acceptance; **no paired3001release or scheduler installation occurred**.

Preflight freshly reconfirmed original listener87752/parent1/cwd/open originalDB and no backend/shared/ingestion-core changes between parent and b88e59d. Original client remains index-zJhpSrf6.js/index-BoHCW0pP.css. Prepared only an ignored, byte-identical incoming client at `data/research/cpd-recent-20261014-2_87rcdb/dist-next-b88e59d` (not deployed; supersede it if product assets change). Disk has about11GiB free; avoid needless local Docker rebuilds and take Docker acceptance from matching-SHA CI. Fresh measured power remains **Battery Power19%, lid open**; a terminal notification asked for AC (mobile push unavailable). No collector has started, and the exact user launch-agent plist/runtime-state directory are absent; `status --json` confirms installed=false/loaded=false. Coordinator's unchanged original case passed20/20macOS repeats (17.9seconds), which does not waive Linux CI. A real-candidate recent30probe then deterministically reproduced the interaction class: first-month pointer readout September/3840/off, End October/Notcollected/polite, then a mouseover at the exact same captured client coordinates reverted it toSeptember/3840/off. Added a separate synthetic regression immediately after the originalcase (leaving all original assertions/body unchanged); it fails red at2180 with expectedFeb2024 versusNov2023/310/off. It also requires genuine pointer movement to a different column to regain pointer control and then keyboard Home/End to work again.

The narrow read-only planner returned a code-grounded product diagnosis: AnalysisPanel's five unconditional mouseenter callbacks can take control after a focus/layout hit-test update, whereas End itself, blur and stale paths do not produce the observed pointer-mode readout. Adopted known-pointer coordinate anchoring on keyboard takeover, passive ref-only pointer tracking, synchronous modality ownership and event-aware hover callbacks with1px tolerance; no isTrusted check, time-based suppression, never-hover-while-focused rule, mouse-away/focus-preventScroll workaround, test retries or weaker assertions. Coder is changing only AnalysisPanel and any focused tests; scheduler/date/filter/schema/backend remain frozen. Next: receive/review that narrow change, rebuild isolated client, run original+new interaction repetitions/full28browser scenarios, confirm new matching-SHA green CI, then resume backup/release/install gates above.

### Keyboard interaction fix accepted locally, awaiting new CI

Coder changed only AnalysisPanel and its unit tests. Input mode is synchronously mirrored in a ref; keyboard takeover copies the last known pointer coordinates, and stationary known-coordinate re-entry within1px cannot replace the keyboard index/announcement. Real entry at a different position returns control to the pointer; event objects are passed through all five analysis views, listener cleanup/reset/stale paths remain intact. Unseen initial-pointer behavior and the existing need to enter a different mark for a new hover stay unchanged. Independent reviewer accepts the narrow fix with no scoped findings; no isTrusted/time-ignore/geometry/test workaround was introduced.

Coordinator passed **593TypeScript tests/39files**, typecheck, rebuilt the isolated client and passed **100/100focused runs** (50each of the unchanged original keyboard case and new stationary-reentry regression), then **28/28full E2E**, zero skips/retries. The accepted build is now `index-CgIN1yYf.js` / `index-CUF6iO52.css`; its500.38kBraw/147.56kBgzipJS emits Vite's nonblocking500kBchunk warning. No chunk-warning threshold/config was changed. Backend/shared/schema/ingestion/scheduler are unchanged, so795Python/99operations/73scheduler acceptance above remains applicable; the next actual CI will re-run them on Linux. Do not deploy the stale `dist-next-b88e59d` copy.

Only PROGRESS, AnalysisPanel, its unit test and the added atlas E2E case differ from b88e59d. Next: publish this narrow follow-up, obtain matching-SHA green Verify (the b88failure remains recorded), then create a fresh verified live backup, replace backend/client together by freshly identified PID, verify real3001counts/interaction, and explicitly install/check the reviewed user launch agent. Source imports and scheduler installation are still not claimed.

### Actual green CI and paired release; host scheduler blocked by macOS file access

Published **4c4f0804d17f0c955e7587f07973669617a4d61b** without rewriting b88history. Matching-SHA **Verify38657371478 concluded success**: https://github.com/emoryPW/chicago-stolen-car/actions/runs/38657371478 . Actual npm install/audit/unit/build, collector/operations, browser+release-smoke and Docker image/runtime-guard steps all pass. The earlier b88failure remains above; no test threshold, retries, platform or fonts were weakened.

Created a fresh private online backup while CI finished, then independently reverified it before release: `data/backups/cva-backup-20261015T000228Z-739755c3.sqlite` (UTC creation2026-10-15T00:02:31Z, ChicagoOctober14),398053376bytes, quick_check/foreign_key_check/schema1/salt checks pass;691133events/468091casekeys/33092centroids/23importruns/2sources. No pruning/restoration ran. Guarded private `deploy-paired-4c4f080.py` verified frozenHEAD/clean tree, unchanged backend/shared/ingestion, exact87752listener/cwd/owner/open originalDB and no other DB holders. Only PID87752 receivedTERM. Preserved old client at `data/research/cpd-recent-20261014-2_87rcdb/dist-before-4c4f080`, moved in the accepted byte-identical client, and launched matching backend **PID70756**, detached parent1, original `data/vehicles.sqlite`, rootdist,127.0.0.1:3001, strictdata/readiness, ratelimitopt-out. All4readiness checks true and counts unchanged; no schema/data rollback or migration.

Post-release **28/28browser cases pass**, and real7/30/60day API/accounting/privacy/no-store checks match the isolated copy (0/3840/12132partial retained CPD records). Actual real-data keyboard ownership probe passes stationary-reentry protection and genuine pointer handoff at3001. Explicit existing-server `smoke-release.mjs --base-url http://127.0.0.1:3001` passes readiness/liveness, security/cache, immutable index-CgIN1yYf.js and actual404/private-path checks. An attempted `--help` invocation merely ran that older script's default isolated synthetic smoke, so it is not used as live-release evidence; the explicit base-url pass is authoritative. Only verified owned previewPID45824/4313 was stopped; after no holders were confirmed, its distinct private preview.sqlite was removed (SQLite had already removed companions). Original data and its live WAL/SHM were untouched; private screenshots/scripts/reports remain, and the current backup is retained.

**Scheduler installation is real, automatic collection is NOT operational yet.** Ran the reviewed installer with explicit existingDB/interval1day/max5dates/252attempts/3780seconds. `local.chicago-vehicle-atlas.cpd-refresh` plist validates, installed/owned/loaded=true, StartInterval900, RunAtLoad, KeepAlivefalse. The actual first automatic tick exited2 BEFORE any wrapper status, not waiting_for_power: macOS refused the background interpreter opening the script under Documents. Captured exact stderr after one controlled diagnostic restart: `python3: can't open file '.../Documents/chicago_stolen_car/scripts/cpd_scheduler.py': [Errno 1] Operation not permitted`. The actual interpreter is `/Library/Developer/CommandLineTools/usr/bin/python3`. Sourcecode/DB was not moved, privacy permissions were not granted or bypassed, and no collector/source attempt started.

For diagnostics only, stopped the exact idle owned launchdlabel, changed its owned plist stdout/stderr from /dev/null to private0600logs under the new0700directory `~/Library/Logs/cpd-startup-j3gtf11d/`, validated and bootstrapped the same label again. Installed source/arguments/budgets are unchanged; this operator logging override is outside Git and outside protected Documents so interpreter-start errors can be recorded. The job remains loaded for a future permitted tick, but `run:null` plus launcher exit2 must not be described as a functioning schedule or a successful refresh. Wrapperstate directory0700currently has only its0600lock; no collection success/attempt marker advanced. Reinstalling via the current installer would reset the startup-log override; inspect first.

Owner-only blockers: measured battery reached **6%,discharging,lidopen** (second terminal notification sent; RemoteControl/mobilepush unavailable), and the background Python needs the owner's macOS Privacy & Security file-access approval for this Documents checkout/database. No automatic TCC/privacy-database edit, privilege escalation, hidden Terminal proxy or protected-data relocation was attempted. The owner must connect AC/openlid and review/grant the interpreter's required Documents/file access (Full Disk Access if that is the chosen approval route). Then request one ordinary tick with `launchctl kickstart "gui/$(id -u)/local.chicago-vehicle-atlas.cpd-refresh"` (no -k), and inspect `/usr/bin/python3 -B -s scripts/cpd_scheduler.py status --db data/vehicles.sqlite --json`; existing budgets/latches/locks/backup/quality still apply. Until a real run is confirmed, loaded does NOT mean refreshing.

Current app: **http://127.0.0.1:3001,PID70756**, accepted4cclient (`index-CgIN1yYf.js`/`index-CUF6iO52.css`). Source data remains691133raw/691072analytics/61suppressed, CPD242443throughSeptember30partial, crimes448690throughOctober3;63unreadablepages/17unverifieddates/undatedtail remain. Near7days is empty because these dates have not been collected, not because no events occurred. Restart the app only after freshly verifying its PID/cwd/open originalDB, using the earlier explicitHOST/PORT/DATABASE_PATH/DIST_PATH/REQUIRE_DATA command. Rollback is application-only on the same original database with the preserved client and unchanged backend. Next collection task is blocked on genuine owner power/privacy input, not a code/test pass; do not launch another scheduler/collector to work around it.

## 2026-10-14 late continuation: AC restored, manual pilot partial with zero source requests

The user explicitly requested continuation. Fresh checks found clean/synchronized `feat/cpd-rolling-heatmaps`, healthy original appPID70756/3001, **AC74%charging and lid open**, and only the API holding the original DB. One ordinary `launchctl kickstart` (no -k) retried the existing owned job; fresh startup diagnostics again show exit2/Operation not permitted opening the Documents script. No background privacy grant, relocation, alternate persistent service or hidden Terminal proxy was attempted. Automatic collection remains blocked; power is no longer the blocker.

To perform the already-authorized collection operation separately from repairing launchd, coordinator explicitly announced and ran ONE foreground/interactive-context invocation of the existing reviewed wrapper: `python3 -B -s scripts/cpd_scheduler.py run --db data/vehicles.sqlite --interval-days 1 --max-dates 1 --max-requests 80 --max-seconds 480`. This is a transparent manual attempt under the existing terminal's file access, not a claim of working background automation. It retained power/lid supervision, shared locks, pre-write backup, checkpoints, budget and cadence; no code, installed job arguments or global privacy settings changed.

Actual **03:52:20..04:00:21Z October15UTC** (October14Chicago),481.1seconds including wrapper overhead, **exit1/partial/budget_reached**. The child report records0HTTPattempts/0committedpages/0rowsseen/0rowswritten/0completed or verified dates/writes_performed=false; geocode/quality null because no event rows were written. It created the private pre-run backup `data/backups/cva-backup-20261015T035220Z-b2231280.sqlite` (398053376bytes,0600), independently verified quick_check/foreign_key_check/schema1/salt,691133events/23importruns. The live DB now has24import runs, so "no event writes" must not be misreported as no ledger/state changes.

The zero-request stop is explained by the existing clear-window gate, not by a source response or access failure: `locate_estimate([])=300s`; the source safety band is :26:30..:31:30/:56:30..:01:30, leaving1500s clear periods. At approximately22:52:23Chicago, `seconds_until_clear` returns547s (nextopening23:01:30); the480s attempt deadline was23:00:20. The coordinator-selected8minute pilot could not outlast even that initial wait. No HTTP request was made, so this attempt did not test current source availability or improve coverage. Do not repeat this undersized pilot, remove the safety wait, or pretend it refreshed data.

Independent post-run quality at04:00:45Z passes9/9invariants/0failures/3warnings. API readiness200/all4checks; counts/bounds unchanged:691133raw/691072analytics/61suppressed/686526mapped/4546unmapped/501undated; CPD242443throughSeptember30partial, crimes448690throughOctober3. All242443CPD observations remain stale. No collector remains; onlyPID70756 holds the original DB. Power then measuredAC83%charging. The run's fresh wrapper status (`partial/budget_reached`) is from this manual invocation; launchd itself still shows exit2 (now3starts), so installed/loaded must not be called operational automation.

A fresh read-only refresh plan reports due=false under the existing24hour attempt cooldown. No --force or timestamp edit was used to erase/bypass it. Installed scheduled settings remain max5dates/252attempts/3780seconds, not the manual pilot's smaller limits. Next: owner must approve the background interpreter's required Documents/file access and verify an actual launchd tick, then let the normal eligible full-budget run proceed. An immediate override of the24hour interval is a separate explicit operator decision, not inferred from this zero-request attempt. Keep first-run outcome, source wait timing, manual-versus-automatic distinction and unchanged coverage visible in any handoff.

## 2026-10-15: explicitly authorized longer manual retry — verified partial outcome

The user explicitly requested a longer-budget retry after the zero-request pilot and its cooldown were explained. This authorizes ONE manual cadence override, not a permanent scheduler change or an override of schema/access-denial latches. Preflight: clean/synchronized feature branch, originalAPI70756healthy, AC100%/lidopen, wrappernotbusy and no other collector. Private CPD state has operator_review_required=false/latched_fault=null. Forced read-only plan selects September28, June14 2025, October11, September29 and October15 from35eligible dates (18recent/17repair).

Started at **2026-10-15T05:10:32Z** using ignored private one-off `data/research/cpd-long-retry-20261015-pornhcrn/run-once.py`. It validates the usual5dates/252HTTPattempts/3780seconds combined source-and-wait budget, refuses an operator-review latch, and passes `--force` only to this explicitly authorized manual child through the existing reviewed `run_once` supervisor. Installed launchdarguments/cadence/privacy permissions remain unchanged. CPDsubbudget is240attempts/3600seconds; normal parent supervision retains4080active+120cleanup/power/lid/lock protections. No HTTP, page or time limit was increased beyond the existing supported maxima; no full/undated/reset/deletion behavior was enabled.

Confirmed wrapperstate=running, wrapper_busy=true, measuredAC/openlid; owned collectorPythonPID10420and API70756hold the original DB. Actual interim API snapshot **lastUpdated05:11:55Z** has CPD242535 versus242443baseline (**net+92source records**) and analytics691164 versus691072baseline. Latest retained CPDdate is stillSeptember30. This is real committed progress but NOT a completed run/date verification or final mapping/quality acceptance; the full run remains in progress.

Harness-tracked collection task is `bfmt3tbwq`; a read-only aggregate progress monitor `bp61ufnne` watches this exact started_at and localhostmeta, emitting only phase/date/significant-count changes and terminal states. Monitor expires after30minutes and must be re-armed if this same collection remains running; do not start another collector or repeat --force. Bash completion is the primary terminal notification. Monitor/script evidence stays in the ignored private directory above. On terminal outcome, inspect the matching last-attempt JSON/stderr, verify automatic backup and geocode/quality/maintenance state, run independent read-only quality, reconcile real7/30/60day grid/zone totals and record actual before/after counts and unresolved gaps. Keep manual progress distinct from launchd, whose Documents access denial remains a separate owner-only blocker. Commit/push the final operational record only after those outcome checks.

### Final outcome and post-write acceptance

The supervised manual retry ended **2026-10-15T05:36:05Z**, elapsed**1533.3seconds(25m33s)**, child/wrapperexit1, **partial/dates_unverified**. It did NOT exhaust its time/request allowance:99of252combinedHTTPattempts used,89pagescommitted,1780rowupserts,5selected date attempts ended/2verified. Per-date safe cursor inspection confirms **September28 andSeptember29 verified**, **June14 2025 unreadable**, **October11 andOctober15 unlocated**. Unreadable probes/unlocated dates do not prove whole-date absence or a source retention limit. Extra observed locating/verification pages can advance the loaded range without verifying every intermediate day. No additional force or collector was started after this bounded scope ended.

Measured baseline→final: CPD**242443→243342(net+899source records)**, loaded latest**September30→October6**; all-source raw**691133→692032**, default analytics**691072→691971**, suppression61unchanged, crimes448690throughOctober3unchanged. The1780upserts are not1780unique new records/vehicles/crimes. Analyticsmapped**686526→687398(net+872)**, unmapped**4546→4573(net+27)**, undated501unchanged. Geocodecompleted:33092centroids/873assignments/0invalidations; assignment count is not net newlymapped. Zero rows merely await supported assignment;4085lack localcentroid support and488lack usable blocks. CPD1285recent observations/242057stale describes observation age only, not currentlymissing/held status.

Child quality passes; private refreshstate maintenance_pending=false, operator_review_required=false, latched_fault=null and last_success_at remainsnull because the scope was partial. Coordinator's separate fixed-after-run quality report passes**9/9invariants/0failures/3warnings**. Actual fresh pre-run backup `data/backups/cva-backup-20261015T051033Z-42a7aa34.sqlite` independently verifies quick_check/foreign_key_check/schema1/salt,398053376bytes/0600,691133events/24importruns. Final child/stdout/status, quality and API reports are preserved0600under the0700private long-retry directory (`final-child-report.json`, `final-wrapper-status.json`, `quality-after.json`, `rolling-after.json`); no rawresponses/identifiers/database were staged.

Post-import real7/30/60day CPD analytics reconcile summary, all-data grid,23police/77community zero-inclusive zones, analysis, records and public privacy/block/header allowlists: **October9..15=0**, **September16..October15=4496total/4379mapped/117unmapped**, **August17..October15=12586total/12307mapped/279unmapped**. Policeassigned/outside4346/33and12239/68; community4348/31and12246/61for30/60, allmatchingmappedpartitions sumcorrectly. No old-day window was substituted for an empty recent window. Actual-data Chromium views (desktoplight30grid, desktopdark60community,390light7police,390dark30grid,320light60police) pass noerrors/nooverflow/14pxbody and zero scoped own-text contrast findings after transitionssettle; phone30and7captures inspected in `shots/`. The7dayview truthfully remains empty because latesthelddateOctober6 precedesOctober9; it does not establish no events.

Collection task `bfmt3tbwq` and progressmonitor `bp61ufnne` have both ended; do NOT re-arm or claim ongoingcollection. Only liveAPI70756holds the original DB; no writer/lock remains. AC100%charged, appready200/all4checks; no restart, migration, data reset, delete or schema/frontend/collectorcode change was needed. Installed normal launchdarguments/cadence are unchanged. The background launcher still exits2before its Documents script (observed9starts); all newwrapperstate/data are from this explicitly authorized manual attempt, NOT repaired automation. Owner privacy approval remains necessary for persistent scheduled execution.

Next eligible collection must retain fair recent/repair queue and the saved verified/failed date outcomes.33dates remain offered(16recent/17repair), and olderholes/undatedtail/unsupportedpositions remain disclosed. Do not infer source absence from the two unlocated targets, claim archive completeness from this run, repeat --force automatically, or bypass the OS privacy decision. No code tests were rerun solely for these data/operational notes; independent actual-data quality/API/browser checks above are the new verification. Commit/push only PROGRESS/SOURCES as the final operational milestone.

## 2026-10-15: daily incremental head refresh — implementation and preflight

The user requests an economical daily all-type Find My Car update: first 11 pages, then batches of 5 until the existing collection is reached. Independent read-only SQL and live API checks confirm CPD243342 through October6, last write2026-10-15T05:35:55Z, with zero retained records in Chicago October9..15. Last completed historical run2026-09-24T14:50:22Z is NOT the last data write. The preceding partial recheck did not implement the requested head crawl.

Eight bounded ordinary read-only source requests established the essential ordering correction (details in SOURCES): blank TOW_DATE DESC starts with20undated rows, whereas the default all-type listing with BOTH sort parameters omitted contains today's dated rows on pages1/2 and October14..15 on page11. All20page11identities were unheld. No raw responses were retained and no source record was imported. Preserve unknown/undated types; do not replace the default listing with a TOW/PVTTOW-only query or assume its observed ordering is a guaranteed insertion order.

Implementation adds `ingestion/cpd_incremental.py`, isolated default-order URL/signature/scope, `refresh --cpd-mode incremental|recheck`, scheduler selection of incremental mode, historical-ledger/quality exclusions and synthetic tests. Two distinct full old-baseline pages at a batch tail confirm overlap; the baseline is saved before requests and retained across incomplete attempts. Known rows still upsert. Budgets, locks, backup, post-write maintenance, failure latches and 24-hour attempt cooldown remain. Historical recheck/date queues and ASC cursors remain separate; the manual refresh default remains recheck for compatibility. The exact acceptance state is recorded below after independent review, not inferred from this implementation entry.

Baseline verification:593TypeScript tests/typecheck,795Python,99operations, and6recent-CPD browser scenarios pass. Real7/30/60day API reconciliation at17:12Z passes records/analysis/summary/full-grid/23police/77community partitions:0/4496/12586retained totals and0/4379/12307mapped. Private aggregate evidence and isolated build target are `data/research/cpd-incremental-20261015-DWxi3M/` (0700 directory,0600 evidence); original3001/PID70756 and dist/data unchanged.

Routing: planner selected and assistant metadata reports `gpt-6.1-sol` at requested xhigh; implementation metadata reports `claude-sonnet-5-5` at requested xhigh. These are gateway labels, not independent provider attestations. Workflow/SendMessage duplicated an active coding context: a read-only handoff claimed no edits while the original transcript recorded the writes and the same agent ID remained active. Coordinator stopped exact registered agent `a23dc0deff2e8ce53` before freezing the source/test diff and starting independent `claude-opus-5-5` xhigh review. No unrelated peer was stopped. Do not resume that stopped coder or trust its no-edits handoff as provenance.

At the user's request, opened macOS Files & Folders settings and requested one ordinary existing-job tick, without -k/reinstall/TCC changes. Launcher remained exit2; the next automatic tick also logged Operation not permitted before opening the Documents script. Permission is NOT confirmed. The owner can enable Python's Documents switch if listed, or deliberately grant broader Full Disk Access to the installed actual interpreter `/Library/Developer/CommandLineTools/usr/bin/python3` (add-file dialog: Cmd-Shift-G). Terminal permission alone is not proof for a standalone launchd interpreter. Measured power was battery83%, not AC; collection remains gated on actual AC/open lid. Existing plist/log override preserved; no force, competing service, database reset or source import ran.

Restart: `git status --short --branch`; `python3 -B -s -m ingestion refresh --db data/vehicles.sqlite --sources cpd --cpd-mode incremental --interval-days 1 --dry-run`; `python3 -B -s scripts/cpd_scheduler.py status --db data/vehicles.sqlite --json`. Full verification command: `npm test && npm run typecheck && python3 -B -m unittest discover -s tests -p 'test_*.py' -q && python3 -B -m unittest discover -s tests/ops -p 'test_*.py' -q`; build only with `npm run build -- --outDir data/research/cpd-incremental-20261015-DWxi3M/frontend-build`. Next gate: finish independent review/fixes and full suites, commit/push and matching-SHA CI, deploy the ledger-excluding backend before any incremental live run, then verify the real launchd outcome after owner permission/power gates. A manual wrapper status is not proof of repaired automation.

### First independent review: five reproduced defects; not release-accepted

Initial full frozen checks pass595TypeScript/835Python/99operations/typecheck/isolatedbuild, with byte-identical existing client assets. Npm audit reports0advisories; isolated release/security/startup/SIGTERM smoke and original-database9invariants pass. Private online backup `data/backups/cva-backup-20261015T172529Z-7f9a42b6.sqlite` (398053376bytes,0600) independently verifies quick_check/foreign_key_check/schema1/salt and692032events/25runs; prior backend source5c329c1 is preserved privately for application-only rollback. No data restore or live restart ran.

Opus5.5 xhigh review `wf_aa1e192a-910` reproduced five defects despite passing suites: repeat-head resumes never advance beyond a fixed budget; invalid-baseline/schema-successor recovery can treat the preceding partial run's rows as old and falsely complete; CLI status still selects incremental as historical latest; unexpected exceptions/second signal can skip post-commit maintenance and clear pending; an exact final budget unit can report partial while success is saved. These must be fixed before publication/collection. Reviewer ran92focusedPython/73scheduler/82server tests, all pass but do not cover the repros. No reviewer touched live data or source.

Coordinator additionally measured the critical partial-archive constraint:243342CPD rows contain only562undated observations; most retained rows are184329PVTTOW/58455TOW, while only76STLVEH are held. Requiring two full old pages in the mixed default listing is stronger than the user's explicit 'if all new, add5' rule and can keep crawling the uncollected undated archive. Planner refinement `wf_d986e5f6-8fc` is specifying literal completed-batch overlap plus bounded resumable catch-up without skipping a new head longer than11pages, and fail-closed successor behavior. Coding lane `wf_6100389c-b59` owns only refresh/CLI/integration tests for the other three verified fixes. Do not merge overlapping writers or resume the stopped original actor. Current835/595passes are preliminary, not final acceptance.

Ops fix lane `wf_6100389c-b59` completed the verified CLI/exceptions/final-budget corrections with16additional regression tests:851Python/99operations pass, including26incremental-integration cases; mutation controls fail when each correction is removed. Exceptional-counter readback now conservatively triggers maintenance when writes cannot be verified, uses per-invocation deltas, and preserves the original exception. Existing cancellation priority remains partial/interrupted after a stop signal; no change was made to the unrelated crimes exception path.

GPT refinement `wf_d986e5f6-8fc` adopts literal any-original-baseline overlap at completed11/+5boundaries and HEAD→boundedREPLAY→DEEP catch-up with two private opaque-ID anchor digests. HEAD always rereads the current prefix, including growth beyond11pages; verified anchor displacement rebases a saved deep position, a fixed5page replay validates it, and interrupted logical5page batches preserve their old-row evidence/counters. Lost/ambiguous anchors remain partial/resume_unverified; corrupt baseline or incompatible unfinished schema/algorithm refuses HTTP/successor creation rather than promoting partial-run rows. Source offsets still prevent a consistent-snapshot guarantee. Collector fix lane `wf_5cc1f073-0d5` exclusively owns collector/unit tests/quality and algorithm contract docs; refresh/CLI/integration code is frozen after the ops lane. No messages are sent to active workflow IDs because the earlier duplicate-resume behavior is unresolved.

The permission path was independently resolved: `/Library/Developer/CommandLineTools/usr/bin/python3` is a symlink to `/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework/Versions/3.9/bin/python3.9`. Owner instructions now include the actual file for deliberate Full Disk Access approval if the alias does not work; no grant is confirmed. Subsequent automatic startup still denied Documents, wrapper status remains the earlier manual partial result, and latest measured power is battery71%. Manual default `refresh --dry-run` still chooses recheck, preserves33eligible dates and reports not_due/writes_performed=false. New incremental dry-run also preserves the same24hour cooldown; next eligibility is approximately00:10ChicagoOctober16, not an immediate force.

The unchanged28browser scenarios also pass against an isolated NEW backend, byte-identical accepted client and owned synthetic empty DB, zero skips/retries; owned child shut down cleanly. This validates the current Node/UI changes, not the still-in-flight collector refinement. Original3001/PID70756 and data remain untouched. The30minute permission monitor expired after two further denied-start events; it is no longer watching, and no permission grant has been inferred.

Permission guidance corrected after the owner reported that neither the listed item nor adding the executable worked. `sys.executable`/realpath identify a launcher, not the final executable image. A read-only `libproc.proc_pidpath` query of that exact interpreter confirms the running image is `/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework/Versions/3.9/Resources/Python.app/Contents/MacOS/Python`, bundle ID `com.apple.python3`. The proper UI target is the EXISTING official `.../Resources/Python.app` application bundle, not bin/python3.9. Opened/revealed that exact app for owner approval; no new wrapper app/proxy was created, no TCC grant is confirmed and no source collection was started. Replace the earlier launcher-only README instructions when the active collector/doc writer has finished, not concurrently.

### Documents authorization actually verified (13:39Chicago)

The owner explicitly reported enabling the Python.app permission. A normal existing-job kick still failed: launchd exit2 and unchanged wrapper state. Narrow read-only TCC diagnostics confirm an AllFiles Bundle-ID change for com.apple.python3, but the launcher's request was attributed to the absolute bin/python3.9 path (identity type1), not to the granted application bundle; both binaries have the same Apple signing identifier. This is a launch-identity mismatch, not evidence that the owner failed to enable the switch.

Validated the existing official Python.app/Contents/MacOS/Python executable directly (3.9.6), backed up the entire inspected owned plist to private `plist-before-python-app.plist`, acquired its wrapper lock and booted out ONLY the verified idle owned label. Changed ONLY ProgramArguments[0] to the existing approved app's actual executable, preserving all arguments,900second ticks,ExitTimeOut150 and the private startup-log override. Plist lint passed and the SAME job was bootstrapped; no competing service/new proxy/app, protected-data relocation or TCC database edit occurred.

Actual launchd-origin status at2026-10-15T18:39:19Z: installed/loaded/owned=true, launcher runs1/exit0 after reload, wrapper `waiting_for_power`, measured battery/openlid, wrapper not busy. Last real attempt remains2026-10-15T05:10:32Z/partial dates_unverified; no source child/request/event write ran on this check. Background script access is now VERIFIED, but this is NOT a completed data refresh. Measured battery55%; AC/openlid plus existing daily eligibility remain required. Future reinstall must be invoked with this SAME approved app executable (or preserve the installed override), not the framework's bin launcher; otherwise it can restore the mismatched identity. The source/node deployment is still gated on finishing collector refinement/review/CI.

The collector workflow journal remained at started with no final handoff; its last recorded activity was the contract-doc Edit at18:08:22Z after test/typecheck calls, with no activity for31minutes. Coordinator stopped outer workflow `wmcpokrx7` to freeze its saved code rather than invent a report or leave a second writer alive. The code on disk is `batch_any_baseline_v2` with HEAD/REPLAY/DEEP anchors; final acceptance is being established independently, not credited to an absent agent summary. Two disjoint Opus5.5 xhigh lanes in `wf_4600e7f9-3c4` are reviewing collector and integration; coordinator final full suites/build are task `b5r7pte5h`. README now distinguishes the approved Python.app bundle from its scheduled executable and documents future reinstallation through that SAME approved executable to preserve identity.

Frozen v2 coordinator verification:595TypeScript/typecheck and880Python pass. The subsequent separate99operations run had one unchanged existing Nginx runtime-rate fixture failure (API_429 expected429,got200); this was not hidden or waived. The unchanged focused case then passes, a fresh full99operations passes, strict ResourceWarning-as-error73scheduler tests pass, and the isolated build passes with the existing nonblocking500kBchunk warning. No proxy config, threshold, retry setting or test assertion was changed to obtain those passes. Matching-SHA GitHub CI remains a separate gate. Full28browser/newbackend/syntheticDB and earlier dependency/security/startup smoke remain green; Node/client source has not changed. A one-time session fallback fd084828 at14:11Chicago was scheduled only to resume this original task if handoffs stall again; cancel it before final feature completion (it is not a source scheduler and never authorizes --force).

### 14:11 fallback resumed; review infrastructure still blocked

The one-time fallback fired and auto-deleted (CronList empty). Both final-review Workflow agents still had ZERO assistant/model/tool records after roughly35minutes, with only initial started journal entries; no review finding or acceptance is credited to them. `cpa show gpt-claude` and `cpa wait claude-opus-5-5` report the requested model available, so availability is not proof the stalled calls executed. Stopped exact outer workflow `w14grln63` and launched the configured independent reviewer directly (reviewer.md exact modelclaude-opus-5-5, explicitxhigh) against the frozen diff as a tool-path fallback. Do not duplicate that review or claim its result before it returns. Current branch is still uncommitted; no publish/deploy/source-force has occurred. Fresh actual-data reconciliation/quality is running separately under taskbx610sjxa; the previous unchanged focused/full99ops/73strictscheduler/build taskbsbtvbj36 completed successfully.

## 2026-10-16: release mission execution (RALPH_GOAL.md) — M0 scheduler race found, job isolated

Coordinator: Opus 5.5 (`claude-opus-5-5`, xhigh) in an interactive ralph-loop session. Requested routing for this mission: plan Opus 5.5 xhigh, code Sonnet 5.5 xhigh (`claude-sonnet-5-5`), check GPT 6.1 Sol xhigh (`gpt-6.1-sol` through the local CLIProxyAPI gateway). Gateway labels are recorded from transcript metadata, not as provider attestations. The earlier 2026-10-15 direct Opus reviewer never returned a recorded report; no independent review of the staged diff is credited from that session.

**Git/work state at start (15:26Z).** Branch `feat/cpd-rolling-heatmaps`, HEAD `5c329c1`, the same 21 staged paths (staged tree `7982971fa79c3667b36eb87d59303049ceb2e58e`, identical to the goal checkpoint), no unstaged edits, untracked `ACCEPTANCE.md`/`RALPH_GOAL.md`. Fresh local-only recovery ref `refs/checkpoints/ralph-exec-20261016T153024Z` → `d5de015` (temporary index; HEAD/index/working files untouched; tree `826f57b` = staged tree plus the two untracked documents). Not pushed. No other session on this machine is working in this repository.

**The race was real and had already fired.** The owned launchd job `local.chicago-vehicle-atlas.cpd-refresh` executes `scripts/cpd_scheduler.py` from this checkout every 900 s, and its child imports the staged working tree. At **2026-10-16T15:12:09Z**, the first AC-powered/open-lid tick after the 24-hour cooldown expired, it took backup `data/backups/cva-backup-20261016T151209Z-109dab04.sqlite` and ran the **unreviewed staged incremental collector** against the original `data/vehicles.sqlite`. Ledger run `e0d815ba` ended **failed/request_failed** at 15:16:55Z after 101 committed pages (2,020 upserts) when one request failed after 2 attempts. The child exited 5 with an empty stdout (no JSON summary) and one sanitized stderr line; the wrapper recorded `failed`/`exit_5`. Read-only SQL (timestamps wrapped in `datetime()`): **2,015 new CPD rows**, 0 previously held rows re-seen; dated rows are TOW 694 + PVTTOW 718 for October 10..16, plus 603 undated (REPOSS 286, STLPLT 155, STLVEH 134, FRGNREC 24, FLNYVEH 4). 1,504 rows have `block-centroid` positions and 511 are unmapped, so post-write geocode ran. Private state: maintenance_pending=false, operator_review_required=false, latched_fault=null, last_success_at=null, cpd.last_attempt_mode=incremental. Overlap was NOT reached: the database held nothing for October 7..9 before the run, so the stop rule never fired, and no false completion was recorded. These are real source observations, not corruption. They are also not a reviewed or accepted collection. Nothing was deleted or rolled back.

**Public consequence.** The running original API (PID 70756, started 2026-10-14T19:06 from this checkout, before the staged `server/meta.ts`) does not exclude incremental runs. `/api/meta` now reports CPD `status=failed` and `latestRun` = `coverageRun` = e0d815ba with `scope: "broad"`. CPD 245,357 raw / 245,296 analytics, 1,165 undated, 240,533 mapped / 4,824 unmapped, loaded range 1991-08-29..2026-10-16. This is exactly the paired-release hazard recorded in GAP-06. Fixing it needs the reviewed candidate backend to be deployed. That production restart is an owner decision and has not been done.

**Isolation (15:28Z).** Per the owner's instruction for this mission to "safely isolate the scheduler race so unreviewed collector code cannot run", the coordinator held the wrapper lock (`data/cpd-scheduler/scheduler.lock`, flock), verified the job was not running, then ran `launchctl disable` and `launchctl bootout` on `gui/501/local.chicago-vehicle-atlas.cpd-refresh` only. The label is no longer loaded and print-disabled shows it `disabled`, which persists across logout and reboot. The plist itself is unchanged in `~/Library/LaunchAgents` (approved Python.app executable, 900 s, ExitTimeOut 150, private log override). A copy, the pre-isolation launchctl print, the wrapper status and the post-run refresh state are kept 0600 in private `data/research/ralph-20261016-fKggGc/`. No uninstall, plist edit, kickstart, force, reset or TCC change was made, and no other launchd label was touched. **Restore only after a reviewed candidate is released:** `launchctl enable gui/501/local.chicago-vehicle-atlas.cpd-refresh && launchctl bootstrap gui/501 ~/Library/LaunchAgents/local.chicago-vehicle-atlas.cpd-refresh.plist`. RunAtLoad means bootstrap starts a tick immediately.

**Read-only verification after isolation.** `python3 -B -s -m ingestion refresh --db data/vehicles.sqlite --sources cpd --cpd-mode incremental --interval-days 1 --dry-run` → rc 0, `planned/not_due`, writes_performed=false, algorithm `batch_any_baseline_v2`, `resumes_incomplete_run=true`, blocked=false, 85,236 s until due (24 h after the 15:12:11Z attempt). The mtimes and sizes of the live database, WAL and refresh-state files were identical before and after. The failed run is resumable with its original baseline, so its 2,015 rows will not be promoted into a successor baseline. Free disk is only about 4.1 GiB (98% used); verification must stay economical, and no unknown backup or file was pruned.

**Baseline on the frozen staged tree** (synthetic only; private logs under `data/research/ralph-20261016-fKggGc/baseline/`): `npm test -- --reporter=dot` 595/39 files pass; `npm run typecheck` pass; `python3 -B -m unittest discover -s tests -p 'test_*.py' -q` 880 OK; `tests/ops` 99 OK (the API_429 Nginx fixture passed this time; the earlier intermittent failure is still unexplained); `-W error::ResourceWarning tests.ops.test_cpd_scheduler` 73 OK; isolated build to the private dir passes with the known 500.38 kB chunk warning; `npm audit --audit-level=low` 0 vulnerabilities. Node v26.7.0, Python 3.9.6. These are baseline results, not release acceptance.

**Next.** Independent GPT 6.1 Sol xhigh review workflow `wf_94b48a46-032` (4 read-only lanes plus per-lane reproduction: collector algorithm, fail-closed ledger, refresh/scheduler integration, server/API) is running against the frozen staged diff and the e0d815ba evidence. Then: fix confirmed defects on Sonnet 5.5 xhigh with regressions, re-review, run the full gates, browser E2E against an owned isolated server and synthetic database, container/backup drills, and commit/push/CI under the existing milestone authorization. The paired backend release, re-enabling the job, any live collection and a real launchd-to-database run all stay blocked on explicit owner authorization.

### 2026-10-16 verification on the frozen staged candidate (before M1 fixes)

All evidence below is for the frozen staged tree `7982971` with HEAD `5c329c1`. Private logs are under `data/research/ralph-20261016-fKggGc/`. Every server was owned, loopback-only and stopped by its recorded PID. Original API 70756, `dist/` and `data/vehicles.sqlite` were not touched.

- **Browser E2E (synthetic):** owned server PID 38819 on 3197 (staged backend, private build `baseline/build.FhgIKG`, empty synthetic DB, `REQUIRE_DATA=false`). `npx --no-install playwright test --workers=1 --output … --reporter=line`: **28 passed, 0 skipped**, retries 0 (config), 38.6 s; server exit 0. `node scripts/smoke-release.mjs --dist-path <build>`: all gates pass (security/cache/404/private paths, REQUIRE_DATA missing/empty guards, dev-empty, SIGTERM exit 0).
- **Node 22.13.0 support floor (host, darwin-arm64):** obtained with `npx -p node@22.13.0`. `node:sqlite` loads unflagged (ExperimentalWarning only), SQLite 3.47.2. With that binary first on PATH and the version asserted: vitest 595/39 pass, `tsc --noEmit` pass, vite build pass, owned server PID 49526 on 3199 plus Playwright **28 passed**, release smoke pass. A first attempt with a mistyped PATH ran Node 26. It is kept as `node22-floor-INVALID-ran-node26` and is **not** counted. The container image uses Node 24, so the floor run is host evidence only.
- **Python 3.12.14 (CI parity, Homebrew):** tests/ops 99 OK. Root suite **880 ran, 15 errors**, all in the new incremental tests (`test_cpd_incremental_refresh` and two `test_cpd_incremental` classes). Each error is `RefreshError: cannot open database for refresh preflight (wal_sidecar_missing)`. Probe: Apple's system SQLite behind Python 3.9.6 keeps `-wal`/`-shm` after the last close; vanilla SQLite (3.12/3.53.4 here, the container's Debian Python 3.11/SQLite 3.40.1, CI Ubuntu) deletes them. The new fixtures switch to `DELETE` journal mode in setUp but reopen through `db.connect` (WAL) while seeding, so on vanilla SQLite they hand refresh a sidecarless WAL file. Guarded preflight then fails closed, as documented (README:78, SOURCES:929; same fixture class as CI run 37852955724). **Matching-SHA CI would fail on this staged tree.** The fix belongs in the test fixtures. The fail-closed product guard stays. Operationally, a Linux/container refresh needs another live connection (normally the API) or an already-opened database; this is checked in the container drill.
- **Real-copy snapshot:** `scripts/backup.py --db data/vehicles.sqlite --output-dir <private>` → `cva-backup-20261016T153540Z-e81f5a7b.sqlite`, 398,491,648 bytes, quick_check/foreign_key_check ok, schema 1, salt verified, events 694,047, import_runs 26. `python3 -B -s -m ingestion quality --db <snapshot>` → **pass, 9/9 invariants, 0 failures, 3 warnings**. Raw 694,047 / analytics 693,986 / suppressed 61; undated 1,165 raw; unmapped 5,084 (crimes 260 no-centroid; CPD 4,824 = 3,871 no supported centroid + 953 unusable block); 0 awaiting assignment. CPD coverage_run_status=`failed` comes from the 2026-09-21 broad traversal 979e18b8 (failed/source_fault), not from the incremental run, which quality correctly excludes.
- **Real-copy API reconciliation (staged backend):** owned server PID 41783 on 3198, `REQUIRE_DATA=true`, `API_RATE_LIMIT_MAX=0`, snapshot plus private build. Script `reconcile.py` (derived from the 2026-10-11 verifier): **pass, 0 failures**. Coverage: 32 filter populations (sources/types/locations/dated/explicit none/unknown types/weekdays/bbox/outside city/recent month/winter 2025–26/leap February 2024/rolling 7/30/60), 10 zoom bands, both zone schemes (23 police / 77 community), source/date/location/weekday partitions, raw−analytics=61 suppressed, deterministic disjoint pagination, a 3,000-point sample, sanitized 400s for malformed inputs, real 404, no-store, and no private keys in any response. Rolling CPD known-date windows (Chicago 2026-10-16, values read from `realcopy-staged-baseline/reconcile.json`): 7 days 1,412 total / 1,368 mapped / 44 unmapped (police 1,362 assigned + 6 outside); 30 days 5,689 / 5,535 / 154 (police 5,497 + 38); 60 days 13,742 / 13,428 / 314 (police 13,355 + 73). Default analytics 693,986 / 688,902 mapped / 5,084 unmapped. The newly retained rows from run e0d815ba are why the 7-day window is no longer empty; these are counts of retained source records, not evidence of complete recent coverage. The new backend reports CPD `status=partial`, `latestRun`/`lastCompletedRun` = the typed TOW pass 61e59c40, and `coverageRun` = broad 979e18b8. The failed incremental run is excluded, so deploying this backend restores the pre-incident public metadata.
- **API_429 Nginx fixture, root cause:** reproduced with the unchanged config in owned `nginx:1.28.0` containers (`api429/experiment.py`, no host ports). The unchanged 25-separate-curl pattern returned 200 on 1 of 3 fast attempts (193 ms). The same pattern with 40 ms pacing returned 200 on 3/3. Per-request traces (8/8) always show 21 admissions and then 429s. With `limit_req rate=10r/s burst=20 nodelay`, a full bucket still admits a request once enough time has drained since the last admission (about 0–100 ms, depending on residual excess). So a single post-burst probe is inherently timing-dependent; the proxy configuration is behaving correctly. A 60-request keep-alive burst returned 429 3/3, both unpaced (16–18 ms) and paced at 20/s (about 3.3 s). The test redesign (assert a 429 exists, plus rate-bound and precondition checks, with no config change) is being implemented by the Sonnet 5.5 lane `wf_f6d6bf04-cb7`, together with `.env.example` documentation of all nine server knobs and a drift test.
- **Independent review `wf_b55f8bdb-5f9` (GPT 6.1 Sol xhigh, confirmed from transcript metadata).** The first attempt `wf_94b48a46-032` was stopped after 8 minutes: all four GPT agents had invoked the `code-review` Skill, which spawned claude-sonnet-5-5 children, so the check was not being done by the requested model. Nothing from that attempt is credited. The relaunch forbids Skills and sub-agents. Lane findings, pending verifier reproduction: server/API **0**. Collector **4** (replay accepts an anchor before a later duplicate in its window; a terminal page at a batch boundary persists an unloadable checkpoint; a validated terminal replay page loses source-end; source end on page 11 bypasses the head guard). Refresh **3** (pre-existing crimes abnormal exit skips maintenance and clears pending; cancellation during maintenance still advances overall success; recheck attempts keep `last_attempt_mode=incremental`). Fail-closed ledger **5** (critical: a missing or changed signature `mode` hides an unfinished run and lets a successor promote its rows; malformed `walk_reset`/`deep_dated` bypass refusal and the head guard; lost companion JSON clears schema/access review latches and cadence; the terminal checkpoint, as above; a retired unreadable signature still blocks after an explicit reset). The refresh lane explained the real e0d815ba outcome: `RequestFailed` is intentionally fatal, maintenance ran in the outer finally, the original exception was rethrown (exit 5, no summary), and the wrapper's failed/exit_5 is consistent. No release acceptance follows until these are fixed and re-reviewed.

### 2026-10-16 owner decisions, M1 fix round 1 and GPT 6.1 Sol checks

**Owner decisions (answered in this session, recorded verbatim in intent):** (1) the paired live release is authorized: restart only verified API PID 70756 on 127.0.0.1:3001 with the reviewed backend, *after* the fixes pass the GPT 6.1 Sol check and all gates, with a verified online backup first and the old backend kept for an app-only rollback; (2) after that release, re-enable the owned launchd job (`launchctl enable` + `bootstrap`) on its **normal cadence only** (no `--force`, no manual run) and verify the next real due tick end to end; (3) the supported release profile is **macOS host (launchd) + Docker/Compose image**, with the systemd unit/timer documented as unverified templates outside this release; (4) commit `ACCEPTANCE.md` with the milestone and keep `RALPH_GOAL.md` local and untracked.

**GPT 6.1 Sol quota.** `cpa wait gpt-6.1-sol` reported the gateway exhausted for about 43 minutes at 15:53Z. Queued requests sit silently, which is the "stalled reviewer" signature. The three review verifiers in `wf_b55f8bdb-5f9` therefore never received a response and were stopped. Instead, each reviewer finding was re-created as a repository regression that fails on the frozen code, and every fix diff was checked independently by GPT 6.1 Sol once quota returned. A first fix launch `wf_99b785ae-56f` carried empty findings arguments by coordinator error and was stopped within seconds, before it edited anything.

**Env docs / API_429 lane `wf_f6d6bf04-cb7` (Sonnet 5.5 xhigh coder, GPT 6.1 Sol xhigh check: PASS, no defects).** `.env.example` now documents all nine server knobs with defaults and ranges taken from `server/config.ts` (DATABASE_PATH, HOST, PORT active; DIST_PATH, CPD_FRESHNESS_TTL_SECONDS, RUN_STALE_SECONDS, SQLITE_BUSY_TIMEOUT_MS, REQUIRE_DATA, API_RATE_LIMIT_MAX commented at their defaults), and explains Node dotenv versus exported Python variables. The README configuration paragraph gained one sentence. `tests/server/config.test.ts` derives the knob list from source, and a parsed `.env.example` equals `loadConfig({})`. The Nginx `API_429` case now uses one 60-request keep-alive burst. It asserts the first 429's headers (the original assertions are AST-identical), `OTHER==0`, `REJECTED>=1`, `LEADING_200>=15`, `ADMITTED<=22+ceil(ms/100)`, and an explicit `<3900 ms` precondition. Results: the coder ran it 15/15, the checker 5/5, with stable counters (60 / 19 admitted / 41 rejected / 12–15 ms). Mutations (limiter removed, burst 40, burst 5) each fail the intended assertion. The proxy config is unchanged.

**Fix round 1 `wf_aa1b1cfc-703` (Sonnet 5.5 xhigh coders; transcript models: 3× claude-sonnet-5-5, 3× gpt-6.1-sol; no nested agents).**
- *Collector* (`ingestion/cpd_incremental.py`, `tests/test_cpd_incremental.py`). All 8 findings were reproduced before fixing (new classes failed 30 tests with 7 errors on the frozen collector). Fixes: the full five-page replay window must contain exactly one match, and window pages past the anchor are processed once as forward progress from an in-memory cache; a terminal page that closes a batch rolls the batch, so the checkpoint loads and a resume re-validates the end without requesting past it; the first-batch date guard now outranks source end; unfinished incremental provenance is recognised from mode, sentinels or cursor keys, with a new blocked reason `signature_mode_invalid`; `walk_reset` must be the exact sentinel; `deep_dated <= done*PAGE_SIZE`; walk fields are validated on zero-write runs; retired rows are excluded before signature parsing. The coder's crash fuzz found 0 problems in 5,755 cases. Three existing tests changed their request and page expectations to the full-window cost, with intent kept.
- *Refresh* (`ingestion/refresh.py`, `tests/test_refresh.py`, `tests/test_cpd_incremental_refresh.py`). Crimes abnormal exits now use the same exception-safe committed-write detection, and the regressions reset a real centroid. Success markers, overall and per source, advance only for a `complete` outcome; cancellation priority is kept. `last_attempt_mode="recheck"` is written with recheck attempts. A lost, unreadable or unsupported state file is rebuilt from the unretired ledger: cooldown anchor plus schema/access/baseline latches, never success. The Python 3.12 fixture (the shared `IncrementalRefreshCase`) is fixed in the test only. A CLI real-run regression asserts exit 5 / empty stdout / failed ledger / maintenance / cooldown, matching e0d815ba. One existing test now expects a lost state file not to make the source immediately due.
- *Server tests*: `tests/server/recheck.test.ts` gained 3 regressions with the real v2 failed-101-page shape (meta exclusion, counts include its rows, no cursor or signature strings in any public JSON). There were no server code changes.
- Coder-reported totals: root suite **931 OK on both Python 3.9.6 and 3.12**, tests.ops.test_cpd_scheduler 73 OK, vitest 601. Not yet re-run by the coordinator.

**GPT 6.1 Sol checks of round 1: all three FAIL, with 4 new defects. Everything else was verified fixed, and the regressions fail against the frozen code.** (1) *Collector, high:* `_open_run` re-searches all rows with the generic resume helper instead of resuming the exact predecessor `inspect_predecessor` validated. With a later-dated retired run this replaced the baseline (0→20) and falsely completed. (2) *Collector, medium:* the new terminal-replay completion skips cancellation priority, a regression against the staged code. (3) *Refresh, high:* lost-state latch recovery ordered runs by `started_at`, so a resumed older run that later faulted with schema_changed lost its latch and made requests. (4) *Server fixture:* the v2 cursor carried impossible batch evidence (`deep_dated` 37 with `done` 0). Round 2 `wf_c1f9d38d-06e` (Sonnet 5.5 fix, GPT 6.1 Sol re-check) is fixing these, and also sets `maintenance_pending` conservatively when state is lost after committed pages.

**Documentation owed after code settles (coordinator):** the minimum resumable budget is now head page(s) plus the five-page window (6 requests for a one-page head, previously 4); commit counters can count a window page twice (replay plus forward); the new `signature_mode_invalid` blocked reason; per-source success markers no longer advance on partial outcomes; lost-state recovery semantics; the Python 3.12 / vanilla SQLite sidecar behaviour; the supported release profile.

### 2026-10-16 20:00–22:35Z: round 2 progress, Docker daemon unresponsive

- **Round 2 `wf_c1f9d38d-06e`, server-fixture lane: PASS.** The Sonnet 5.5 fix changes the v2 fixture cursor to `deep_dated: 0` and adds a TypeScript mirror of `load_state`. GPT 6.1 Sol's check fed the literal fixture to the repository's real `load_state(cursor, wrote=True)` on both Python versions and accepted it. It also ran the real collector on a synthetic 101-page listing that fails at page 102. The persisted cursor equals the fixture (digests aside): baseline 1, invocations 1, head ordinal 0, deep ordinal 2000, next page 102, batch 5/0/false/0. This independently confirms that the real e0d815ba-shaped cursor is a valid resumable state for the fixed collector. The collector and refresh round-2 fixes and their GPT checks are still running.
- **No host sleep.** `pmset -g log` for 20:00–22:59Z has only assertion entries and no Sleep/Wake events. The observed gap was session-side, not a sleeping Mac.
- **Docker daemon unresponsive since about 19:59Z.** The early container drill (`container/drill.sh early`) stalled at its first command (`docker compose config`), and a separate `docker ps` and `docker version` hung for minutes. Docker Desktop's backend processes have been up for 7 days. Only this execution's own hung drill and probe tasks were stopped. Docker Desktop was **not** restarted, because that would also stop an unrelated project's long-running container. A non-accumulating probe now watches for the daemon to recover. Until it does, the container gate (OPS-18, GAP-09 local packaging) cannot be run locally. GitHub CI's Docker job will still exercise the same image steps for the pushed SHA. If the daemon does not recover, an owner decision is needed on restarting Docker Desktop.
- **Real-copy browser pass (22:36Z, actual data).** Owned candidate server PID 66035 on 3115 served a private copy of the fresh snapshot `snapshot2/cva-backup-20261016T195716Z-e5f45111.sqlite`, which is identical to the 15:35Z snapshot (694,047 events, 26 runs, same salt prefix). It used the staged backend and private client build, with `REQUIRE_DATA=true`; the copy was deleted afterwards and the server exited 0. Script `browser/verify.mjs` (Chromium, Playwright 1.63.0) covered 8 views: desktop light default, desktop dark default with reduced motion, desktop dark 30-day grid, desktop light 60-day community areas, 390px light 7-day police areas, 390px dark default, 320px light 60-day police and 320px dark 30-day grid. **All pass**: no horizontal overflow, 14px body, OpenStreetMap attribution present, 0 page/console errors, **0 scoped own-text contrast findings** (752–1,160 text nodes per view). On both 390px views the native filter dialog takes focus inside, has no overflow, and Escape restores focus to the Filters trigger. Headline totals equal the API reconciliation exactly: 693,986 default, 5,689 / 13,742 / 1,412 for the 30/60/7-day windows. The recent notice states "Held through 2026-10-16. That is the latest tow date held, not proof that every day in this window was read" and "Partial coverage … counts are lower bounds". The coordinator inspected the 320px dark and desktop community screenshots and found no visual defect. Screenshots are private under `browser/shots/`. The client and server code are unchanged by the fix lanes, so this pass applies to the candidate's UI and API.

### 2026-10-17 03:30Z: Docker restarted with owner authorization; round 2 collector PASS

- The owner authorized one Docker Desktop restart (answered at about 03:30Z). The daemon was still hung, and no virtualization process was present. A graceful `quit app "Docker"` and `docker desktop restart` both failed to finish (120 s and 45 s). The coordinator sent SIGTERM to Docker Desktop's own UI and backend processes; the backend ignored it and got SIGKILL after 20 s. Docker was relaunched with `open -a Docker` at 03:35:18Z, and the daemon answered `29.7.2` at 03:35:25Z. The unrelated container restarted under its own restart policy (health starting). No container, image, volume or build cache was removed.
- **Round 2 collector (Sonnet 5.5 fix, GPT 6.1 Sol check: PASS).** `_open_run` now passes the exact row `inspect_predecessor` validated into `resume_or_start_run(..., resume_row=row)`. This optional parameter in `ingestion/db.py` leaves the generic search unchanged for `cpd.py` and `crimes.py`. Retired runs, including later-dated ones with unreadable signatures, can no longer replace the resume candidate. The terminal-replay completion checks `stopped()` first. The checker reran all three reproductions and its own 7 adversarial probes (retired/corrupt ledgers, ties, crashes right after opening, 54 terminal-replay cancellation/budget cases) and the 203 focused tests, on both 3.9.6 and 3.12.14. The full suite gave 943 OK with 1 Docker skip on each. The five new regressions fail against a byte-exact reconstruction of round 1.
- **Round 2 refresh (Sonnet 5.5) finished; its GPT check is running.** Lost-state recovery now orders by each run's latest valid activity (max of started/heartbeat/finished). It latches if any run tied for latest, or any run with unreadable timestamps, carries a latch reason. It sets `maintenance_pending` when any unretired refresh-type run has committed pages or unreadable counters. The coder could run the full root suite only with `docker` off PATH, because the daemon was hung at the time. The coordinator reruns all suites on the integrated candidate.

### 2026-10-17 03:36–05:56Z: early container drill; GPT quota exhausted then reset by the owner

- **Early container drill** (`container/drill.sh early`, owned image `cva-ralph:early` sha256:661e29d3…, owned containers `cva-ralph-*` on loopback 3111/3112; all removed afterwards). This ran on the round-1 working tree, so it is discovery evidence; the drill reruns on the frozen commit. `docker compose config --quiet` ok. The build is ok. Image guards pass: non-root uid, `America/Chicago` zoneinfo, no `/app/.env`, no sqlite/db/cookie/har/data files; Node v24.22.0, Python 3.11.2. With an empty volume and `REQUIRE_DATA=true`, startup **fails closed**. With an empty volume and `REQUIRE_DATA=false`, readiness is `ok:true` with all four checks, and `docker stop` gives exit 0. A seeded synthetic private volume with `REQUIRE_DATA=true` passes the full external release smoke and exits 0. **Maintenance semantics confirmed:** while the API container holds the database, `refresh --cpd-mode incremental --dry-run` and `quality` both exit 0. After the API stops, its sidecars are deleted and the same dry run exits 2 with `cannot open database for refresh preflight (wal_sidecar_missing)`, matching the new README guidance. In-image Python 3.11.2 ran 943 tests: 937 pass, 1 skip, and 6 fail in `tests/ops/test_deploy_and_smoke`, all `FileNotFoundError`/missing-unit assertions for `deploy/` and `compose.yaml`. The `.dockerignore` allowlist deliberately excludes those templates from the runtime image. The final drill runs only the root test modules in the image.
- **GPT quota.** At 03:38Z `cpa wait` reported every GPT model (6.1 Sol, 6 Astra, 6 Luna) unavailable for about 5.1 days, and the round-2 refresh check stalled on its first request. The coordinator stopped it and asked the owner to choose a substitute. The owner instead **reset the GPT 6.1 Sol limit**; it showed available at 05:55Z. Round-2 workflow `wf_c1f9d38d-06e` was resumed from its journal: the five completed agents are cached and only the refresh check re-runs. No substitute model was used for any check.

### 2026-10-17 05:56Z: integrated-candidate gates (working tree after fix rounds 1–2)

Run with `data/research/ralph-20261016-fKggGc/final-gates.sh gates-1 <snapshot2>` (HEAD 5c329c1, staged tree 7982971, worktree diff sha d8efdae4…). Owned loopback servers only, stopped by PID; synthetic databases except the private real snapshot.
- `git diff --cached --check` and `git diff --check`: clean. `npm test`: **604/604 in 39 files**. `npm run typecheck`: pass. Python root suite: **943 OK on 3.9.6 and 943 OK on 3.12.14**, 0 skipped, so the Docker-dependent test ran. `tests/ops`: **99 OK on each interpreter**, including the redesigned deterministic Nginx API_429 case. `-W error::ResourceWarning tests.ops.test_cpd_scheduler`: 73 OK. The isolated build passes and its 4 output files are **byte-identical** (SHA-256) to the live `dist/`, so the paired release needs no client change. `npm audit --audit-level=low`: 0 vulnerabilities.
- Browser E2E on owned server PID 45416 (port 3197, candidate backend, private build, synthetic DB): **28 passed, 0 skipped**, 37.7 s, server exit 0. Release smoke: all gates pass.
- **Real snapshot, read-only, candidate code** (`snapshot2`, header verified unchanged at `01 01` afterwards). `quality`: pass, 9/9 invariants, 694,047 raw. Incremental dry run with the private copy of the real state file: `planned/not_due` (33,162 s, which is 24 h after the 15:12:11Z attempt), **`resumes_incomplete_run=true`, `blocked=false`**, `maintenance_pending=false`. The stricter round-1/2 validation therefore still accepts the real e0d815ba cursor, and the next scheduled run will resume it rather than refuse it. Same dry run with **no state file** (lost-state recovery): not due (33,446 s, anchored on the run's last activity at 15:16:55Z), still resumes and is not blocked, and `maintenance_pending=true` as the conservative rule requires. Default recheck dry run with no state file: crimes due (last attempt October 11), CPD not due, writes_performed=false throughout.
- Round-2 re-checks (resumed): **server-fixture PASS** again (28 focused vitest, 604 total; the real collector's 101-page cursor equals the fixture). The collector and refresh re-checks are still running.
- **Real-copy API reconciliation on the integrated candidate** (owned server PID 46363 on 3198, snapshot2, gates-1 build, after the read-only checks): **pass, 0 failures**, 32 populations, 10 zoom bands, both zone schemes, privacy key scan, sanitized 400s and 404. CPD meta: status partial, latestRun = typed TOW 61e59c40, coverageRun = broad 979e18b8 (2026-09-21); the incremental run is excluded. The Chicago date is now 2026-10-17, so the rolling windows moved: 7 days (Oct 11–17) 1,236 total / 1,201 mapped / 35 unmapped; 30 days 5,423 / 5,274 / 149; 60 days 13,495 / 13,183 / 312. They are anchored to Chicago today, not to the latest held date, as designed.
- **Private real-copy restore drill** (`restore/drill.sh run1`). Source: the scheduler's own pre-write backup `data/backups/cva-backup-20261016T151209Z-109dab04.sqlite` (692,032 events). `backup.py --verify` passes on the backup and on the restored copy (0600 file in a 0700 private dir); SHA-256 identical. Quality on the restored copy: pass 9/9. *Newer state beside an older database:* the plan reconciles away the phantom e0d815ba attempt the restored ledger lacks. CPD becomes due on the restored ledger's own evidence (last activity 2026-10-15T05:35Z), there is no incremental resume (the restored ledger has no incremental run), and writes_performed=false. *Lost state:* due on ledger evidence, `maintenance_pending=true` because committed pages exist, and the dry run created no state file. *Public IDs:* owned candidate servers on the restored copy (3113) and the current snapshot (3114) returned **identical opaque IDs and totals** for September crimes (1,485), September CPD (8,073) and an offset June 2019 page (794). CPD counts differ by exactly 2,015, the e0d815ba rows. Both servers were stopped by PID; their listeners and processes are gone. Exit codes were not captured because they were launched in a subshell, so this is recorded as unverified.
- **Final container drill** (`container/drill.sh final`, image `cva-ralph:final` sha256:84bc3115…, built from the candidate tree; `.dockerignore` excludes docs/tests, so the image equals the commit's). Compose config ok; build ok. Guards: non-root, tz data, no `.env`/sqlite/db/cookie/har/data files; Node v24.22.0, Python 3.11.2. **In-image Python: 844/844 root test modules OK** (the 99 ops tests are excluded because they check templates absent from the image by design). Strict empty volume fails closed. Dev-empty readiness ok:true with all four checks; stop exit 0. The seeded `REQUIRE_DATA=true` container passes the full external release smoke; stop exit 0. Maintenance dry run and quality pass while the API is up. After the API stops, its sidecars are removed and the dry run exits 2 `wal_sidecar_missing`, as documented. All owned containers were removed; nothing else was touched.

### 2026-10-17 06:05Z: round-2 re-checks complete; round 3 started

- Resumed round-2 checks (GPT 6.1 Sol xhigh): **collector PASS** (a second time, with fresh probes: 70 terminal cancellation/budget combinations, retired corrupt signatures with tied or future clocks, crash right after exact-run reopening; 203 focused and 943 full tests on both interpreters) and **server-fixture PASS** (a second time). **Refresh FAIL**, with 2 high edge cases in lost-state latch recovery. (1) A faulted run with a valid `started_at` but unreadable heartbeat/finish was ordered by its old start, so its schema latch was erased and an unforced run made requests. (2) `time.strptime` accepts second 61 and `timegm` normalizes it, so a malformed "newer" timestamp superseded a latch; this regressed against round 1. Both need a corrupted ledger plus a lost state file, but the contract says state loss never erases a latch, so they are being fixed.
- The round-2 collector coder also found that `test_nginx_1_28_runtime_headers_and_cache_preservation` calls `docker image inspect`/`create` without a timeout, so a wedged daemon hung one full suite run for about 9,200 s. Round 3 `wf_e3c9814d-62b` (Sonnet 5.5 fix, GPT 6.1 Sol check) adds bounded timeouts with an explicit daemon-unresponsive skip, alongside the two latch fixes.
- Unaffected by round 3 and still valid for the current tree: client/server code, E2E 28/28, real-copy reconciliation, browser pass, final container drill (the image contains `ingestion/refresh.py`, so the drill reruns on the frozen commit if it changes). Python suites and real-copy dry runs rerun after round 3.

### 2026-10-17 06:28Z: round 3 fixes verified, three further ledger-corruption defects; round 4 started

- **Round 3 `wf_e3c9814d-62b`** (Sonnet 5.5 coder, GPT 6.1 Sol checker, transcript-confirmed). The two lost-state timestamp defects are fixed. A run with a valid start but unreadable later activity stays a latch candidate. Timestamps are parsed strictly with no normalization, so second 61 and similar values are rejected; 2,000 canonical timestamps parse identically to round 2. The Nginx Docker test calls are bounded: inspect 20 s with an explicit "docker daemon did not respond" skip, create 30 s, start 30 s, cleanup 30 s. A wedged stand-in daemon now ends in about 20 s with that skip. Coder results: 952 root tests OK and 99 ops on both interpreters (the real Nginx runtime test ran and passed); 73 scheduler.
- **The GPT 6.1 Sol check still FAILED**, with three new findings reproduced on both interpreters. (1) HIGH: lost-state recovery recognised incremental runs only by the exact `mode` marker, so a damaged marker removed a faulted run from recovery, along with its latch, anchor and owed maintenance. (2) HIGH: at abnormal-exit counter readback, an unreadable counter's `int()` conversion escaped the guard, skipping maintenance, clearing pending and replacing the original exception. (3) MEDIUM: lost-state counter recovery truncated 0.5 and -1 to "no writes" and crashed on inf. All of these need a corrupted ledger. Because this is the fourth round of corrupted-ledger findings, round 4 `wf_748b8f8a-909` requires a systematic audit of every safety-relevant ledger/state read, a shared strict counter reader, and reuse of the collector's incremental-evidence predicate. The checker is asked to sweep the same space and to confirm well-formed ledgers behave identically.

### 2026-10-17 15:09Z: nine-hour session gap; round 4 actually started 15:08Z

- No coordinator iteration ran between about 06:30Z and 15:09Z. `pmset -g log` for 2026-10-17 shows only power assertions, no Sleep/Wake. The round-4 coder's first transcript record is 15:08:47Z, about 9 h after its 06:28Z launch, so the gap was in session and agent scheduling, not a sleeping Mac. Live state was re-verified unchanged: `data/vehicles.sqlite` mtime is still 2026-10-16T15:16:55Z, the launchd label is still `disabled` and not loaded, and API PID 70756 reports ready.
- `cpa wait gpt-6.1-sol` reports about 47 minutes until available again, so the round-4 GPT check will start no earlier than about 15:57Z.
- The 24-hour CPD attempt cooldown from the 2026-10-16T15:12:11Z attempt expires at 15:12:11Z today. After the reviewed paired release, the owner-authorized `launchctl enable` + `bootstrap` will therefore start an immediately due `RunAtLoad` tick, on normal cadence and without `--force`. GAP-07 no longer requires waiting for a later wall-clock time, only release readiness, AC power and an open lid.

### 2026-10-17 18:28Z: round 4 verified; principled containment design for round 5

- **Round 4 `wf_748b8f8a-909`** (Sonnet 5.5 coder, GPT 6.1 Sol checker, transcript-confirmed) fixed all three round-3 findings. Lost-state recovery now uses the collector's incremental-evidence predicate. One strict counter reader (finite, non-negative, integral, not bool) serves both recovery and abnormal-exit readback. A counter readback can no longer raise over an in-flight exception. The coder's 610-mutation single-field sweep shows 0 safeguard violations, against 117 on round-3 code. Checker results: 237 focused tests, 73 scheduler and 980 full tests OK on both interpreters; 26 of 28 new regressions fail on round 3; 44 healthy-ledger scenarios are byte-identical between rounds 3 and 4.
- **The check still FAILED, with 6 more corruption findings.** One damaged unrelated state field discarded readable safeguards. Damaged success metadata was treated as proof of rollback and cleared a later latch. A damaged status/reason pair lost a latch. Wrongly typed run IDs erased a cooldown, and container-typed IDs crashed. 20,000-deep JSON raised RecursionError, and the quality pass then replaced the original exception before the latch was saved. A malformed finish time still corroborated success.
- **Coordinator decision.** This is the fifth round of state/ledger-corruption findings, each more synthetic than the last, so case-by-case patching is not converging. Round 5 `wf_f7bcb218-ef9` implements one rule, "damage never weakens safety". All state load, reconcile and recovery work runs inside one containment boundary; any exception falls back to latched (`state_damaged`), maintenance owed, latest readable anchors kept and no success. A present state file is merged field by field: latches and maintenance are OR'd with the ledger's, the later readable anchor wins, success needs strictly valid corroboration, and rollback needs proven contradiction. (status, reason) pairs are validated. Geocode and quality in the outer finally are guarded so the latch and pending flag persist and the original exception survives. A seeded property/fuzz test and healthy-behaviour parity check back this. The existing manual `refresh --force` operator override clears such a latch; the scheduler never uses `--force`. The GPT check is calibrated to the threat model of accidental damage or version skew in private, app-written files: it reports only weakened guarantees or changed healthy behaviour, not extra conservatism.
- **Node 22.13.0 floor rerun on the current candidate tree** (18:31Z, `node22-floor-2`; version asserted as v22.13.0 before running): vitest **604/604**, `tsc` pass, build pass, owned server PID 80499 on 3199 with **28/28 Playwright** and release smoke pass, server exit 0. The server and client code are unchanged by fix rounds 1–5, so this is floor evidence for the final candidate.
- **Server provenance parity lane `wf_a6cf482b-ee5`** (Sonnet 5.5 coder, GPT 6.1 Sol check), started 18:32Z in parallel with round 5, on disjoint files. Coordinator review found that `server/meta.ts` excludes incremental runs from the public ledger only by the exact `mode` marker, while the collector recognises them by any incremental evidence. A run with a damaged marker would be refused by the collector but could still be presented publicly as the latest or coverage run. The lane aligns the server with the collector's evidence predicate, keeping guarded JSON parsing and unchanged output for healthy ledgers, and adds vitest regressions. Because this changes server code, E2E, real-copy reconciliation and release smoke rerun after it lands.

### 2026-10-17 18:42Z: ralph loop paused by the owner; restart point

**Why paused.** The ralph loop re-prompted about every 20 seconds while long background lanes ran, and had used 20 of its 50 iterations on status checks. The owner chose to pause it; no work is lost. At pause time `cpa wait gpt-6.1-sol` reported **about 2.3 h** until GPT 6.1 Sol is available again, so both pending GPT checks will sit queued until then. The owner earlier chose to wait for GPT 6.1 Sol rather than substitute another checker.

**State at pause (verified 18:42Z).** Branch `feat/cpd-rolling-heatmaps`, HEAD `5c329c1`, staged tree unchanged (`7982971`), and the reviewed fixes are unstaged working-tree changes; nothing is committed or pushed. The launchd label is still `disabled` and not loaded. The live API PID 70756 and `data/vehicles.sqlite` are unchanged since 2026-10-16T15:16:55Z.
- Round 5 `wf_f7bcb218-ef9`: the Sonnet 5.5 coder (refresh "damage never weakens safety" containment) is still editing `ingestion/refresh.py` and its tests; the GPT 6.1 Sol check follows.
- Server provenance lane `wf_a6cf482b-ee5`: the Sonnet 5.5 coder finished (`server/meta.ts`, `tests/server/recheck.test.ts`); the GPT 6.1 Sol check is queued behind the quota.
- Verified on the round-2 working tree (see the earlier entries): vitest 604, Python 943 on both interpreters, ops 99, scheduler 73, E2E 28/28 (Node 26 and 22.13.0), real-copy reconcile and browser pass, restore drill, container drill (844/844 in-image). Python suites, real-copy dry runs, E2E, real-copy reconcile and smoke must rerun after both lanes land (refresh.py and server/meta.ts change).

**Restart, in order.**
1. Wait until both workflows complete. Read their journals under (private session transcript directory, not in Git) `{wf_f7bcb218-ef9,wf_a6cf482b-ee5}/journal.jsonl`. Confirm the models from the transcripts and check that no Skill or sub-agent delegation occurred. If a GPT check FAILS, run one more Sonnet fix round with a GPT re-check.
2. `data/research/ralph-20261016-fKggGc/final-gates.sh <new-out-dir> data/research/ralph-20261016-fKggGc/snapshot2/cva-backup-20261016T195716Z-e5f45111.sqlite`. Because `realcopy-final` exists, first edit the script's `realcopy-run.sh ... final` tag to a new tag. Then rerun `container/drill.sh <dir> <tag>` because refresh.py ships in the image.
3. `data/research/ralph-20261016-fKggGc/release/stage-and-commit.sh` (explicit paths; RALPH_GOAL.md and .claude/ stay untracked), then `git push origin feat/cpd-rolling-heatmaps` and watch matching-SHA CI with `gh run watch`.
4. Run the final whole-candidate GPT 6.1 Sol review: `Workflow({scriptPath: "data/research/ralph-20261016-fKggGc/release/final-review.js", args: {sha: "<commit>"}})`. Resolve confirmed findings.
5. Paired release, owner-authorized after gates and CI: `python3 -B -I data/research/ralph-20261016-fKggGc/release/release.py --sha <commit> --old-pid 70756 --rollback-sha 5c329c10beddad04712acb095a6a3bd2043139b9`. Then verify `/api/ready` and that real `/api/meta` no longer shows e0d815ba as coverage.
6. Re-enable, owner-authorized, normal cadence only: `launchctl enable gui/501/local.chicago-vehicle-atlas.cpd-refresh && launchctl bootstrap gui/501 ~/Library/LaunchAgents/local.chicago-vehicle-atlas.cpd-refresh.plist`. The cooldown expired at 2026-10-17T15:12:11Z, so the RunAtLoad tick is due immediately (AC power and an open lid required). Verify the child, ledger (e0d815ba resumed, not blocked), maintenance, quality and API, and record the outcome honestly, partial or complete.
7. Update ACCEPTANCE.md and PROGRESS.md. READY_TO_PUBLISH only if every gate in RALPH_GOAL §9 is then genuinely met.

### 2026-10-17 (after pause): server provenance lane result

- **`wf_a6cf482b-ee5`** (coder transcript claude-sonnet-5-5, checker gpt-6.1-sol). `server/meta.ts` now excludes a run from the public ledger on the collector's evidence: mode, SOURCE_DEFAULT sentinels, a signature `algorithm`, or any of the 10 incremental cursor keys at the cursor's top level. JSON parsing stays guarded, and `isRecheck` is unchanged. 57 new regressions in `tests/server/recheck.test.ts`; 40 of them fail on the staged `meta.ts`. `npm test` 661/39 files and typecheck pass. Checker: 3,182 standard-JSON and malformed-cursor pairs match the real Python predicate; 34 representative healthy/crimes/recheck/malformed ledgers produce byte-identical bodies on 5 endpoints between the staged and current server; no private content leaked.
- **Check verdict: FAIL, one narrow residual.** Python's `json.loads` accepts `NaN`/`Infinity` tokens and JavaScript's `JSON.parse` rejects them. A corrupted cursor such as `{"baseline_max_id": NaN, ...}` beside a `{}` signature is therefore blocked by the collector (`signature_mode_invalid`) but would still be shown by `/api/meta` as latest/coverage run. The collector never writes such tokens. Proposed next step, not started because the loop is paused: when the cursor fails strict JSON parsing, read it with a parser that tolerates non-finite tokens, or treat raw-text evidence of an incremental key as incremental, which is the conservative public-ledger direction. Add the checker's reproduction as a regression, then run a GPT 6.1 Sol re-check. Server-dependent gates (E2E, real-copy reconcile, smoke) rerun afterwards.

### 2026-10-18 02:00Z (loop paused): round 5 result — refresh hardening is not converging

- **Round 5 `wf_f7bcb218-ef9`** (coder claude-sonnet-5-5, checker gpt-6.1-sol, transcript-confirmed) implemented the containment and merge design. The six round-4 reproductions pass. Coder fuzz (seed 0x5AFE5): 3,230 cases with 0 violations, against 1,046 on pre-round-5 code. Healthy parity: 44 scenarios / 130,608 bytes byte-identical, plus 74 golden scenarios. Tests: 259 focused, 73 scheduler, **1,002 full** and 99 ops OK on Python 3.9.6 and 3.12.14.
- **Check: FAIL, 8 more corruption findings**, all on deliberately damaged private files or rows. (1) Malformed status/reason pairs on a success row still prove "rollback" and clear a later latch. (2) Malformed ledger ids look like absent runs. (3) A truncated state JSON is treated as "lost" and drops safeguards the ledger cannot show. (4) Unknown `source_id` rows vanish from per-source recovery. (5) Damaged no-work scope metadata drops a readable cooldown. (6) Invalid crimes signature fields or reversed intervals still corroborate success. (7) A 20,000-deep coverage cursor crashes a dry run through `recheck.load_run`. (8) An oversized state file loses its readable anchors. The checker's own seeded mutation run counted 174 violations in 240 cases.
- **Assessment.** This is the sixth consecutive round of private-state/ledger corruption findings. Every targeted fix has held, and healthy behaviour has never changed, but each sweep finds new permutations. Field-by-field validation of a hand-written JSON state and of every ledger column does not converge. **No normal-operation defect is open:** for well-formed state and ledgers, every check has confirmed unchanged and correct behaviour.
- **Recommended next design (needs owner go-ahead because the loop is paused).** Replace per-field validation with two integrity gates. (a) The refresh state file carries a digest of its canonical content. Any absent, mismatched, truncated, oversized or unparseable file is "damaged" and enters one conservative path: requested sources latched `state_damaged`, maintenance owed, no success, anchors = latest readable instant salvaged by a bounded text scan plus the ledger. Only an intact file is trusted as written. (b) Before planning, run the existing quality `import_runs` validity invariants (or an equivalent strict ledger-row validator). Any invalid or unassignable row latches `ledger_damaged`, with maintenance owed and no requests, and all ledger-derived parsing (including `recheck`/`db` helpers) is contained at the refresh boundary. These replace an open-ended list with two checkable predicates. The alternative is an owner decision to document arbitrary corruption of private, app-written files as outside this release's threat model: atomic 0600 writes, verified backups and the quality invariants remain, and a corrupted state is recovered by deleting it (then ledger-only recovery) or restoring a backup.
- **Server provenance lane** (recorded above): one narrow residual (NaN/Infinity tokens).
- **Nothing committed, pushed, released or re-enabled.** The launchd job stays disabled. GPT 6.1 Sol quota at 18:42Z: about 2.3 h until available.

### 2026-10-18 15:17Z: owner chose the two-integrity-gate design; implementation started

The owner chose option 1 ("Two integrity checks"). Workflow `wf_74d47f0e-2ca` uses Sonnet 5.5 xhigh coders and GPT 6.1 Sol xhigh checkers: two lenses on the refresh lane, one on the server lane, with up to two automatic fix/re-check rounds per lane.
- **Facts the design depends on** (aggregate read of private snapshot2 via `immutable=1`; no values exported): 26 import_runs rows, all ids uuid4, all three timestamps canonical `YYYY-MM-DDTHH:MM:SSZ`, schema_version `'1'`, signatures JSON objects (max 375 chars, depth 1), cursors JSON objects (max 24,673 chars, depth 3), integer counters. Pairs in use: crimes complete/traversal_complete; CPD complete/traversal_complete, failed/request_failed, failed/source_fault, partial/budget_reached, partial/dates_unverified. The live state file is a 3,069-byte `refresh-state/1` document without a digest.
- **Gate A (state).** v2 files carry a SHA-256 digest of their canonical JSON. Loading has four outcomes. *Absent:* ledger-only recovery. *Intact v2:* trusted. *Legacy v1:* accepted only when fully strictly valid, behaves byte-identically and is upgraded on the next save, which is required so the live deployment does not latch itself. *Anything else is damaged:* both sources latched `state_damaged`, maintenance owed, no success, anchors = max(bounded text salvage, ledger).
- **Gate B (ledger).** Before any planning, every unretired row is strictly validated: uuid id, registered source (unknown ⇒ both sources), writer-valid status/reason pair, canonical times, strict counters and bounds, and signature/cursor JSON objects passed through a non-recursive depth/size/non-finite pre-scan. Any failure latches `ledger_damaged`, makes zero requests and persists state; `--force` does not bypass it. All planning parsers are additionally contained.
- **Server.** Tolerant re-parse of `NaN`/`Infinity` tokens outside strings, so the public-ledger exclusion matches the collector.
- **Integrity-gates server lane: PASS** (coder claude-sonnet-5-5; checker gpt-6.1-sol; transcript-confirmed). `server/meta.ts` gains a linear, non-recursive tokenizer that maps bare `NaN`/`Infinity`/`-Infinity` outside string literals to null. It is used only for the incremental-evidence decision, so recheck recognition and every published run field stay on strict JSON. 123 new regressions (208 in `tests/server/recheck.test.ts`); 78 fail on the previous code. Checker: 208 focused and **784 total vitest** pass, typecheck passes. Collector parity on 40,100 seeded pairs per interpreter (Python 3.9 and 3.12), 0 mismatches. Express route-stack parity on 2,321 cases × 5 endpoints: the 1,805 unaffected cases are byte-identical, and the 516 newly excluded cases equal the ledger without the private run. No leaks. The original non-finite reproduction now keeps the historical run in `/api/meta`. The refresh lane is still coding as of 21:09Z.
- **Integrity-gates refresh lane, first checks (2026-10-18 21:29Z and 2026-10-19 01:50Z, GPT 6.1 Sol):** both lenses FAIL, while every supplied suite passes (313 focused, 1,056 full, 73 scheduler, 99 ops, 54 integrity on both interpreters; fuzz 2,000 state / 800 legacy / 1,500 ledger mutations with 0 violations; earlier 240-case independent fuzz passes; 44/44 healthy parity). Ledger lens: (1) `--force` on the *other* source clears a damaged source's `ledger_damaged` latch and owed maintenance; (2) an undecodable UTF-8 JSON column loses that row's readable activity anchor. State lens: (3) a dangling state symlink is classified absent, so an unforced run makes requests; (4) the timestamp-salvage scan stops after 64 invalid candidates and misses a valid anchor; (5) the damaged-state path ignores historical (non-refresh) CPD ledger activity as an anchor. The workflow automatically started Sonnet fix round 1 with all five, followed by a two-lens re-check.
- **Refresh fix round 1** fixed all five findings (dangling-symlink state is damaged; salvage tries every candidate in the bounded buffer; damaged-state anchors include historical ledger activity; `--force` clears only unblocked sources and the gate keeps maintenance owed; undecodable UTF-8 cells read as unreadable without discarding readable instants), plus an adjacent bug (a `ledger_failed` latch was saved with maintenance false). 67 regression failures on the prior code.
- **Round-1 re-checks (GPT 6.1 Sol, both lenses): FAIL, now on gate lifecycle rather than value permutations.** All suites pass (322 focused, 1,065 full, 73 scheduler, 99 ops on both interpreters). (a) The under-lock reload replaces a preflight `ledger_damaged` verdict, so a planning exception seen in preflight is forgotten and requests proceed. (b) When the requested source is not due, or a backup fails first, damage on the *unrequested* source is not persisted. (c) A row whose `source_id` disagrees with its signature attributes damage to one source only, and reconciliation then lets it clear the other source's latch and anchor. Fix round 2 (the workflow's last automatic round) received these with the structural rule: compute the gate verdict once, persist safeguards for all blocked sources under the lock before any early return, keep blocked sources blocked for the whole invocation, and treat ownership ambiguity as blocking both sources.
- **Fix round 2 and final checks of `wf_74d47f0e-2ca` (completed 2026-10-19 ~11:40Z).** Round 2 attributes damage to both sources when a row's `source_id` disagrees with its signature, and latches any source whose trusted state names an invalid row. It persists safeguards for all blocked sources before not-due returns and backups, and carries preflight blocks through the locked reload. 30 failing-first regressions; 334 focused, **1,077 full**, 73 scheduler and 99 ops tests OK on both interpreters; the ledger fuzz reports 140 problems on reverted code and 0 on fixed. The final two-lens check still **FAILED** on three narrow implementation defects: (1) inner reconciliation handlers swallow unexpected parser/type errors, so Gate B never latches them; (2) duplicate JSON keys in a state file override safeguards before validation; (3) legacy validation accepts non-v4 UUIDs, which the app never writes. Both checkers hit disk-exhaustion I/O errors in concurrent runs and passed on sequential reruns.
- **Disk.** Free space was 3.4 GiB. The coordinator removed 16 bulky `repo`/`project`/`current`/`round1` copies (190 MB+ each) from this execution's own `/tmp/cva-check*` scratch directories, keeping all scripts and logs and freeing 3,158 MiB (6.4 GiB free). Nothing outside this execution's scratch was touched.
- **Round 3 `wf_30f46c41-44d`** (Sonnet 5.5 fix, two-lens GPT 6.1 Sol re-check, one bounded follow-up) targets those three defects. Agents run suites sequentially and clean up their own scratch copies.
- **Round 3 coder** (Sonnet 5.5): unexpected reconciliation exceptions now reach the gated boundary (`ledger_damaged`, 40 injected-exception cases); duplicate JSON names, including escaped equivalents, are rejected at decode time for state files and for ledger signatures/cursors; every state run id must be UUID4. **First round-3 check (GPT 6.1 Sol, lens 2): FAIL** on three more *inner* `except Exception` handlers that swallow injected internal failures: incremental-evidence recovery (~1494), the crimes planner's signature fallback (~2348), and conservative recovery reading the ledger (~1382/2060). Suites are green (352 focused, 1,095 full, 73 scheduler, 99 ops on both interpreters), parity holds 44/44, the 69 golden observations pass, and the live-v1 shape is accepted. These are fault-injection findings, not data permutations. The structural answer is a complete audit of every broad exception handler in `refresh.py`.
- **Second round-3 check (lens 1): FAIL** on one missed identifier: `cpd.last_check_scope.coverage_run_id` is not UUID4-validated, so a version-nibble change clears a no-work cooldown and a request follows. Everything else verified: 421 duplicate-containing documents, 324 malformed-UUID states, 12 canonicalization layouts; the live-v1 shape is legacy-valid; parity 44/44.
- **Coordinator decision (12:28Z).** Workflow `wf_30f46c41-44d` was stopped before its narrow follow-up coder edited anything (transcript shows Bash only; owned files unchanged since 07:04 local). It is replaced by systematic lane `wf_e95f49c9-392`: audit all ~31 broad exception handlers in `refresh.py` (remove, narrow, or a documented boundary that persists a blocking verdict); audit every persisted state identifier for UUID4; add a seeded fault-injection harness across all preflight/gate/reconcile/recover/plan/reload helpers and cross-module calls; fix the four known findings and correct the golden fixture's `"x"` run id to a valid absent UUID4. Two GPT 6.1 Sol lenses (handler completeness; identifier completeness and parity) and one bounded follow-up.

## 2026-10-19 (afternoon): refresh hardening continuation — release candidate not yet frozen

Status: **NOT_READY_TO_PUBLISH.** Nothing committed, pushed or released in this entry. The launchd job is still disabled and not loaded (`launchctl print-disabled gui/501` → disabled). No live collection, scheduler change, deployment or paid service was used.

- **`wf_e95f49c9-392` outcome.** Its single fix agent (Sonnet 5.5) stopped at 12:47Z without returning. It worked in a `/tmp` copy that no longer exists. Its only repository write was a partial, unverified `InjectionCase` harness in `tests/test_refresh_integrity.py`, which failed 10 tests. `refresh.py` was unchanged by it. I did not use its result; I verified the four known issues independently instead.
- **Fresh TS gates on the working tree (16:30Z, before any change in this entry):** vitest 784/784 (39 files), `tsc --noEmit` exit 0, isolated `vite build --outDir /tmp/...` exit 0 (only the existing >500 kB chunk warning).
- **Round 1 (Opus 5.5 coder, transcript-verified).**
  - Classified all 31 broad handlers in `refresh.py`; 17 broad handlers remain, pinned by `HANDLER_TABLE`/`HandlerTableTests`.
  - Fixed the incremental-evidence, crimes-signature-fallback and conservative-state swallows with failing-first tests.
  - `cpd.last_check_scope.coverage_run_id` is now UUID4-validated, and every persisted run-id field is audited.
  - The golden fixture's `"x"` run id is now a valid absent UUID4.
  - The `InjectionCase` harness was repaired and is green.
- **Round 1 independent check (GPT 6.1 Sol, two lenses, transcript-verified): FAIL.** Both lenses reproduced, on 3.9 and 3.12, a Gate A verdict lost on the locked reread (a request followed without `--force`). They also reproduced a harness blind spot, a recheck reader swallow, success-path readback swallows, and `_has_incremental_evidence` `RecursionError → True` erasing a `schema_changed` latch. The identifier fuzz, the 69-observation healthy parity and the live-v1 legacy shape passed.
- **Coordinator design decision (Gate A).** A Gate A verdict is a deterministic function of the state file's bytes. An internal error while judging the file propagates before any write or request. A preflight/locked disagreement on identical bytes raises `RefreshError(state_unstable)`. Content verdicts stay force-clearable and are never routed through `_latch_ledger_damage`.
- **Rounds 2–3 (Opus 5.5 coder):** fixed the five findings above plus three follow-ups:
  - N1: a validated crime-bound conversion was swallowed.
  - N2: a missing or untrusted success-path ledger row saved phantom success.
  - N3: the `cpd_incremental` evidence decoder guessed False.

  Lifecycle lens (GPT 6.1 Sol): **PASS**. Focused 578, full 1,161 (1 skip), ops 99 (1 skip), OK on both interpreters. The handler lens's round-3 check was refused once by the GPT API ("possible cybersecurity risk"). When rerun with neutral QA wording it confirmed N1/N2 fixed, but reproduced three post-collector blockers: a recheck JSON reader at `recheck.py:~390`, a completed-date reader at `recheck.py:~165`, and recheck counter conversion at `refresh.py:~3771`, which skips maintenance after commits.
- **Round 4 (running, `wf_e0283c86-072`).** This is a structural fix rather than another instance fix:
  - Validate-then-convert for every handler, broad or narrow, in `recheck.py` and the post-request part of `refresh.py`.
  - One outer post-commit invariant: maintenance owed, no success, saved verdict.
  - A harness extension with successful recheck/incremental baselines and injection after the collector returns.

  Both GPT lenses re-check it once. If new blockers still appear after it, the coordinator stops and asks the owner instead of looping.
- **Only skip** in every full/ops run: `test_nginx_1_28_runtime_headers_and_cache_preservation`, skipped with "nginx:1.28.0 image not available locally". It is an environment prerequisite, reported and not concealed.
- **Path audit (read-only, Sonnet 5.5).** No secrets, VINs, plates, databases or build output were found. `.gitignore` covers `data/`, `dist/`, `*.sqlite*` and `.env*`. A private session-transcript path in this file was redacted. `.env.example`, `tests/server/config.test.ts` and `tests/ops/test_deploy_and_smoke.py` are release-readiness work outside the CPD scope, so they will go in a separate commit. `RALPH_GOAL.md` stays uncommitted pending an owner decision.

Restart: `cd ~/Documents/chicago_stolen_car && git status --short && launchctl print-disabled gui/501 | grep atlas`. Then read the `wf_e0283c86-072` journal. Next task: if both lenses pass, rerun all gates on the frozen tree, make explicit-path commits, push, run matching-SHA CI and do the whole-candidate review.

## 2026-10-20: release candidate frozen, verified and reviewed (still NOT_READY_TO_PUBLISH)

**Round 4 outcome (`wf_e0283c86-072`, then `wf_1e991c06-92f`).**
- The Opus 5.5 coder fixed P1–P3 and the class behind them:
  - validate-then-convert in `recheck.py`;
  - `refresh._CommitGuard`, which keeps maintenance owed, saves a ledger verdict and preserves the original fault after any commit;
  - successful recheck and incremental InjectionCase baselines with post-collector injection.
- GPT 6.1 Sol hit its token limit, so both GPT checkers stalled from 00:19Z. The owner then directed the `cpa` **claude** profile: reviewer `claude-opus-5-5` high, coder `claude-sonnet-5-5` medium.
- Two Opus 5.5 lenses (transcript-verified; Bash/Write only, no Skill/Agent; writes only in `/tmp`) both returned **PASS** with non-blocking findings only.
  - Post-collector matrix: 45/45.
  - About 13k independent sweep runs per interpreter.
  - Interrupt sweep: 314/314.
  - Mutants: 7 of 9 killed; the 2 survivors are redundant code.
  - Healthy parity is unchanged, and live-v1 state stays legacy-valid.

**Commits (explicit paths, no force, no history rewrite), pushed to `origin/feat/cpd-rolling-heatmaps`:**
- `ee6f7e1` release candidate (26 paths);
- `a55cc51` `.env.example`/config test/deploy smoke readiness;
- `7d4668c` Linux zero-padding fix.

`RALPH_GOAL.md` stays untracked (owner decision). `ACCEPTANCE.md` is committed with this entry.

**CI.**
- Run 39385292363 on `a55cc51` **failed** 2 of 1,179 tests. glibc `strftime("%Y")` does not zero-pad years below 1000, which broke the `_format_instant`/`day_iso` canonical round trip on Linux. macOS pads, so local runs passed.
- Fixed in `7d4668c` with explicit field formatting.
- Run 39387248569 on `7d4668c`: **success**. Covered: npm ci/audit 0 vulnerabilities, vitest and build, Linux CPython 3.12.15 1,179 OK and ops 99 OK (one skip each), Playwright 28 passed, release smoke, Docker image and runtime guards.

**Local gates (sequential, no I/O errors).**

| Commit | Gate | Result |
| --- | --- | --- |
| `a55cc51` | `npm audit` | 0 |
| `a55cc51` | vitest | 784/784 |
| `a55cc51` | `tsc` | 0 |
| `a55cc51` | isolated build | 0 |
| `7d4668c` | Python 3.12.14 | 1,179 OK, ops 99 OK |
| `7d4668c` | Python 3.9.6 | 1,179 OK, ops 99 OK |

Vitest was re-run 784/784 after the `.env.example` comment edit. The only skip anywhere, local or CI, is `test_nginx_1_28_runtime_headers_and_cache_preservation` ("nginx:1.28.0 image not available locally"). The Nginx ingress runtime test has therefore not executed on this candidate.

**Real-copy gates on `7d4668c`.** Private snapshot2 of 2026-10-16: 694,047 events, 26 runs.
- **WAL-mode snapshot.** The snapshot itself has been in WAL mode without sidecars since 2026-10-17 00:59 (an earlier session's server). The read-only gates correctly refused it: `wal_sidecar_missing`, and then `open_failed` on a stray `-shm`.
- **Rollback copy.** A private copy was switched to the rollback journal (quick_check ok) and its stray `-shm` from that switch removed. The copy and the companion state copy were byte-identical before and after all dry runs, with no sidecars created.
- `quality`: pass, 9/9 invariants, 3 warning checks, raw 694,047.
- Incremental dry run, with and without the private live state copy: `planned`, algorithm `batch_any_baseline_v2`, **resumes_incomplete_run=true, blocked=false**, writes_performed=false. `maintenance_pending` is false with the legacy-v1 state and true without a state file (conservative).
- Default dry run: crimes and CPD due, no writes.
- Owned servers, stopped by their own PIDs: local Playwright 28/28 plus release smoke pass; real-copy API reconciliation **pass**, 32 cases, 0 failures.
- **Restore drill** from the scheduler's pre-write backup `…151209Z-109dab04`:
  - Verify passed before and after the restore, and the SHA is identical.
  - Newer-state, lost-state and default plans: rc 0, and the dry run created no state file.
  - The restored quality check passed.
  - Public ids and totals are identical to the snapshot on three populations. CPD differs by exactly the 2,015 rows of e0d815ba.
  - The drill's `exit=127` lines are `wait` on non-child PIDs. Both servers were confirmed gone and their ports free.

**Independent whole-candidate review (`wf_e0d27435-94f`, `5c329c1..a55cc51`).**
- Three Claude Opus 5.5 reviewers (ingestion; server/API contract; ops/docs/privacy) found **0 release-blocking** and 15 non-blocking findings, so no skeptic stage was needed.
- The factual doc findings are corrected in this commit:
  - the RELEASE review history and heading;
  - stale PLAN/SOURCES claims (live run e0d815ba, disabled job, superseded two-old-page wording);
  - the README scheduler suspend/resume recipe;
  - a note that `quality` checks the ledger far less strictly than Gate B;
  - a `.env.example` warning that Compose reads `.env` with different defaults;
  - unrelated host-workload names and PIDs removed from earlier entries.
- Remaining non-blocking limitations are listed in `ACCEPTANCE.md` §9.3.
- **Post-range review (`wf_73bbecfd-a72`, two Claude Opus 5.5 reviewers, before this commit): 0 release-blocking.**
  - Code: `_format_instant` fuzzed over the parser's full range and `day_iso` over every day from 0001 to 9999 on both interpreters; byte-identical to the old output for years 1000+, zero-padded for 1–999. Non-blocking: `day_iso` is non-canonical outside 0001–9999, which predates the fix and is unreachable from real dates.
  - Docs: every factual claim was spot-checked against compose.yaml, `cpd_scheduler.py status`, the launchctl forms and the quality-vs-Gate-B checks, with no overclaim. The one wording point (this review was described as done before it finished) is corrected here.
  - An earlier attempt at this review was stopped by the owner before it reported and is not counted.

**Not performed, as instructed.** No launchd re-enable (the label is still `disabled`), no live collection, no deployment or paid service. Nothing was listening on :3001 during these checks.

**Awaiting owner authorization or decision:**
1. Starting Docker Desktop locally to pull `nginx:1.28.0` and run the Nginx runtime test. Starting it also restarts an unrelated project's container. Alternatively, approve adding a `docker pull nginx:1.28.0` step to CI.
2. The paired backend release and scheduler re-enable, followed by the first reviewed live incremental tick (OPS-12/13 live, OPS-17, GAP-07).
3. CLAUDE.md commit-trailer rule (`Claude Fable 5`) versus actual-model trailers.
4. Whether `RALPH_GOAL.md` is versioned.

Restart: `cd ~/Documents/chicago_stolen_car && git status --short && git log --oneline -5 && launchctl print-disabled gui/501 | grep atlas && gh run list --branch feat/cpd-rolling-heatmaps --limit 3`. Next task: on owner approval, run the Nginx runtime test on the head commit. Then the paired release and re-enable on normal cadence without `--force`, and record the first reviewed tick.

**Dependency advisory after the docs commit (2026-10-20).** CI run 39532075858 on `4382000` failed only at `npm audit`. A newly published high advisory affects `vite <=6.4.3` through `launch-editor` (GHSA-698v-4r3x-3vcv, GHSA-r825-w8mm-5pxw, GHSA-587h-7wmj-h5pm). It hits the dev server's open-in-editor path, not the production server or the built client. The same audit had passed at 07:15Z and 07:33Z. Fix: a targeted patch bump to `vite 6.4.4` (published 2026-10-06), not `npm audit fix`. The lockfile diff touches only vite's version, resolved URL and integrity. The `package.json` floor moved to `^6.4.4`. Local results after `npm ci`: audit 0 vulnerabilities; vitest 784/784; `tsc` 0; isolated build OK; Playwright 28/28 and release smoke pass on the new build (owned server, synthetic DB). The matching-SHA CI result is in the next entry.

**Matching-SHA CI on `ed1b952` (run 39532284334): success.**
- npm ci and `npm audit`: 0 vulnerabilities.
- `npm test` and `npm run build`: passed.
- Linux CPython 3.12.15: 1,179 OK and ops 99 OK, one skip each (the nginx 1.28 runtime test, image not available).
- Playwright: 28 passed. Release smoke: passed.
- Docker image build and all runtime guards: passed, 0 vulnerabilities in the image.

The commit after it, the one adding this entry, is documentation-only. Release status stays **NOT_READY_TO_PUBLISH**. The remaining gates await owner authorization: the Nginx runtime test (needs Docker Desktop started, which also restarts an unrelated container, or a CI image-pull step), then the paired release and scheduler re-enable, then the first reviewed live incremental tick.

## 2026-10-20/21: Nginx ingress runtime test enabled in CI (owner-approved limited actions)

Status: **NOT_READY_TO_PUBLISH.** Approved scope: CI and tests, the CLAUDE.md trailer rule, and docs on the feature branch. Not done, as instructed: no local Docker Desktop start, no deployment, no scheduler re-enable, no live collection, no production change, no merge. `RALPH_GOAL.md` stays local.

**Commits on `feat/cpd-rolling-heatmaps`:**
- `e290740` ci: pull `nginx:1.28.0` before the Python suites. Set `CVA_REQUIRE_NGINX_RUNTIME=1` so a missing docker CLI, an unresponsive daemon or a missing image fails the test instead of skipping it. The local default skip is unchanged.
- `4110850` CLAUDE.md: commit trailers must name the model actually used; the fixed "Claude Fable 5" rule is gone.
- `c3581eb` test: `DockerCallBoundsTests` runs the real nginx test in process against stand-ins, and inherited the CI variable. It now pins the variable, with two new required-mode cases: a hung daemon and a missing image each fail.

**CI:**
- Run 39534962627 on `4110850`: **failure**.
  - The image pulled (digest `sha256:552e7481…c609`), and the nginx runtime test reported **ok**.
  - The only failure was the stand-in skip expectation above. That is a genuine test-isolation defect, not an ingress defect.
- Run 39535911037 on `c3581eb`: **success**.
  - Nginx runtime test **ok** in both the full and the ops discovery runs.
  - Python 1,181 + 99 OK with **0 skipped**.
  - Playwright 28 passed; release smoke and Docker guards passed; audit 0 vulnerabilities.

**Local results:**
- Before the fix (Docker not running): the nginx test skipped without the variable and failed when the variable was set, on Python 3.12 and 3.9.
- After the fix: `DockerCallBoundsTests` passed on both interpreters, with and without the variable.
- Full suite 1,181 tests, 1 skip on each interpreter; ops suite 99 tests on each.

**Docker note:**
- Docker Desktop was found running from 21:56:07 CDT (02:56Z), during the local suite runs. No command in this session started it; the only Docker calls were the tests' bounded `docker image inspect/create/start/rm`.
- It brought up two unrelated containers. It was left as found and not stopped.
- With the daemon up, the 3.9 ops run executed the nginx test locally; it **passed** against the same image digest. CI remains the authorized evidence.

**Review (`wf_46ec0f8b-4dc`, Claude Opus 5.5, `865e04e..c3581eb`): 0 release-blocking.**
- Confirmed:
  - Both discovery runs inherit the variable.
  - All three prerequisite branches fail when required.
  - The stand-ins restore `os.environ`.
  - Nothing under deploy/, the Dockerfile, compose.yaml or server code changed.
- Two non-blocking points were addressed in the next commit:
  - The image is pinned by digest (`nginx:1.28.0@sha256:552e…c609`) in CI and in the test.
  - The CLAUDE.md trailer rule now says to name the model that wrote all of a change, add one trailer per contributing model, and use real names, including non-Claude models.
- Matching-SHA CI for that commit is recorded below.

**Remaining blockers (owner authorization required):** the paired backend release, the scheduler re-enable and first reviewed live incremental tick, the merge into the production branch, and the public hosting decisions.

Restart: `cd ~/Documents/chicago_stolen_car && git log --oneline -5 && gh run list --branch feat/cpd-rolling-heatmaps --limit 3 && launchctl print-disabled gui/501 | grep atlas`. Next task: wait for the owner's authorization of the release and re-enable, then follow the paired-release steps in `docs/RELEASE.md` on normal cadence without `--force`.

**CI on `1db5f4c` (run 39536977254): success.**
- The pinned image pulled (`sha256:552e…c609`), and the Nginx runtime test reported **ok** in both discovery runs.
- Python 1,181 + 99 OK, **0 skipped**.
- Playwright 28 passed; smoke, Docker guards and audit all clean.

**Local results after the pin:** `DockerCallBoundsTests` OK on both interpreters, with and without the variable. The ops suite reported 99 OK with 1 skip; the digest-pinned image reference did not resolve on the daemon that was found running. That is the documented local default, and CI is the authority.

The next commit, which records this entry, is documentation-only. Its CI result is reported in the owner hand-off rather than in this file, to avoid a record-the-record loop.

**CI on `3ffb226` (run 39537880513).**
- Attempt 1 **failed**. One Playwright test, `atlas.spec.ts:2358` ("renders stale map areas inert…"), hit a 5 s wait for a map-area popup that never opened, at `expectSettledPopup`; the other 27 passed.
- The commit changed only ACCEPTANCE.md and PROGRESS.md, and the same test passed on identical code in the previous CI runs.
- A local stress run of that test, 30 repetitions on an owned server with a fresh build of the head, gave **30/30 passed**.
- Attempt 2 (`gh run rerun --failed`) **succeeded**: nginx test ok twice, Python 1,181 + 99 OK, 0 skipped, Playwright 28 passed.
- **Classified as a timing flake**, first observed on 2026-10-21; Playwright `retries: 0` keeps it visible.
- **Known non-blocking item:** harden `expectSettledPopup`'s wait, or investigate popup opening under CI load, if it recurs. It is not changed speculatively here.
