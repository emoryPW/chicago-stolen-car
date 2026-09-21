# Chicago Vehicle Atlas — implementation plan

Created: 2026-09-20. Completed first release: 2026-09-21. Implementation, local verification and GitHub CI passed; publication and resume details are in docs/PROGRESS.md. Historical theft coverage is 2001–2026; CPD tow/other records remain an explicitly partial sample, not a full historical tow archive.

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

The gate above is now lifted by explicit user instruction: collect the whole Find My Car archive, all record types, not a bounded sample. Probing first overturned an assumption recorded in this repository — the blank search is a historical archive reaching back to **1991-08-29**, not only a list of vehicles currently held, so the traversal is worth its cost. Evidence and measurements are in SOURCES.md.

- Traverse the blank search, which returns every record type in one pass and needs no per-type interleaving. This sidesteps the unimplemented scope-aware per-type resume rather than requiring it: a blank run is the newest resumable run and resumes cleanly.
- Traverse **ascending** by tow date. Under offset pagination a descending crawl lasting days re-reads and skips rows continuously as new tows shift the archive down; ascending, new rows append past the end. Sort direction joins the query signature, so resuming an ascending run as descending is rejected as a `ResumeMismatch`, not silently accepted.
- Keep the project's two-second delay, bounded retries and per-page atomic checkpoints. Roughly **27,880 requests over about 41 hours**; page size is fixed at 20 and cannot be raised. Run it in bounded chunks under a supervising driver that stops outright on a schema change or access denial.
- Reaching the last page still means traversal complete, never a consistent snapshot or a certified-complete archive. Residual skips stay reported. Publication rules, suppression and privacy handling are unchanged; no pound addresses and no bulk geocoding.
- On completion: geocode, verify actual loaded date bounds against the advertised count, and record both in PROGRESS.md.

## Model request and session continuity
The initial request was GPT-6 planning and Opus 5 high-effort coding; the 2026-09-21 continuation requests GPT-6 high planning and Opus 5 **xhigh** coding. The coordinator identifies as Fable 5 and cannot switch itself to GPT-6. The initial generic `model=opus` alias resolved incorrectly and was abandoned. Use exact CLI model selections (`--model gpt-6-astra --effort high`, `--model claude-opus-5 --effort xhigh` for this continuation), and inspect result metadata before reporting execution. A model string in gateway metadata is not independent verification of the underlying provider. Environment/default aliases may differ on a fresh session. Do not claim unverified model execution.

At each milestone update docs/PROGRESS.md with files, commands, test results, known limitations, and next exact action. Future agents must read CLAUDE.md, this plan, progress, and source research before changing anything. Keep development on build/initial-platform until the initial release is validated. Never force push.
