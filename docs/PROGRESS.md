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
