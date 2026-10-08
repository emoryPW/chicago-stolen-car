# Map-first design and local quality milestone

Planned 2026-10-08. The user requested website design improvement and continued data-quality work. The design stage selected the gateway entry labelled GPT 6.1 Sol at xhigh; implementation selects Gemini 3.8 Flash at xhigh; independent review selects GPT 6.1 Sol at low. Exact selectable IDs and reported transcript metadata are recorded in PROGRESS.md; gateway labels do not independently verify provider identity.

## Direction and critique

The primary job is to explore historical source records geographically, not to present an oversized headline count. An expansive map, compact civic typography and source-specific evidence are the identity. Do not add police insignia, skyline decoration, invented map illustrations, generic rounded-card grids, decorative animations or a hero-stat dashboard.

The first pass used a navy masthead and a compact atlas instrument layout. A navy header alone remained generic; the revised direction spends its visual emphasis on the map and street-grid-like alignment, with a quiet blue/red cartographic rule. Detailed evidence stays reachable rather than dominating the first viewport. Source records are not unique incidents, risk scores or current vehicle locations.

Core tokens: paper `#FCFCFB`, navy ink `#122B42`, lake blue `#2A78D6`, civic identity red `#B63245`, night page `#101B29`, dark plot `#1A1A19`. Red is a small identity accent, not a record category or status encoding. Retain the existing stable categorical palette and single-hue heat ramp; validate against the actual light/dark chart surfaces. Use system sans to avoid a new font/network dependency, deliberate compact type hierarchy, tabular figures only for aligned data, and monospace only for literal codes. Use an 8px spacing grid, small control corners, hairline divisions and minimal shadows.

```text
Desktop
[Masthead and appearance controls]
[280px filters | Compact selection and source-wide coverage]
[              | Map controls and expansive map             ]
[              | Monthly trend                             ]
[              | Bounded records region                    ]
[              | Expandable methodology                    ]

Phone
[Masthead                         Filters]
[Compact selection and source-wide coverage]
[Map controls]
[Map]
[Monthly trend]
[Bounded records region]
[Expandable methodology]
```

## Frontend implementation ownership

The UI coder owns `src/`, `vite.config.ts`, `playwright.config.ts` and `tests/e2e/`. They do not edit ingestion, Python tests, README or the coordinator's documentation.

- Add a visible page-level h1 and a restrained atlas masthead. Compact `HeadlineStats` without losing total, mapped/unmapped, undated, suppressed, selected view or loaded dates. Make the map immediately follow compact coverage/selection information. Style the existing records region as bounded and keyboard-accessible without changing pagination/filter semantics.
- `CoverageStrip` and `lib/sources` derive source-specific loaded-through, completion, unmapped and observation-expiry information from metadata. Label these as whole-database source coverage, not selection counts. A crime stale count of zero does not mean current coverage. A Find My Car observation never establishes current missing/held status. Do not hard-code baseline counts or CLI-only unmapped reasons.
- Preserve every API warning verbatim in reachable disclosures. Put the full `MethodologyPanel` inside an initially closed native disclosure. Coverage-details links must open the disclosure and focus/scroll its existing fragment destination. Keep the short record-counting and incomplete-archive caveats visible near the map.
- Use one filter form, an ordinary desktop aside and a native modal dialog on smaller screens. Handle focus containment, initial focus, Escape/Close, trigger-focus restoration, scroll restoration and breakpoint cleanup. Desktop must never be modal or focus-trapped. Preserve debounced search, arbitrary type combinations, unknown/zero-count types, facets, all-date defaults and analytics/raw selection.
- Replace the monthly chart's hundreds of inactive button/tab stops with one keyboard entry. Left/Right navigate months; Home/End reach endpoints. Clamp/reset the active month after data changes. Preserve pointer and keyboard readouts, the table alternative, coverage hatching and not-collected-versus-zero semantics. Do not flood live announcements during pointer movement.
- Limit `MapPanel` changes to presentation/navigation. Preserve Leaflet lifecycle, resize handling, grouped popups, mixed-type markers, sampling disclosure, fit/focus, safe tooltip content, single-hue heatmap and attribution.
- Fix Vitest discovery to include `.test.tsx`, including the existing server-rendered MonthlyTrend regressions. Add deterministic Playwright tests with clearly synthetic API fixtures, one worker, no automatic server or collector startup, and ignored runtime outputs under `data/`.

## Local quality implementation ownership

The quality coder owns `ingestion/quality.py`, `ingestion/cli.py`, `tests/test_quality.py`, `tests/test_cli.py` and `README.md`. They do not edit frontend, API, schema or coordinator documentation.

Add `python3 -m ingestion quality --db <path> [--as-of <UTC Z instant>] [--max-seconds <bounded value>]`.

- Open an encoded SQLite URI with `mode=ro`, `query_only`, one explicit read transaction, schema/required-column checks, bounded busy wait and a default 30-second progress-handler budget. Never use writable initialization/status, geocoding, run recovery, imports, HTTP, immutable mode against live WAL, or a writable fallback. Never create a missing database.
- Emit versioned deterministic aggregate-only JSON with an explicit UTC as-of instant, raw/analytics/suppressed totals, per-source date/mapping/freshness counts, fixed check IDs/severities and actionable reason codes. Match the server's exact-case suppression semantics, including multiple vehicles per case and never suppressing tows. Counts are source records, not unique incidents.
- Check paired finite in-bounds coordinates; coordinate/method consistency; source coordinates only on official crime rows; derived coordinates against supported centroids; real event calendar dates and occurred-at/date consistency; future dates in Chicago time; UTC observation validity/order; registered-source/case-key references; and run schema/signature validity.
- Partition genuinely unmapped rows into exclusive reasons: unusable block, no supported centroid, and supported centroid awaiting assignment. Report invalid coordinate/method states separately. Missing support needs a verified local/licensed reference; unusable blocks remain unmapped. This milestone improves observability, not the number of mapped records.
- Never serialize identifiers, occurrence blocks, coordinates, descriptions, case keys, cursors, raw errors or source responses. Sanitize failure/interruption JSON. Exit 0 for passed invariants despite coverage warnings, 1 for invariant failures, 2 for incomplete checks, and 130 for interruption. A partial diagnostic is not a complete pass.
- Synthetic tests cover invariants/reasons, suppression/corrections, changed/missing schema, encoded paths, empty databases, timezone/TTL boundaries, timeout/interruption, deterministic output, immutability and privacy sentinels. Writable initialization and network entry points must not be called.

## Acceptance and operating constraints

The API contract, shared schema, map sampling, SQL read memo and ingestion collection behavior remain unchanged. Source-wide metadata and filtered summaries must not be conflated. Monthly buckets begin in 2001, so monthly plus undated is not universally the full total when pre-2001 Find My Car records are selected.

Run `npm test`, a production/typecheck build, the full Python suite, retained-palette validation, synthetic Playwright scenarios and live local screenshots. Confirm TSX test discovery. Verify phone/tablet/desktop light and dark layouts, 320px width, increased text size, reduced motion, keyboard filters/chart/navigation, loading/error/empty states and unknown codes. Default 390×844 target: map starts by y=320 with at least 320px visible, one visible h1, page below 3000px, and no overflow. Do not meet geometry targets by clipping essential content; relax them for increased text size.

Run the quality command twice at the same as-of instant against the private consistent backup and check determinism/immutability. Baseline comparison only: raw 690,212; analytics 690,151; suppressed 61; analytics mapped/unmapped 685,611/4,540; analytics undated 501. CPD unmapped reasons: 3,792 without a matching centroid, 488 unusable blocks, zero merely awaiting assignment. No coordinate/method inconsistencies or future event dates were observed. Do not encode these live-data values in tests or the default UI.

At the initial inspection the laptop was on battery at 8%; remote collections are deferred until mains power with the lid open. The recent recheck estimate is 90 minutes and historical rechecks 69 minutes. Seventeen historical dates, 47 unrecovered skipped pages, newer dated records and the undated tail remain incomplete. No new coordinates, historical completeness or current-status claims are authorized by this redesign.

The coordinator records completed steps, verification and blockers in PROGRESS.md, performs independent review and live verification, then commits/pushes the completed milestone on the existing non-default branch. Runtime databases, backups, source responses, screenshots and credentials stay out of Git.

### Power-driven implementation scope adjustment

During coding the power margin fell below ten minutes. The first diagnostic release may be limited to the safe read-only/encoded-path/snapshot/schema/budget guards, exact counting, per-source mapping/freshness/date coverage, exclusive unmapped reasons, coordinate/method agreement and future-date checks. Deeper block-key, run-signature, private-reference and observation-order validation is deferred if necessary to finish a working tested CLI. The report and README must explicitly enumerate implemented and deferred checks; a scoped pass must not be presented as exhaustive validation. Read-only access, privacy, no-network/no-initialization behavior and honest completion/exit semantics are not optional.
