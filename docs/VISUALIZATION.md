# Database exploration milestone

Planned 2026-10-09 at baseline `b56f5ac`. User request: more visualizations and analysis of the existing database, a more modern point-map effect, and richer source/data-kind filters. Planning selects the GPT 6.1 Sol-labelled gateway entry at xhigh; coding selects Gemini 3.8 Flash-labelled entry at xhigh; independent review selects GPT 6.1 Sol-labelled entry at low. Gateway/transcript identifiers are verifiable, underlying native provider/version identity is not. The coordinator identifies as Fable 5.

## Chosen scope and design critique

Use existing historical source records only. No collection, geocoding, schema migration, dependency/font/paid-tile additions, hour charts, neighborhood boundary data, risk scoring, unique-vehicle inference, or current missing/held status. Find My Car contains calendar dates, not event times; crime midnight timestamps may include publisher defaults.

Retain the compact civic atlas identity: paper `#FCFCFB`, navy `#122B42`, night `#101B29`, system typography, 8px rhythm, hairline divisions, small corners and measured text contrast. Retain stable type colors and the one-hue count-grid ramp. Sources use labeled facets instead of another categorical palette.

Four meaningful selected-record analysis views:
1. **Composition:** horizontal record-type bars faceted by source; exact counts and shares of the selected source-record population, never the type marginal facet. Tables preserve every unknown code.
2. **Monthly:** source-specific small multiples with shared zero-based count/time axes and explicit known-date/rendered-range denominators.
3. **Weekday:** Monday–Sunday count bars faceted by source, based on recorded calendar dates, not fabricated tow times.
4. **Mapping quality:** source × location-method counts with restrained bars and a complete table; mapping coverage is not historical completeness or location precision.

Show one analysis view at a time, default Monthly, with Chart/Table controls. Do not add four simultaneous dashboard cards or automated causal/percentage-change/rarity findings. Sources describe different populations and collection gaps; zeros mean no retained matching records, not that no incidents occurred.

```text
Desktop
[Masthead]
[280px filters | Selected records / removable scope chips]
[              | Modern map: Areas / Points / Count grid ]
[              | One analysis switcher + Chart / Table   ]
[              | Paginated records / full methodology   ]

Phone
[Masthead / Filters]
[Compact selection]
[Map]
[Analysis view + Chart / Table]
[Bounded records]
[Expandable methodology]
```

Critique/revision: small categories can disappear beside large counts; preserve complete tables, exact readouts and unknown codes rather than implying rarity. Full-city grid coarsening can prevent finer resolution at higher zoom; disclose effective area size rather than suggesting zoom always increases detail. Preserve map-first hierarchy and do not attribute old responses to newly selected filters during reload.

## Frozen additive contract

See the appended milestone sections of `docs/API.md` for the public response shapes. Canonical shared TypeScript DTOs live in `shared/api.ts`; `src/types/api.ts` re-exports for compatibility. Backend owns these files. Existing default points, deterministic sampling, heatmap weights/cell semantics, public event allowlists and global exact-case suppression remain compatible.

Common additions to summary/events/map/analysis:
- `sources=` registered-source ID list, maximum 32 members; omitted means all, empty means none. Legacy `source=` remains exact with its existing empty-as-all behavior; combining either form is 400, even if empty.
- `locations=source,block-centroid,unmapped`; omitted means all, empty means none.
- `dated=all|known|unknown`, default all. Known/non-null and unknown/null refer to event date. Any date bound excludes unknown dates; `dated=unknown` with a bound is 400. The UI clears bounds when selecting unknown and selects known when entering bounds.
- OR within each list, AND across dimensions. Deduplicate/canonicalize. Reject repeated/structured parameters, empty members, unknown source/method values and invalid enums with sanitized 400 responses. Preserve current type normalization/safe unknown codes/date/search/view/paging behavior.
- `summary.byType` remains a marginal facet ignoring only types. New `summary.bySource` ignores only source selection. Neither is selected composition; other filters/view still apply. Explicit empty selections can yield zero selected total with nonzero facets only for the intentionally ignored dimension.

New `/api/analysis` returns fully selected totals, composition by source/type, mapping by source/method, source-split monthly and weekday counts, denominators, counting metadata and warnings. Dates before 2001 remain included in the new full-range monthly view; old summary monthly behavior stays unchanged. Monthly retains at most the latest 600 months up to the current Chicago month and discloses every dated record outside the rendered range. Monthly included + outside-range + undated = total; weekday included + undated = total.

New `/api/map?mode=clusters&zoom=11` returns full-population area aggregates, not clusters of a client sample. Zoom is integer 0–19, default 11; clusters reject `cell`. Base grid degrees: zoom 0–8 `.05`, 9–10 `.02`, 11–12 `.01`, 13–14 `.005`, 15–19 `.002`. Coarsen on a fixed ladder through 10 degrees until the bounding grid guarantees at most 1,200 cells. Never truncate cells or their weights. Return requested/effective sizes, coarsening flag, exact type/source composition and explicit all-matching-mapped scope. Sum of area counts equals map total; each area's type/source counts sum to that count. Centers/keys are public grid-area geometry, not new event geocodes or private record identity.

## Map presentation and interactions

Default client mode **Areas**, alongside **Points** (legacy sample) and **Count grid** (legacy heatmap). Use crisp Canvas circles, quiet separate halos, safe count/composition popups, exact readouts and a size legend. Pure-type fills keep their entity color; mixed areas are neutral. No glow animation or rainbow/risk coloring.

Visible bubble radius is `28 * sqrt(count / maxCount)` so visible data area encodes count. Keep hit targets/halos separate from this quantitative scale; exact count labels only where they fit, with exact tooltip/table values everywhere. Provide a paginated area table and keyboard Show area action. Preserve Leaflet lifecycle, first/manual fit, record focus ring, resize handling, OSM attribution and cleanup. Pan never silently changes filter scope. Effective area size may remain coarsened even when zoomed in because the endpoint covers the full selected population.

## Ownership and implementation order

**Contract/backend coder:** `shared/api.ts`, `src/types/api.ts` compatibility export; `server/validate.ts`, `query.ts`, `meta.ts`, `app.ts`, new `analysis.ts` and `clusters.ts`, `config.ts` optional `DIST_PATH`; backend tests under `tests/server/`. Define shared DTOs first. Use one common filter/suppression builder and synchronous per-response read snapshots. Source-specific warnings follow selected sources even with empty results; selecting no sources removes only source-specific warnings, not general counting/geography caveats. Metadata stays unfiltered/raw where documented.

Derive calendar counts from memoized plain SELECT daily source aggregates, not event-row downloads or SQL clock functions. Derive weekdays via Gregorian/UTC calendar arithmetic only to name calendar dates, not convert local event times. Preserve `server/db.ts` and `cache.ts` memo eligibility, limits and state invalidation; never broaden caching to clock SQL or whole responses. Recompute current-month caps, warning text, TTLs and heartbeats per request. There is one snapshot per response, not a shared transaction across all page requests.

**Frontend coder:** all other `src/` UI/helpers/hooks/tests, `src/types/ui.ts`, stylesheet, and `tests/e2e/atlas.spec.ts`. Source checkboxes, mapping choices plus Mapped/Unmapped shortcuts, datedness, All/None and active chips. Crime reports / Find My Car tows presets alter only their labeled source/type dimensions. Preserve debounce, pagination reset, native phone focus handling, unknown/zero types and all-date defaults. Calendar presets use America/Chicago, with Feb-29 anniversary clamped to Feb-28. Update source inclusion in backfill/undated helpers. Pair raw metadata mapping counts with `source.count`; show analytics contribution separately.

Add AnalysisPanel and analysis helpers, source-faceted trends, clear included/excluded counts, Chart/Table alternatives, keyboard readouts and meaningful empty/error/retry states. Fetch analysis once per valid filter key, not for zoom/pagination. Retain response filter keys so old data is labeled updating; disable stale interactions and clear stale data on errors. No silent sampling or misleading facet denominators.

**Coordinator:** `docs/API.md`, `VISUALIZATION.md`, `PLAN.md`, `PROGRESS.md`, deployment/verification/publication. Preserve simultaneous disjoint edits and inspect current git status before changes. No worker commits, real DB writes, API restart or upstream request during coding.

## Preview, release and rollback

Existing API/app remains on port 3001 during coding. Private preview database: `data/research/visualization-2026-10-09/preview.sqlite`; candidate build: `data/research/visualization-2026-10-09/candidate-build`. New optional `DIST_PATH` permits the preview API on port 3002 to serve that build without overwriting production. Explicit `DATABASE_PATH` is mandatory for preview.

After independent low-effort review, fixed findings, preview acceptance and CI, release changed backend and client together. Verify the actual listener PID/command/database before stopping it; never use remembered PIDs or pattern kills. Preserve the previous backend/client pair for rollback; no schema/data restoration is needed. Stop preview processes by tracked task/PID. Commit/push only source/tests/docs/configuration on `build/initial-platform`; all runtime data, snapshots, tokens, responses and screenshots remain ignored.

## Acceptance

- All selected endpoint totals agree on unchanged data: summary = events = analysis; map = mapped summary. Composition/mapping/weekday/monthly counts reconcile with explicit denominators. Facets keep their documented marginal semantics.
- Source subsets/All/None, types/unknowns, mapping/date combinations, search/date bounds, repeated/conflicting/invalid params, pre-2001, leap/midnight/month boundaries and >600-month omissions have synthetic tests. Preserve global suppression, multiple vehicles/correction unlinking and never suppress tows.
- Cluster weights are complete beyond 3,000 records, capped by resolution rather than dropped, deterministic at negative/exact-boundary coordinates and every zoom band; empty/unmapped scopes work. Bubble area ratios are tested separately from hit targets.
- New endpoints have explicit privacy allowlists/sentinels and same/external-connection cache/snapshot/clock regressions. API sample/grid regressions remain intact. No schema, dependency or collector changes.
- Coherent synthetic browser fixtures replace inconsistent presentation counts. Test source/preset/chip/date conflicts, loading/abort/out-of-order/empty/error/retry, chart/table parity, keyboard access, map fit/focus/modes, no analysis refetch on zoom, modal containment/restoration/resize and real preview counts.
- Inspect light/dark desktop/tablet/390px/320px, reduced motion, enlarged text, contrast and overflow; preserve one h1 and a visible first-screen map. Validate stable primary palettes with all-pairs checks and required label/table relief. Do not call automated checks universal accessibility certification.
- Baseline local tests: 369 TS / 643 Python / four E2E; add real regressions. Run build to candidate path, browser suite at port 3002, all suites, diff check, and actual Node-24/Python-3.12 GitHub CI.
- Benchmark the private real copy cold/post-invalidation and at least 30 warm requests. Aim for each new endpoint warm p95 below 100ms, cold below 1s; existing warm endpoints no worse than max(2× baseline,20ms). Record actual payload/cache/event-loop costs; investigate misses rather than discard records or claim unmeasured speed.
- Snapshot comparisons only, never hard-coded default data: raw 690,585 / analytics 690,524 / mapped 685,984 / undated 501. Full-range new monthly dated sum should be 690,023, including two pre-2001 records; legacy summary monthly cap remains 2001.

Deferred in this bounded milestone: viewport/bbox filters, block rankings, make/model-year filters/analysis, hour charts, playback, saved filters, observation-freshness membership filters and new source collection.
