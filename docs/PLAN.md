# Chicago Vehicle Atlas — implementation plan

Created: 2026-09-20. Completed first release: 2026-09-21. Implementation, local verification and GitHub CI passed; publication and resume details are in docs/PROGRESS.md. Historical theft coverage is 2001–2026. Find My Car's blank ascending traversal has since reached its stop condition, the first page with no dated row, at the dated frontier 2026-09-27 (see the follow-on milestone below; rows dated later are read only by whole-date `recheck --recent` reads, none of which had run by 2026-10-01): its daily tow coverage is continuous only from 2022-11-12 (PVTTOW) and 2024-07-19 (TOW), its undated types are not yet collected, and it is still not a complete historical tow archive.

## Goal
An independent, modern Chicago vehicle-event explorer with an OpenStreetMap basemap, block-level event locations, arbitrary combinations of municipal tow (TOW), private tow (PVTTOW), stolen vehicle (STLVEH), and other source record types; density heatmap; date filters; accessible records table; clear source provenance. Target at least three years of history, preferably more where officially available.

## Non-negotiables
- Use public, authorized endpoints only. Respect robots/access controls, source guidance, and rate limits. Cookies maintain an ordinary anonymous session; they are not a way to obtain a private database.
- Do not promise a full historical database until verified. Operational vehicle search and historical incident records are different datasets.
- Map Tow Block Occurrence (including source spelling Occurence), not impound storage addresses. Preserve unknown/unmapped locations rather than invent coordinates.
- Never publish VINs, license plates, cookies, credentials, raw source responses, or the working database in Git. Public API exposes event-level geography and provenance, not vehicle identifiers.
- Idempotent ingestion, page checkpoints, bounded retries/timeouts, clear incomplete-run status, and schema/parser tests.
- Record type meanings must distinguish official confirmation from inference. Preserve unknown codes.
- Independent project: no police branding or suggestion of official affiliation. Counts are source records, not risk scores or all incidents.

## Architecture
- Vite + React + TypeScript frontend, Leaflet/OpenStreetMap, responsive light/dark styling.
- Node >=22.13 API using Express and built-in node:sqlite; parameterized queries, capped results, server-side filtering and grid aggregation.
- Python >=3.9 collector sharing SQLite schema with the API. Official Chicago Socrata historical motor vehicle theft records supplement Find My Car; original source remains distinguishable.
- Local data under ignored data/. No external paid service, authentication, or cloud deployment required.
- API contract in docs/API.md. Shared schema/types in shared/. Frontend and backend development may proceed independently against that contract.

## Milestones (commit and push after each completed milestone)
1. Planning and repository foundation: this plan, API contract, .gitignore, CLAUDE.md, progress log, private GitHub repository.
2. Data layer: verified source research, normalized SQLite schema, historical ingestion, Find My Car adapter where reachable, conservative location resolution, ingestion tests.
3. Website: map/heatmap, record-type presets and individual toggles, date/block/source filters, summary counts, monthly chart, paginated record table, source/methodology panel and honest empty/error states.
4. Integration and verification: fetch actual historical data, exercise live API and UI, mobile/desktop browser tests, production build, test suite and CI, operational README, final progress snapshot and push.

## Data research gates
- Investigate the supplied CPD Search and blank Results URLs, anonymous session state and page links. Capture only structural findings in docs/SOURCES.md.
- Verify retention and full-result limits. If CPD is blocked/unavailable, implement a tested adapter only against verified structures or saved user-provided exports, not invented HTML.
- Verify official historical theft dataset and fields; fetch at least three years if reachable, extend to five by default if economical.
- Towed vehicle open-data feeds may only represent vehicles still held and may contain pound rather than occurrence locations; never silently map those as tow origins.
- If tow history cannot be acquired publicly, explicitly document the gap and a future official data/FOIA request path.

## Approved data semantics and collection sequence
- Historical thefts first: use the verified official crime dataset for a five-year target (at least three years required for release), with fixed run date bounds and stable keyset pagination. The observed 106,190 records are a sizing estimate, never a hard-coded expected count. Document the upstream seven-day delay and distinguish theft reports/attempts from completed thefts.
- CPD is a bounded, explicitly partial supplement initially. Require an explicit page/request budget, modest sequential requests, timeouts and bounded backoff; do not launch the roughly 27,868-request blank-search crawl by default. Preserve filters/sort on every request. Missing STLVEH Tow Date stays null; YEAR is never an event-year filter. Three-year theft coverage does not establish three-year tow coverage.
- Preserve every distinct source record and internal provenance. Within each source, upsert by verified stable source identity; do not collapse multiple vehicles merely because they share a case number. If CPD lacks a verified unique ID, document/test a deterministic source-row identity and its collision limits; keep any sensitive identity material private.
- Default analytics suppress only CPD STLVEH rows whose nonempty, conservatively normalized RD number exactly matches a loaded official motor-vehicle-theft case number. Never fuzzy-match dates, vehicles or locations; never suppress TOW/PVTTOW/other types. Normalize case and surrounding whitespace only unless further transformations are verified. Store/recompute links as either source changes, including corrections that invalidate a link. Apply suppression before user filters; retain both source rows and expose an explicit raw-record view. These remain record counts, not guaranteed unique crimes or vehicles; even exact case matches can involve multiple vehicles.
- Each import run persists source, query/schema version, fixed bounds, pagination/sort parameters, request budget, run ID, cursor/next request, counts and status. Commit each page's upserts and checkpoint atomically. Resume the same run/query, replay a committed boundary page idempotently, and reject incompatible resume settings. A deliberate refresh creates a new run from the beginning; an exhausted old checkpoint is not a refresh. Changed schemas fail visibly without advancing the checkpoint.
- Publish committed batches only with explicit partial status and loaded bounds. A budget stop, crash or failed refresh is not complete; expose latest attempt separately from last completed run. For shifting CPD offset pages, replay overlap and explain residual skips; reaching the final page means traversal complete, not a complete historical archive or a consistent snapshot. Only a successful, appropriately scoped authoritative reconciliation may infer absence/deletion; partial runs must never expire unseen rows wholesale.
- Retain observation history separately from operational freshness. Track last-seen timestamps and a documented, configurable freshness TTL for CPD observations. Expired observations are stale even if no collector has run since expiry. Neither a recent observation nor a theft report establishes that a vehicle is currently missing/held. Never label retained stale rows as current; current-status claims remain unsupported. Historical event dates and refresh/observation timestamps are distinct.
- Normalize CPD occurrence addresses to hundred-block text before any public serialization or block lookup. Only official block-level crime coordinates or local block-centroids may be mapped; never precise CPD addresses or pound/storage coordinates. Unknown/ambiguous blocks remain unmapped. Keep VINs, plates, case/inventory identifiers, raw pages, cookies and databases out of Git and public API; use an explicit public-field allowlist and sanitized errors/logs.

## Verification
Unit tests for filtering, schema, normalization, ingestion pagination/checkpoints, privacy-safe serialization, parser failures and unmatched geocodes. Add fixtures for cross-source exact-case suppression and correction/unlinking, multiple vehicles per case, filtered analytics versus raw records, null dates, TTL expiry without refresh, partial/failed runs, interrupted page transactions and checkpoint replay. Assert summary/table/map use identical view/filter semantics and heatmaps aggregate all matching mapped rows. Build/typecheck. API smoke tests on real and empty databases. Browser tests for presets/date ranges/heatmap/table/source panel and phone-width overflow. Verify actual loaded historical date bounds and gaps, not just upstream counts. No mock events in the default user experience.

## Follow-on milestone: source verification and collection safety (2026-09-21)

Implemented and locally verified; publication is recorded in PROGRESS.md. Two live audit runs were recorded: the first failed closed on an FRGNREC source fault, the second completed all twelve checks with the identical command. The fault is intermittent upstream behavior, documented in SOURCES.md. A passing audit certifies that the planned requests succeeded, never that either archive is complete. The bounded scope addresses the user's source-coverage concern before expanding collection:
- Recheck official source metadata and live aggregate/search counts; distinguish upstream advertised results from locally retained rows and from analytics counts.
- Add a repeatable, read-only source-audit command with a fixed 12-request scope (blank CPD page, ten observed type pages, one crime aggregate), sequential access, bounded attempts, sanitized aggregate JSON, observation timestamps, query/parser provenance, and synthetic regressions. It must not connect to the database, import events, create a missing database, mutate checkpoints, or certify historical completeness. Compare this upstream report with the existing stored-data API separately; no live upstream counts enter the dashboard in this milestone.
- Verify type-filter responses and pagination/end-of-results evidence before any CPD batch is committed. Changed or contradictory pages must fail visibly, not become successful traversal completion.
- Preserve newly observed unknown codes without inventing labels. Neither the six dropdown codes nor the ten codes found in saved research constitute a proven exhaustive inventory.
- Document the actual dated CPD coverage, the limits of resuming earlier per-type runs, and the next collection gate. Do not launch the full CPD crawl, provision hosting, or introduce automatic refresh under this milestone.
- Run full Python/TypeScript suites and build, inspect real source responses using aggregate-only output, verify audit database immutability, then commit/push the completed milestone.

## Follow-on milestone: full Find My Car historical traversal (2026-09-21)

The gate above is now lifted by explicit user instruction: collect the whole Find My Car archive, all record types, not a bounded sample. Probing first overturned an assumption recorded in this repository — the blank search is a historical archive reaching back to **1991-08-29**, not only a list of vehicles currently held, so the traversal is worth its cost. Evidence and measurements are in SOURCES.md. That bound is one CTYTAG row: measured 2026-10-01, the loaded rows are continuous by day only from 2022-11-12 for PVTTOW and 2024-07-19 for TOW.

- Traverse the blank search, which returns every record type in one pass and needs no per-type interleaving. This sidesteps the unimplemented scope-aware per-type resume rather than requiring it: a blank run is the newest resumable run and resumes cleanly.
- Traverse **ascending** by tow date. Under offset pagination a descending crawl lasting days re-reads and skips rows continuously as new tows shift the archive down; ascending, new rows append past the end. Sort direction joins the query signature, so resuming an ascending run as descending is rejected as a `ResumeMismatch`, not silently accepted. That holds inside the dated range only: the source lists undated rows last, so past the dated rows every new dated tow lands ahead of the traversal and shifts the undated tail (SOURCES.md, 2026-09-30).
- Keep the project's two-second delay, bounded retries and per-page atomic checkpoints. Roughly **27,880 requests over about 41 hours**; page size is fixed at 20 and cannot be raised. (That duration was wrong: page cost grows with offset depth, and the dated part alone, about 12,200 pages, ran 2026-09-21 to 2026-09-27 with pauses.) Run it in bounded chunks under a supervising driver that stops outright on a schema change or access denial.
- Reaching the last page still means traversal complete, never a consistent snapshot or a certified-complete archive. Residual skips stay reported. Publication rules, suppression and privacy handling are unchanged; no pound addresses and no bulk geocoding.
- On completion: geocode, verify actual loaded date bounds against the advertised count, and record both in PROGRESS.md.
- Status 2026-10-01: the traversal stopped at the dated boundary on 2026-09-27; its first all-undated page was 12,184 and the 12,205 in its stop line is the last committed page. That is a stop condition, not completeness: 17 rebuild-affected dates were still unverified and 47 skipped pages not re-read at the 2026-10-01 dry run, nothing dated after 2026-09-27 had been collected by the traversal (the undated-tail pass cannot reach it; `recheck --recent` reads those dates a whole date at a time), and the undated tail is uncollected. The 2026-10-01 crimes re-import (448,171 rows seen, loaded to 2026-09-21) and the geocode pass (706 Find My Car rows assigned) are recorded in SOURCES.md. Next steps and their order are in PROGRESS.md.

## Model request and session continuity
The initial request was GPT-6 planning and Opus 5 high-effort coding; the 2026-09-21 continuation requests GPT-6 high planning and Opus 5 **xhigh** coding. The coordinator identifies as Fable 5 and cannot switch itself to GPT-6. The initial generic `model=opus` alias resolved incorrectly and was abandoned. Use exact CLI model selections (`--model gpt-6-astra --effort high`, `--model claude-opus-5 --effort xhigh` for this continuation), and inspect result metadata before reporting execution. A model string in gateway metadata is not independent verification of the underlying provider. Environment/default aliases may differ on a fresh session. Do not claim unverified model execution.

At each milestone update docs/PROGRESS.md with files, commands, test results, known limitations, and next exact action. Future agents must read CLAUDE.md, this plan, progress, and source research before changing anything. Keep development on build/initial-platform until the initial release is validated. Never force push.

## Follow-on milestone: map-first design and local quality (2026-10-08)

The user requested improved website design and continued data-quality work. The implementation plan and design critique are in `docs/DESIGN.md`.

- Recompose the existing UI around the map, with a visible h1, compact selection/source-wide coverage, accessible native-modal phone filters, a single-entry keyboard monthly chart, bounded records and reachable full methodology. Preserve all filter, source, sampling and privacy semantics.
- Fix TSX test discovery and add synthetic deterministic browser regressions. Validate retained category colors and inspect actual light/dark/phone screenshots, rather than calling a passing build visual verification.
- Add a bounded, aggregate-only, read-only local quality command, with conservative mapping-reason counts, invariant checks, deterministic timestamps, sanitized errors, privacy tests and explicit complete/incomplete outcomes. It must never initialize/recover/write the database or contact sources.
- Keep the API contract, shared schema, map sampling, read memo and collection behavior unchanged. No unsupported geocoding or archival-completeness/current-status claims.
- Defer long external collection while the laptop is on low battery. The current copy has zero rows simply awaiting geocode; a rerun alone is not a mapping improvement. Revisit source refresh only on mains power with the lid open.
- Independently review the actual diff, run all suites and live verification, update progress/source evidence, then commit/push the completed milestone on the non-default branch. Record the exact gateway routing and transcript IDs without claiming independently verified underlying providers.

## Follow-on milestone: database exploration and analytical views (2026-10-09)

The user requests additional ways to visualize/analyze the existing database, a more modern point-map effect, and richer source/data-kind filtering. Planning runs through the GPT 6.1 Sol-labelled gateway entry at xhigh, implementation through Gemini 3.8 Flash-labelled entry at xhigh, and independent review through GPT 6.1 Sol-labelled entry at low; verify routing metadata without claiming independently verified native providers.

- Plan a bounded, coherent set of analysis views and additive public filters against the actual stored dimensions and their date/time precision. No new collection, fabricated default data, schema migration, paid map/geocoding dependency, risk score or unique-vehicle/current-status inference.
- New selected-composition and analysis totals must apply the same filter/view/suppression semantics as summary, events and map. Do not confuse type facets (which intentionally ignore type selection) with selected composition, or source-wide raw metadata with filtered analytics counts.
- Modernize the point representation while keeping legacy sampled points and full-data heatmap semantics compatible. If full-data aggregates/clusters are added, compute them from every matching mapped row, bound response size honestly, and label area centers as aggregates rather than new event geocodes.
- Provide useful source/data-kind/date/geography controls and visible scope/reset state while preserving the native mobile filter dialog, keyboard/chart-table alternatives, source warnings and privacy allowlists.
- Specify and record the additive API/type contract before parallel backend/frontend coding. Stage against an ignored consistent database copy and explicit preview ports; restart the real changed API by verified PID only after independent review and successful integration.
- Run unit/Python/build/browser/privacy/count-consistency/palette/contrast/performance checks and GitHub CI, update progress and publish the completed milestone on the non-default branch. Actual databases, raw source material, tokens and screenshots remain out of Git.

## Follow-on milestone: publication readiness (2026-10-11)

The implementation/release scope and acceptance gates are in `docs/RELEASE.md`; additive frozen area/weekday semantics are in `docs/API.md`. Preserve the prior milestone rather than rebuild its map engine.

- Recompose the actual-content UI for readable geographic exploration: responsive proportional area marks, shared quantitative legend, selected-area inspector/collapsed area table, visible per-source loaded dates and a source-faceted monthly calendar matrix with full-count table/keyboard alternatives. Correct minimum painted mark sizes; no silent data drops or precise/current-status inference.
- Add explicitly applied geographic bounds and recorded weekdays consistently to all selected endpoints/marginal facets, keeping panning separate from membership, null/none/suppression semantics, stale-response safety and privacy.
- Economically compare original-source aggregates and bounded normalized stratified samples; refresh recent records with overlap and geocode. Add durable daily or true 72-hour refresh tooling with whole-job/source locks, fixed scope, fair recent-date catch-up, hard HTTP/time bounds, cancellation, scoped outcomes and sanitized private state. No reset, deletion inference, full/undated CPD crawl or silent completeness claim.
- Prepare and verify non-root container/private persistent local-volume deployment, production readiness guards, security/cache/404 policy, online backup/restore checks, TLS/ingress templates and synthetic browser/service CI. Exclude sensitive runtime material from Git and container context/image.
- Planning/checking use the requested GPT-labelled gateway entry at xhigh; coding uses the requested Gemini-labelled entry at xhigh. Verify transcript metadata; coordinator identifies as Fable 5 and does not certify native providers from gateway labels.
- Independently review actual changes, run all suites/browser/real-copy reconciliation/palette/contrast/performance/container/source-quality checks, update progress, commit/push the completed milestone and confirm actual GitHub CI. Do not implicitly change public repository visibility, choose a project license, provision paid hosting/domain or install a laptop scheduler.

## Follow-on milestone: seasonal official-area exploration (2026-10-11)

The user requests a more colorful modern interface, animation, precise year/season filters, repaired incomplete-item presentation, official Chicago divisions instead of grid Areas, and continuous logarithmic/percentile yearly heatmaps. The adopted contract and revised design are in `docs/SEASONAL-DISTRICTS.md`, with additive public shapes in `docs/API.md` and `shared/api.ts`.

- Keep one global date/filter state, precise meteorological season/month bounds, explicit cross-year winter, current/custom preset synchronization and per-source loaded-date evidence.
- Default to the official City police polygons (22 numbered districts plus the separate, uninterpreted Source area 31 group) and offer 77 community areas. Count all matching mapped records through one shared polygon predicate, retaining zeros and explicit outside/unmapped accounting. Preserve all legacy map modes, privacy/suppression/bbox/memo semantics and the event schema.
- Use continuous log/empirical-percentile blue scales, exact readouts/table alternatives, truthful counts-not-rates and per-selection rescaling labels. Modernize layout/type/color and short action-responsive/reduced-motion-safe animation without police branding or faux-live tracking.
- Explain genuinely absent source dates/coordinates/vehicle fields and partial retained categories. No fabricated repairs, collection, new geocoder, reset, schema migration or complete-history claim in this application-only milestone.
- Verify private-copy API reconciliation, full unit/Python/browser suites, actual light/dark/phone/desktop/Ubuntu layout, palette/contrast/performance, packaging/security and independent review. Update progress, publish on the non-default feature branch, confirm matching-SHA green CI, and only then release the paired backend/client by verified PID.
