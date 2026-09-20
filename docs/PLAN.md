# Chicago Vehicle Atlas — implementation plan

Created: 2026-09-20. Status: implementation starting; source investigation in progress.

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

## Verification
Unit tests for filtering, schema, normalization, ingestion pagination/checkpoints, privacy-safe serialization, parser failures and unmatched geocodes. Build/typecheck. API smoke tests on real and empty databases. Browser tests for presets/date ranges/heatmap/table/source panel and phone-width overflow. No mock events in the default user experience.

## Model request and session continuity
User requested GPT-6 planning and Opus 5 high-effort coding. Current coordinator identifies as Fable 5; cannot switch itself to GPT-6. Coding delegated using tool model=opus, with high effort requested; provider alias resolution is not independently guaranteed. The environment has ANTHROPIC_MODEL=claude-sonnet-4-6, so a fresh default session may differ. Do not claim unverified model execution.

At each milestone update docs/PROGRESS.md with files, commands, test results, known limitations, and next exact action. Future agents must read CLAUDE.md, this plan, progress, and source research before changing anything. Keep development on build/initial-platform until the initial release is validated. Never force push.
