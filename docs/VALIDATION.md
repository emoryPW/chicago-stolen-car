# Validation record

Snapshot date: September 20, 2026 (Chicago calendar). Final local verification completed September 21, 2026. All local checks and screenshot inspections passed. GitHub Actions also passed on Node24/Python3.12: [run35563354552](https://github.com/emoryPW/chicago-stolen-car/actions/runs/35563354552), commit213dcfe. Every figure in this file describes that first-release snapshot and is not updated; the current local snapshot is in the README, and collection since is recorded in docs/PROGRESS.md and docs/SOURCES.md.

## Automated verification

| Check | Observed result |
| --- | --- |
| `npm test` | 143 tests passed across 13 frontend/API suites |
| `python3 -m unittest discover -s tests -p 'test_*.py' -q` | 268 tests passed (150 at first release, plus collector-validation, source-audit, sort-direction, source-error-page and incremental-geocode suites) |
| `npm run build` | TypeScript check and Vite production build passed |
| `npm audit` | Zero reported vulnerabilities |
| Shared schema replay | Applied twice; two sources retained; foreign-key check passed |
| Real CPD parser | Parsed 26 archived real page structures, including first, second, deep and final (27,868) pages, using aggregate-only output; no real raw fixtures committed |
| Source-audit database immutability | SHA-256 of `vehicles.sqlite`, `-shm` and `-wal` identical before and after a live audit run |

The test runner includes both frontend and backend tests; the initial configuration's accidental backend exclusion was fixed. Tests cover filtering, inclusive/invalid dates, query validation, privacy projections, overlap handling, TTL expiry, point caps, all-row grid aggregation, masks/coordinates, changed HTML, source failures, transactional replay, latest failed-run resume, locks, strictly advancing keysets, corrected geocodes, and future-date normalization/repair.

Initial Vitest 3 dependency auditing found GHSA-82fw-gwwq-j7x9. Upgraded to compatible patched Vitest ^4.1.11 before the final clean audit; no force-upgrade command was used.

## Actual imported data

- Historical five-year import: **106,190 rows in 22 pages**.
- Full official motor-vehicle-theft history: **447,609 rows in 90 pages**, observed event dates **2001-01-01 through 2026-09-11**.
- Repeated full refresh after correcting one-X masked blocks: same unique row count, confirming idempotent upserts on actual data.
- Bounded CPD samples: **180 processed rows, 174 normalized identities**, across TOW, PVTTOW, STLVEH, STLPLT, LSTPLT, REPOSS, CTYTAG and SIRVEH. Identical derived source identities collapse; no verified upstream unique row ID exists. **This is partial, not a historical tow backfill.** Only **54** of those rows carry a date and every one of them is **2026-09-20**; the other **120** are undated. Two further codes, FLNYVEH and FRGNREC, were observed later by filtered search and are not in this sample.
- Five future CPD dates in 2032, 2091 and 2093 are retained in warning descriptions, with unverified event dates null. Repair affected **5 rows**, then **0** on repeat; no records/identities/observation timestamps deleted.
- Local geocoding: **33,081 block centroids**, **3,467 derived assignments**, including crime records without published coordinates. No external geocoding requests or impound positions.

### Final API invariants

| Metric | Count |
| --- | ---: |
| All source rows | 447,783 |
| Default analytics records | 447,766 |
| Exact-case CPD theft overlaps suppressed | 17 |
| Analytics mapped | 447,410 |
| Analytics unmapped | 356 |
| Analytics undated | 103 |
| Heatmap cells at 0.005 degrees | 2,502 |

Verified over the real database:

- `mapped + unmapped = total`.
- `byType` is a facet count that ignores the type selection, so `types=TOW` still reports STLVEH 447,612. It deliberately does not sum to `total` while a type filter is active.
- Sum of monthly buckets plus undated count equals the selected total after date-quality repair.
- All heatmap-cell weights sum to the mapped total.
- Points return at most 3,000, with full total and truncation flag.
- Five-year theft filtering returns 106,190 records.
- Raw minus analytics count equals 17; source rows remain available in records view.
- Public events contain no VIN, plate, case/RD, inventory or internal identity fields.

## Source verification (September 21, 2026)

A read-only `source-audit` command re-checked upstream sources without importing anything. It performs a fixed 12 logical requests, opens no database, follows no pagination, and prints sanitized JSON on failure as well as success.

The command was run twice, and the two runs disagree in a way worth recording.

**Run 1, 15:56:45–15:57:18 UTC — failed closed, exit 3 (`schema_changed`).** 11 of 12 requests attempted, 10 succeeded, 1 skipped. FRGNREC's query returned HTTP 200 with "No Results Found" and no results table, while other ordinary variants of the same type advertised 1,465 or 13,057 records. Parser validation was not weakened and the query was not reshaped to force a green result. Because one planned query failed, the report set `comparable: false` and made no blank-versus-type-sum comparison.

**Run 2, 16:13:11–16:18:55 UTC — completed, exit 0.** Identical command, no code or query change in between. All 12 checks succeeded in 13 HTTP attempts (one retry on TOW) against the 24-attempt upper bound. FRGNREC returned 13,057.

The FRGNREC fault is therefore **intermittent upstream behavior, not a permanent condition and not a collector defect**. Validation behaved correctly in both directions: it failed closed while the source misbehaved and passed once it recovered. Expect an occasional non-zero exit and re-run before concluding anything.

| Record type | Run 1 advertised | Run 2 advertised | Sampled rows | Non-blank Tow Date cells |
| --- | ---: | ---: | ---: | ---: |
| (no type filter) | 557,579 | 557,590 | 20 | 0 |
| `TOW` | 57,652 | 57,652 | 20 | 20 |
| `PVTTOW` | 184,837 | 184,840 | 20 | 20 |
| `STLVEH` | 178,520 | 178,524 | 20 | 0 |
| `STLPLT` | 21,887 | 21,889 | 20 | 0 |
| `LSTPLT` | 10,974 | 10,974 | 20 | 0 |
| `REPOSS` | 72,222 | 72,224 | 20 | 0 |
| `CTYTAG` | 16,408 | 16,408 | 20 | 0 |
| `SIRVEH` | 227 | 227 | 20 | 0 |
| `FLNYVEH` | 385 | 385 | 20 | 0 |
| `FRGNREC` | failed validation | 13,057 | 20 | 0 |

Run 2's ten type counts sum to 556,180 against a blank search of 557,590, a difference of **1,410**. Last session's independent research recorded the same 1,410 difference (557,490 against 556,080). A difference stable across roughly sixteen hours is a real property of the source, but it remains unexplained: it is not evidence of an eleventh record type, and an equal sum would not have proven the inventory exhaustive. The small upward drift between runs confirms these are live, non-atomic observations rather than a snapshot.

Only `TOW` and `PVTTOW` sample pages carry event dates at all; the other eight sampled type pages show no Tow Date values, which matches the local snapshot where 120 of 174 CPD rows are undated.

The crime aggregate reported **447,670** MOTOR VEHICLE THEFT reports, 2001-01-01 through 2026-09-13, against **447,609** stored locally through 2026-09-11.

Upstream advertised counts, locally retained rows, and the app's overlap-adjusted analytics totals are three different measurements and are never presented as interchangeable. A completed audit would mean its planned requests succeeded — not that records were downloaded, that the type inventory is exhaustive, or that any vehicle is currently missing or held.

## Traversal-order verification (September 21, 2026)

Checked against the live source before committing to a multi-day run:

- `sortdir=ASC` is honored on the blank search. The advertised total is unchanged from descending. The probes then reported ascending page 1 as August 2002 rows and the deepest TOW page as Aug 2002 – Sep 2007; both were artefacts of sorting date strings alphabetically (corrected in SOURCES.md). The traversal's own first page held rows dated 1991-08-29 to 2008-08-14, and collected TOW dates reach back to 2000-01-06, so the archive does hold old records.
- Sort direction is part of the run's query signature. Resuming an ascending run with `--sortdir DESC` is refused as a `ResumeMismatch` with **exit 2**, verified end to end; it does not silently continue and leave a coverage hole.
- Resume was verified against the live source before the long run started: a second invocation reuses the same `run_id`, replays the committed boundary page idempotently and advances the cursor.
- Four new `SortDirectionTests` cover the default, verbatim ascending requests, case-insensitive-but-not-free-text parsing (unset and blank both mean "not specified" and yield DESC), and direction's presence in the run identity.
- No page-size control exists in the Search or Results markup, so 20 rows per page is fixed and the traversal cost cannot be reduced. Ten sequential pages at a 1.5-second delay measured **4.82 s per request**.

## Live runtime checks

The built UI and API run together at **http://127.0.0.1:3001** via `npm start`. Verified production HTML and `/api/health` return HTTP200. Empty-database meta/summary/events/heatmap all return honest zeros; both sources initially report not_imported. `types=` returns zero. Invalid February30 and `limit=101` return HTTP400.

Playwright used installed Google Chrome (`channel: 'chrome'`). Actual production-browser flows passed:

- OpenStreetMap canvas and chart render with real data.
- No-type empty state, all-tows/all-records presets and three-year date preset.
- All-row heatmap aggregation and points/heatmap controls.
- Chart/table toggling, including remount after initial loading.
- 390px viewport without horizontal chart overflow.
- Mobile filter sheet opening/closing; light and dark themes.
- No uncaught JavaScript errors.
- The records scroll region remains bounded; positioned containment prevents invisible accessibility labels from extending the document with blank scroll space.

The local browser harness and screenshots are under ignored `data/research/`; the checks use this populated snapshot and are not claimed to run in CI. Initial harness failures were incorrect selectors (warning class, two legitimate close-filter controls), corrected before the passing run. Screenshot review found a mobile header text overlap; a narrow two-line wordmark fix passed a browser geometry assertion and final screenshot inspection. Header text and controls no longer overlap. No known local build/test/browser failures remain.

## Environment and limits

Local: Node26.7.0, npm11.19.0, Python3.9.6, macOS. CI targets Node24/Python3.12. Collectors use Python standard library and macOS/Linux advisory file locks. Coding generators were Read/Write/Edit-only; the coordinator ran installs/tests/collection with normal permission checks. Exact implementation model: `claude-opus-5`, high effort; reviewed plan: `gpt-6-astra`, high effort.

No public hosting, automatic refresh schedule, suburban coverage, complete CPD archive, verified meanings for CTYTAG/SIRVEH/FLNYVEH/FRGNREC, scope-aware per-type resume, or guaranteed unique-incident counts are claimed. Runtime databases/raw responses/cookies/secrets/screenshots remain outside Git.
