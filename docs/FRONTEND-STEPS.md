# Frontend implementation log — milestone 3 (UI)

Date: 2026-09-20. Branch: `build/initial-platform`. Scope: frontend only
(`src/`, `index.html`, `package.json`, `tsconfig.json`, `vite.config.ts`).
No backend file was created or edited; `server/`, `shared/`, `ingestion/` and `tests/`
remain owned by the backend process. No commits, pushes or deployments were made.

**Execution constraint for this run: only Read/Write/Edit tools were available.**
Nothing below was executed — no `npm install`, no typecheck, no build, no tests, no
palette validator. Every command in this file is listed for the coordinator to run.

## Files written

### Project configuration
| File | Purpose |
|---|---|
| `package.json` | Dependencies, `engines.node >=22.13`, scripts `dev` / `build` / `start` / `test` / `typecheck` / `preview`. |
| `tsconfig.json` | One strict project covering `src`, `server`, `shared`, `tests`, `vite.config.ts`. |
| `vite.config.ts` | React plugin, dev server on 5173 (strict port) proxying `/api` → `http://localhost:3001`, build to `dist/`, Vitest config (`environment: node`, `src/**/*.test.ts`). |
| `index.html` | Document shell, viewport, description, `color-scheme`, pre-paint theme stamp, `#root`. |

Dependencies: `express`, `dotenv`, `react`, `react-dom`, `leaflet`, `lucide-react`.
Dev: `vite`, `@vitejs/plugin-react`, `typescript`, `tsx`, `concurrently`, `@types/node`,
`@types/express`, `@types/react`, `@types/react-dom`, `@types/leaflet`, `vitest`,
`@playwright/test`.

### Application
| File | Purpose |
|---|---|
| `src/main.tsx` | React root, Leaflet CSS, app stylesheet. |
| `src/App.tsx` | State (filters, map mode, cell size, pagination, focus, mobile sidebar), four API resources, warning merge, layout. |
| `src/styles/app.css` | Design tokens (light/dark), layout, controls, panels, chart/table/map styling, 390px and forced-colors handling. |
| `src/types/api.ts` | Response types transcribed from `docs/API.md` v1. |
| `src/types/ui.ts` | `FocusRequest` (table → map focus). |
| `src/lib/api.ts` | `apiGet`, `ApiError`, `describeError`; surfaces the API's own sanitised error text only. |
| `src/lib/filters.ts` | Filter model, presets, `types` null/empty semantics, validation, query serialisation. |
| `src/lib/dates.ts` | All/3-year/5-year presets, local ISO dates. |
| `src/lib/format.ts` | Counts, event dates (string-parsed, no timezone shift), UTC import timestamps, warning merge. |
| `src/lib/palette.ts` | Categorical slots 1–3, neutral other, blue sequential ramp, density buckets and legend. |
| `src/lib/typeCatalog.ts` | Merges `/api/meta` types, filtered `byType` counts and the six confirmed codes; preserves unknown codes. |
| `src/lib/geo.ts` | Cell bounds/centres, approximate cell metres, fit bounds, location-method labels. |
| `src/lib/chart.ts` | Axis ticks, column layout, rounded-top bar path, tick thinning. |
| `src/lib/sources.ts` | Source status vocabulary and coverage roll-ups. |
| `src/hooks/useApiResource.ts` | Fetch with `AbortController`, monotonic request id, `stale` flag, `reload`. |
| `src/hooks/useTheme.ts` | light / dark / system with `data-theme` and persistence. |
| `src/hooks/useElementWidth.ts` | `ResizeObserver` width for the chart. |
| `src/components/AppHeader.tsx` | Wordmark, theme switch, mobile filter toggle. |
| `src/components/CoverageStrip.tsx` | Persistent honest coverage line (partial imports, no tow archive). |
| `src/components/FilterPanel.tsx` | Type presets + per-code checkboxes, date presets/inputs, source, debounced block search, counting view. |
| `src/components/HeadlineStats.tsx` | Hero selected count, mapped/unmapped/undated/suppressed, records-vs-incidents caveat. |
| `src/components/MapPanel.tsx` | Imperative Leaflet map: OSM tiles + attribution, point layer, heat-grid rectangles, focus ring, legends, truncation disclosure. |
| `src/components/MonthlyTrend.tsx` | Single-blue column chart with focusable columns, live readout and a table alternative. |
| `src/components/RecordsTable.tsx` | Paginated records with type/date/block/source/location/status and "show on map". |
| `src/components/MethodologyPanel.tsx` | Per-source coverage cards, reading guide, known gaps, official source links, independence disclaimer. |
| `src/components/WarningList.tsx`, `src/components/StateBlock.tsx` | API warnings; loading/error/empty states. |

### Frontend unit tests (written, NOT RUN)
`src/lib/filters.test.ts`, `dates.test.ts`, `format.test.ts`, `palette.test.ts`,
`chart.test.ts`, `geo.test.ts`, `typeCatalog.test.ts` — pure helpers only, synthetic
fixtures only, no real identifiers or captured source payloads.

They cover, among others: `types` omitted vs explicitly empty; trimmed/blank block
search; inverted date range rejection; preset recognition regardless of order;
toggling back to "all types" so future codes stay included; 3/5-year window maths;
"Date unknown" for null dates and no timezone day-shift; UTC labelling of import
timestamps; density bucket monotonicity and legend contiguity; single-hue ramp and its
dark flip; axis ticks/bar geometry; cell bounds and approximate cell metres; catalog
ordering, unknown-code preservation and never inventing counts.

> Superseded in places by the correction pass at the end of this file: cell bounds are
> centre-anchored, the month axis has a tick planner, and an omitted type in a loaded
> summary now counts as zero.

## Commands for the coordinator (none of these were run here)

```bash
cd /Users/qaxlaptop567423/Documents/chicago_stolen_car
npm install            # also generates package-lock.json (not written by this run)
npm run test           # vitest run  — frontend pure-helper tests
npm run typecheck      # tsc --noEmit — covers src/, server/, shared/, tests/
npm run build          # tsc --noEmit && vite build
npm run dev            # API on 3001 + Vite on 5173 (proxy /api)
```

Palette validation (dataviz skill), to be run from the skill base directory:

```bash
SKILL=/private/tmp/claude-501/bundled-skills/2.1.278/6e376f84f27e02de93251540331fe273/dataviz
node $SKILL/scripts/validate_palette.js "#2a78d6,#eb6834,#1baf7a" --mode light --surface "#fcfcfb" --pairs all
node $SKILL/scripts/validate_palette.js "#3987e5,#d95926,#199e70" --mode dark  --surface "#1a1a19" --pairs all
```

`--pairs all` is the correct gate: map points are an all-pairs form. Only the first
three documented slots are used, which `references/palette.md` records as the
all-pairs-validating subset; the surfaces above are the documented defaults, so the
validator's built-ins match. The blue heat ramp is sequential and is deliberately not
run through the categorical validator (it fails that one by design).

## Design and contract decisions

- **Palette.** Categorical slots 1–3 for TOW (blue), STLVEH (orange), PVTTOW (aqua);
  every other or unknown code takes the neutral `#898781` step. Colour is never the
  only cue — the code appears in the legend, every popup, the table and the checkbox
  list. Heat cells use the one blue 100→700 ramp (reversed in dark mode). No rainbow,
  no colour-by-value on the monthly columns (single hue, no legend box).
- **Filter model.** `types: null` → parameter omitted (all types, including codes this
  build has never seen); `types: []` → `types=` sent explicitly (none). Dates default
  to no bounds so undated CPD rows are visible; a "None" chip makes the empty selection
  reachable, and the UI states that nothing matches.
- **Honesty rules.** Undated records are labelled "No event date recorded"; import and
  last-seen timestamps are separately labelled UTC instants. Empty states never render
  sample events. Every count is labelled a source-record count, with the
  records-vs-incidents caveat in the headline, methodology and footer. The coverage
  strip always repeats that no complete historical tow archive is loaded, and the
  methodology panel states the seven-day publisher lag, city-limits-only coverage,
  offset-pagination caveat and "not a current status" rule.
- **Geography.** Point popups and the table name the location method; footnotes state
  that CPD rows are approximate hundred-block centroids and that pound/storage
  addresses are never mapped.
- **Fetching.** One resource hook per endpoint with abort + monotonic request id;
  refetches hold the previous render at reduced opacity; errors clear the data so stale
  numbers never sit beside an error message; an invalid date range is not sent at all.
- **Accessibility.** Skip link, visible focus rings, `aria-pressed` on every toggle,
  labelled form controls, live regions for loading/error, chart columns reachable by
  keyboard with a table alternative, records table with explicit ARIA roles so the
  ≤720px card layout keeps table semantics, `prefers-reduced-motion` and
  `forced-colors` handling.

## Integration assumptions the coordinator should confirm

1. ~~**Heat-cell anchor.**~~ **Resolved — it was wrong.** The assumption was that the
   published cell coordinate is the south-west corner. `server/query.ts` emits
   `(gridIndex + 0.5) * cell`, i.e. the **centre**, and `docs/API.md` § GET /api/map now
   says so explicitly. Fixed in the correction pass below.
2. **Express 4** (`^4.21.2`) with `@types/express` v4 was chosen for compatibility with
   a `app.get('*', …)`-style SPA fallback. If the backend targets Express 5, both
   entries must move together.
3. **`npm start`** serves `dist/` from the Express app (`docs/API.md` § Runtime) — that
   is backend work; the frontend only guarantees `vite build` output in `dist/`.
4. **tsconfig strictness**: `strict: true` plus `noImplicitOverride`,
   `noFallthroughCasesInSwitch`, `isolatedModules`. `noUncheckedIndexedAccess`,
   `noUnusedLocals` and `verbatimModuleSyntax` were deliberately left off so the shared
   project does not impose surprise failures on backend code; raise them later by
   agreement.
5. **Vitest version** in `package.json` was changed to `^4.1.11` outside this process
   after it was first written; `vite.config.ts` uses only stable options
   (`test.environment`, `test.include`, `test.exclude`).

## Known issues / not done

- **Nothing was executed.** Install, typecheck, build, unit tests and palette
  validation are all unrun; expect to fix small issues on the first real run.
- **A manual read-through stood in for the compiler.** Every module was re-read against
  `src/types/api.ts`, the component prop interfaces and the Leaflet type signatures;
  two defects were found and fixed this way (`niceTicks` could emit a final tick below
  the data maximum, and the Leaflet map kept `hasFitted` across a StrictMode remount so
  the first fit was skipped in dev). That is not a substitute for `tsc`.
- **No `package-lock.json`.** It can only be produced by `npm install`.
- **No component/DOM tests.** `jsdom`/Testing Library are not in the approved
  dependency list, so tests cover pure helpers only. Browser behaviour (map rendering,
  focus flow, mobile sheet) still needs the Playwright pass owned by the coordinator;
  no Playwright config or spec was added here.
- **Map markers are canvas-rendered** (`preferCanvas: true`) for the 3000-point cap, so
  individual markers are not tab stops. The records table with its "show on map" action
  is the keyboard/AT-equivalent path; this is stated in the map's accessible label.
- **Dark basemap** is the OSM raster darkened with a CSS filter on tiles; it is a
  pragmatic treatment, not a dedicated dark tile set.
- **Unverified against a live API.** All rendering was written against `docs/API.md`
  only; field-name or shape drift will show up as empty panels rather than crashes, but
  needs the integration pass.
- **Source display names** come from a `/api/meta` `id → name` lookup; until `/api/meta`
  responds, the table and popups fall back to the raw source id.

---

# Correction pass — verified integration defects (2026-09-20)

Same constraints: **Read/Write/Edit only. Nothing in this pass was executed.** No
install, no typecheck, no build, no unit tests, no Playwright, no palette validator, no
git command. Every test named below was written or edited but **not run** — the
coordinator runs `npm run typecheck`, `npm run build` and `npm test`.

Ownership respected: only `src/**`, `vite.config.ts` and this file were edited.
`server/`, `shared/`, `ingestion/`, `tests/`, `docs/API.md`, `package.json` and
`package-lock.json` were read-only (the patched `vitest@^4.1.11` install is untouched).

## 1. Heatmap half-cell shift (verified cross-layer bug)

`server/query.ts listMapCells` publishes the cell **centre**; `src/lib/geo.ts` treated
it as the south-west anchor, so every heat cell was drawn half a cell north-east of the
data — 0.0025° ≈ 280 m north and ≈ 205 m east at the default 0.005° cell.

- `cellBounds(cell, size)` now returns `centre ± size/2` in both dimensions, with the
  invalid-size fallback to 0.005° kept.
- `cellCenter(cell)` returns the published coordinate unchanged and no longer takes a
  cell size; the only caller (`MapPanel`'s cell tooltip, which prints "Cell centre")
  was updated.
- `src/lib/geo.test.ts` rewritten for the centre convention: exact bounds, a
  midpoint-equals-published-coordinate check at a second cell size, and the fallback.
- The stale "south-west anchor" comment in `geo.ts` is replaced by one citing
  `server/query.ts` and `docs/API.md` § GET /api/map. `docs/API.md` was not edited — it
  already states the centre rule.

## 2. Mobile overflow: 390px viewport rendered a 747px document

Root cause was the chart, not the map (Leaflet's panes extend geometrically but are
clipped correctly): `MonthlyTrend` asked `useElementWidth(wrapRef, 720)` for a width,
and that hook read `ref.current` inside a `useEffect` with a `[ref]` dependency — the
ref object is stable, so the effect ran exactly once, on a render where the chart
container did **not** exist yet (the panel was still in its loading state). The observer
was therefore never attached and the SVG kept the 720px fallback forever, on every
viewport. Toggling to the table view and back had the same result.

- `src/hooks/useElementWidth.ts` rewritten around a **callback ref**: the element is
  held in state, so observation is set up on every attach and torn down on every
  detach. It measures in `useLayoutEffect` (before paint), falls back to
  `resize` + `orientationchange` listeners where `ResizeObserver` is missing, and
  returns `{ ref, width, measured }`.
- `resolveWidth(observed, previous, minimum)` is exported and unit-tested: a zero or
  non-finite measurement (hidden or detached element) keeps the previous width instead
  of collapsing the chart, and the floor is 220px.
- `MonthlyTrend` renders the SVG only once `measured` is true (a same-height
  placeholder holds the space for the one pre-measurement commit, which
  `useLayoutEffect` prevents from ever painting), and the SVG now carries
  `viewBox="0 0 {width} {HEIGHT}"` with `.chart-svg { display:block; max-width:100%;
  height:auto }`. That is defence in depth, not a band-aid: the layout width is real,
  and a stale measurement can now only scale the drawing down. **No `overflow:hidden`
  was added to `body`, `.app`, `.content` or `.panel`.**
- Below a 360px chart width the value gutter narrows from 52px to 42px and the value
  labels switch to the compact form ("12K"), so the plot keeps usable width on a 390px
  screen without shrinking the 11px label type or clipping it.
- New test file `src/hooks/useElementWidth.test.ts` (pure `resolveWidth` only — the
  hook itself needs a DOM, and jsdom/Testing Library are still not dependencies).

## 3. Ambiguous month ticks on a 25-year axis

The axis showed "Jan 2001" and then bare "Aug", "Mar", "Oct" — the old label formatter
only added a year when the *adjacent* bucket changed year, which is meaningless once
ticks are thinned to every ~25th month.

- New pure planner `monthTickPlan(months, innerWidth)` in `src/lib/chart.ts` returns
  `{ index, label, anchor }`. When the series spans more than one year **every** visible
  tick reads "Mon YYYY"; a single-year series keeps the year on the first tick only.
- Because year labels are wider, the label budget is `floor(innerWidth / 74)` instead of
  `/ 64`, so a multi-year axis shows fewer, legible ticks (3 at 390px, ~11 at desktop
  width).
- `tickIndexes` is replaced by `evenIndexes(count, labels)`, which spaces labels evenly
  and always includes both ends; the planner then drops any label whose measured span
  would overlap its neighbour, preferring the end of the range but never dropping the
  start. First and last ticks are anchored `start`/`end` so they cannot be clipped by
  the SVG viewport.
- `formatMonthTick` is replaced by `formatMonthShort`; `formatMonthLabel` is unchanged.
- Hover, focus and the live readout still report the exact month and count for every
  individual column, and the table view still lists all months.
- Tests: `monthTickPlan` cases for a synthetic 300-month span (year on every tick, both
  ends kept, no overlap at 278/420/640/900/1400px, fewer labels when narrow), the
  single-year case, and degenerate input; `evenIndexes` replaces the `tickIndexes`
  block; `formatMonthShort` replaces the `formatMonthTick` expectation.

## 4. Usability: coverage notes and the records list

- `WarningList` is now a native `<details>`, **closed by default**, with the count
  ("N coverage notes") and an icon always visible in the `<summary>`. Nothing is
  removed: the permanent coverage strip under the masthead still states what is loaded
  and repeats the missing-tow-archive caveat, and one click or Enter expands the verbatim
  API warnings. A `defaultOpen` prop exists for callers that want them expanded.
- The records list is wrapped in a labelled scroll region:
  `role="region"`, `tabIndex={0}` (so it is reachable and scrollable by keyboard),
  `aria-label="Matching records N to M of T, scrollable list"`, plus the existing
  visually-hidden `<caption>`. CSS: `max-height: min(640px, 78vh)`,
  `overflow-y: auto`, `overscroll-behavior: contain`, and a sticky `<thead>` with an
  inset bottom rule (a plain border does not stick under `border-collapse`). The same
  cap applies on mobile, where rows become cards — 25 cards previously produced a
  ~15,000px document. Nothing is shrunk or clipped: type sizes and cell content are
  unchanged and the pager still moves between pages.
- Map and record-type controls were not redesigned.

## 5. Backend tests were never collected

`vite.config.ts` `test.include` was `['src/**/*.test.ts']` only, so every suite under
`tests/` was silently skipped while the run still reported success. It is now
`['src/**/*.test.ts', 'tests/**/*.test.ts', 'server/**/*.test.ts']`, keeping the
existing exclude of `node_modules/**`, `dist/**` and `tests/e2e/**` (Playwright specs
must not run under Vitest). `package.json` and `package-lock.json` were **not** touched.

Expect the reported test count to jump on the next run, and expect backend suites to
fail for real reasons rather than being invisible.

## 6. A real zero is now shown as `0`

`mergeTypeCatalog` treated "code absent from `/api/summary` `byType`" as unknown and the
filter list rendered an em dash. A loaded summary enumerates every code with matching
records, so an absent code means zero. The catalog now distinguishes *no summary loaded*
(`null`/`undefined` → `selectedCount: null` → em dash, honest) from *summary loaded*
(array → missing code → `selectedCount: 0` → "0"). `formatCount(0)` already renders
"0"; only `null` renders "—". Two `typeCatalog.test.ts` expectations were updated and a
zero-specific case added.

## What the coordinator should run

```bash
cd /Users/qaxlaptop567423/Documents/chicago_stolen_car
npm run typecheck      # tsc --noEmit
npm test               # now also collects tests/** and server/**
npm run build
```

Then re-check in the browser:

1. 390px viewport — `document.documentElement.scrollWidth` should equal the viewport
   width on load, after switching the trend to Table and back, and after rotating.
2. Heatmap cells should sit over the blocks they count; compare a dense cell against
   points mode at the same filters (the old build sat half a cell north-east).
3. Multi-year x-axis ticks should all carry years; hover values unchanged.
4. Records region scrolls internally at 640px on desktop and mobile; Tab reaches it.
5. A type with zero matching records reads "0", and every type reads "—" only while the
   summary has not loaded.

## Still not done in this pass

- **Nothing was executed**, so none of the above is verified by a run; the defects were
  fixed from the verified reports in `data/research/integration-notes.md` plus a read of
  the affected modules. The desktop/mobile screenshots were not re-opened — the notes
  already identified the chart as the culprit and the fix is structural.
- **No component/DOM tests.** `jsdom` and Testing Library are still not dependencies, so
  the ResizeObserver lifecycle, the disclosure and the scroll region are covered by pure
  helper tests plus the manual checks listed above, not by automated DOM assertions.
- Backend defects in `data/research/integration-notes.md` (config parsing, Socrata and
  CPD collectors, `hundred_block`, run resumption, geocode invalidation) are untouched
  and remain owned by the backend process.
