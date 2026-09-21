# Validation record

Snapshot date: September 20, 2026 (Chicago calendar). Final local verification completed September 21, 2026. All local checks and screenshot inspections passed. GitHub Actions also passed on Node24/Python3.12: [run35563354552](https://github.com/emoryPW/chicago-stolen-car/actions/runs/35563354552), commit213dcfe.

## Automated verification

| Check | Observed result |
| --- | --- |
| `npm test` | 142 tests passed across 13 frontend/API suites |
| `python3 -m unittest discover -s tests -p 'test_*.py' -q` | 150 tests passed |
| `npm run build` | TypeScript check and Vite production build passed |
| `npm audit` | Zero reported vulnerabilities |
| Shared schema replay | Applied twice; two sources retained; foreign-key check passed |
| Real CPD parser | Parsed four archived real page structures, including page 27,868; no real raw fixtures committed |

The test runner includes both frontend and backend tests; the initial configuration's accidental backend exclusion was fixed. Tests cover filtering, inclusive/invalid dates, query validation, privacy projections, overlap handling, TTL expiry, point caps, all-row grid aggregation, masks/coordinates, changed HTML, source failures, transactional replay, latest failed-run resume, locks, strictly advancing keysets, corrected geocodes, and future-date normalization/repair.

Initial Vitest 3 dependency auditing found GHSA-82fw-gwwq-j7x9. Upgraded to compatible patched Vitest ^4.1.11 before the final clean audit; no force-upgrade command was used.

## Actual imported data

- Historical five-year import: **106,190 rows in 22 pages**.
- Full official motor-vehicle-theft history: **447,609 rows in 90 pages**, observed event dates **2001-01-01 through 2026-09-11**.
- Repeated full refresh after correcting one-X masked blocks: same unique row count, confirming idempotent upserts on actual data.
- Bounded CPD samples: **180 processed rows, 174 normalized identities**, across TOW, PVTTOW, STLVEH, STLPLT, LSTPLT, REPOSS, CTYTAG and SIRVEH. Identical derived source identities collapse; no verified upstream unique row ID exists. **This is partial, not a historical tow backfill.**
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
- Sum of monthly buckets plus undated count equals the selected total after date-quality repair.
- All heatmap-cell weights sum to the mapped total.
- Points return at most 3,000, with full total and truncation flag.
- Five-year theft filtering returns 106,190 records.
- Raw minus analytics count equals 17; source rows remain available in records view.
- Public events contain no VIN, plate, case/RD, inventory or internal identity fields.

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

No public hosting, automatic refresh schedule, suburban coverage, complete CPD archive, verified meanings for CTYTAG/SIRVEH, or guaranteed unique-incident counts are claimed. Runtime databases/raw responses/cookies/secrets/screenshots remain outside Git.
