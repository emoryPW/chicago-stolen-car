# Publication readiness

Implementation and release ledger for 2026-10-11 from verified baseline `50d9e11`. This document records the release gates and verified outcomes, not a claim that public hosting, scheduling or repository visibility has been configured.

## Product direction

An independent Chicago street-grid explorer, not an official vehicle locator. Keep Leaflet and complete area/grid counts; avoid a map-engine rewrite or a generic multi-card dashboard. Real screenshots show overlapping mixed-type circles and long technical text obscure geography; the expanded area table delays analysis. Improve geographic inspection and drill-down rather than decorate those problems.

Core identity: Paper `#FCFCFB`, Navy ink `#122B42`, Lake blue `#2A78D6`, Civic accent `#B63245`, Night page `#101B29`, Dark plot `#1A1A19`. Keep existing theme-specific text and categorical colors. Civic red is identity, never a risk score. System sans, sentence case, left alignment, 8px rhythm, readable body/supporting text, tabular counts and monospace only for literal codes. Distinctiveness comes from the street map and selected-area outline, not gradients or skyline decoration.

```text
Desktop: masthead / filters | compact selection and per-source loaded dates
                           | map, selected-area inspector, compact legend
                           | analysis workspace / records / evidence
Phone: masthead / selection and coverage / map / analysis / records
       native filter dialog; full area list and evidence are disclosures
```

Design critique: another navy-header/card reskin would repeat the existing interface. Prioritize a readable first-screen map, proportional marks, useful full-population analysis and explicit area/weekday selection. Preserve every record, warning, table alternative and exact denominator. Do not achieve phone compactness by reducing essential text to 10px.

## Frozen scope

- Common `bbox` and `weekdays` filters are specified in `docs/API.md`. They apply through the same predicate to summary/events/map/analysis and marginal facets. Geographic selection uses public approximate record coordinates; panning alone never changes membership.
- Smaller responsive area circles with one quantitative scale shared by marks/legend; separate hit targets, less intrusive labels/halos, selected-area inspection and a collapsed complete area table. No jittered centers, missing weights or implication that these are precise/current vehicle positions.
- A source-faceted year-by-month count matrix derived from existing complete monthly buckets, within the analysis workspace, with exact hover/keyboard readouts, tables and omissions/coverage hatching. Remove painted minimum bar sizes that exaggerate tiny counts.
- Safe refresh orchestration and economical original-source comparison. Daily or true 72-hour cadence with durable private state; whole-job/source locks, fixed-scope resume, fair recent CPD catch-up, hard attempt/time limits, cancellation and geocode after committed writes. No automatic reset/deletion/undated/full CPD crawl. Success describes the requested scope, never historical completeness.
- Deployable non-root Node/Python image, private local persistent directory, production guards, TLS/ingress template, repeatable online backup/restore checks, security/cache/404 policy and synthetic browser/service CI. Never put the database, `.env`, raw pages or backups in build context/image/Git.

## Operational contract and ownership

No shared database schema migration or new public refresh-state API is planned. Keep operational state versioned, atomic and private beside the database; existing source-wide coverage metadata must not be overwritten by narrower refresh jobs.

New CLI contract for deployment integration:
- `python3 -B -s -m ingestion refresh --db <path> --interval-days 1` (or `3`), with `--dry-run`, `--force`, `--sources crimes|cpd|both`, `--max-dates`, `--max-requests` and `--max-seconds`. Dry runs neither write nor contact sources. The latest genuinely resumable unfinished crime scope continues before new 35-day overlap scopes; superseded historical partial runs do not trap the scheduler. Source-specific attempt/check cooldowns are separate from successfully verified coverage, so partial or failed runs do not cause a 15-minute retry loop or advance success claims. Private FIFO history preserves fair recent/repair eligibility, including max-dates1 and exception-path completed verdicts; a small date budget guarantees fairness, not full immediate synchronization. Defaults: crimes at most five 5,000-row pages/12 HTTP attempts/180 seconds including schema preflight; CPD at most 240 attempts/3,600 seconds, at most two attempts per logical request and at least two seconds between actual requests across client replacements. Combined upstream ceiling252 attempts/3,780seconds. A 15-minute persistent eligibility timer honors the24/72-hour source cadence; the oneshot execution deadline4,080seconds plus120-second stop allowance bounds the4,200-second maintenance envelope. Tighter caller ceilings apply across both sources, retries, fresh clients and waits, including host sleep via monotonic plus UTC elapsed guards. A budget stop/interruption is not a verified date or successful coverage advance. Geocode and passing complete quality checks are mandatory before success timestamps; access denial and genuine schema faults remain latched until explicit operator action.
- `python3 -B -s -m ingestion compare --db <path> --since 2001-01-01 --until <Chicago date> --sample-size 60 --max-requests 16 --max-seconds 360`: at most eight fixed logical requests/16 HTTP attempts (schema metadata, yearly/recent-month crime aggregates, up to three stratified batches of20 crime IDs and two predetermined CPD first pages). Read-only guarded local snapshot; compare normalized fields internally, output aggregate outcomes only. Samples query crime IDs without category filtering to reveal reclassification. No full archive or automatic deletion.
- Budgeted networking uses a parent-supervised isolated network-only worker; request/cookie parameters stay in private stdin/stdout framing, not process arguments or logs. All redirects fail closed (the ordinary canonical sources were verified to return direct200s); no hidden redirect requests can evade attempt/pacing budgets. Strict HTTP response framing rejects truncated bodies, chunk separators/trailers and oversized payloads rather than treating a syntactically valid partial `[]` as traversal completion. Arbitrary real injected openers are unsupported; explicitly marked synthetic fixtures are a test-only interface.

The shared DTO stage precedes four disjoint coding lanes: backend owns `server/`, `shared/api.ts` and server tests; frontend owns other `src/` and browser tests; ingestion owns `ingestion/` and affected Python tests; deployment owns package/runtime dependencies, Docker/Compose/proxy/systemd/CI, `scripts/` and README. Deployment backup helper is a separate read-only online-backup/verification tool, callable before refresh writes; no target overwrite or automatic live restoration. Coordinator owns the plan/API/release/progress/source documents, preview/deployment and final verification. Workers must not commit, contact sources, touch the real database, change global configuration or restart the real app.

## Acceptance gates

1. All selected endpoint totals and mapped/dated/composition/time partitions reconcile. Full area/grid weights cover every matching mapped row; legacy Points remains a disclosed sample. New filter boundaries/none/null/conflicts and exact global suppression have synthetic privacy regressions.
2. Existing browser interactions remain sound: native modal lifecycle, focus/fit/zoom synchronization, stale data inertness, error recovery and one accessible analysis workspace. Inspect actual-content light/dark desktop/390/320px, reduced motion and enlarged text, not just short fixtures. Validate colors and text contrast; chart tables and non-color labels remain.
3. Source comparison uses matching-scope aggregates and bounded stratified normalized samples; only aggregate differences escape. Count equality/sample agreement cannot certify completeness, absence cannot trigger deletion, derived centroids are not source coordinates.
4. Refresh tests cover budgets across retries/new clients, deadline/stop inside group reads/waits, partial exit-zero, durable restart/cadence, fair dates, lock contention, sanitized failures, mapping debt and no source calls from dry runs. No scheduler is silently installed on the laptop.
5. Production-only dependency install must start. Container context/image excludes private files; real image smoke tests validate startup/readiness/missing mount, API/HTML/asset headers, 404s, timezone data and signal handling. Verify private online backup restoration using synthetic records and preserved public-ID salt.
6. Independent diff review, TypeScript/Python/build/browser/audit checks, real-copy API consistency/performance and actual GitHub CI. Commit/push source/tests/docs/config only on the authorized non-default branch; deploy backend/client together, stop verified processes by identity and keep rollback source/data separate.

## Owner decisions intentionally not made

Public GitHub visibility and the project code license, hosting provider/cost/domain and TLS credentials, source-data redistribution rights, public volume transfer and long archive collection require explicit owner choices. `private: true` prevents accidental npm publication, not website or GitHub publication. GitHub Pages alone cannot host this Express/SQLite/Python application. Prepare and verify templates without provisioning a paid service or exposing runtime data.

## Verified implementation gates

The final independent wire/fairness review has zero remaining findings. Final local checks pass 479 TypeScript tests, 722 Python tests, 26 operations tests including actual Nginx1.28 TLS/cache/header runtime checks, typecheck/build, zero npm advisories, synthetic service/container startup/backup/shutdown drills, all11 candidate E2E scenarios with zero skips, 29 actual-copy API populations/10 zoom values, and both-theme own-text contrast. Supplemental Linux Python checks pass with one explicitly disclosed Docker-runtime skip inside the minimal application image; that runtime check separately passes on the host. Native systemd execution is not claimed.

The backed-up real refresh ended **partial / budget_reached**, not complete: 52 HTTP attempts, 1,800-second upstream ceiling plus mandatory maintenance (1,810.5seconds total), five requested CPD dates with one verified/one unreadable/three unfinished. Crimes completed only the September6..October11 overlap scope. Separate post-write quality passes all nine invariants; current holdings are691133raw/691072analytics, crimes448690 throughOctober3 and CPD242443 throughSeptember30. Source gaps remain: 63unreadable pages, 17unverified dates, sparse early tows and the unread undated tail. Source sampling matches60crime/shared-five-CPD rows but cannot certify completeness; aggregate discrepancies remain unresolved, never deletion instructions.

Exact dated evidence, operational commands, matching-SHA CI and coordinated localhost release outcomes belong in PROGRESS/SOURCES. Public hosting, visibility, license, domain and a scheduler are still not configured by this milestone.

## Initial measured data

The bounded 2026-10-11 crime refresh now holds 448,638 reports through October 2, matching the latest date observed upstream; the earlier full-source aggregate was 448,632, an unexplained six-record difference requiring economical comparison, not deletion. Find My Car remains partial at 242,038 raw rows through September 27 with expired observations and an uncollected undated tail. Baseline quality passes all nine local invariants but does not certify external accuracy/completeness/currency. Later verified snapshots belong in `docs/PROGRESS.md` and `docs/SOURCES.md`, not hard-coded UI defaults.

## 2026-10-16/20 release candidate: reviewed incremental CPD head refresh and refresh-state integrity gates

**Supported release profile (owner decision, 2026-10-16).** A macOS host runs the API from this checkout, with the optional user-local launchd CPD scheduler. The Docker/Compose image runs Node 24 and Debian Python 3.11, with a loopback API, a private `/data` volume and the maintenance profile. `deploy/systemd/` is an unverified template outside this release. The Nginx file is a reviewed ingress template exercised only in disposable containers. Floors: Node >=22.13 (22.13.0 verified on the host), Python >=3.9 (3.9.6 on the host, 3.12 in CI, 3.11.2 in the image).

**Scope.** Daily incremental Find My Car head refresh `batch_any_baseline_v2`: the first 11 pages, then 5 at a time, with any original-baseline identity in a completed batch ending the run. Runs are private maintenance and are excluded from public coverage/latest/completion metadata, quality coverage and CLI historical status. The scheduler child uses `--cpd-mode incremental`; manual `refresh` stays `recheck`. There is no schema, endpoint, DTO or client change.

**Independent review (GPT 6.1 Sol xhigh, transcript-confirmed).** Four lanes reviewed the frozen staged v2 diff: 0 server findings, and 12 collector, refresh and fail-closed findings including one critical (a tampered signature mode hid an unfinished run). Every finding was re-created as a regression failing on the frozen code, fixed by Sonnet 5.5 xhigh lanes, and checked by GPT 6.1 Sol. Several further fix/check rounds followed and failed before the 2026-10-18 owner decision to replace field-by-field corruption handling with two integrity gates (state digest, strict ledger-row validator). That design itself went through four more fix rounds (2026-10-19/20, Opus 5.5 coders; GPT 6.1 Sol and then Claude Opus 5.5 checkers) until both check lenses passed with only non-blocking findings. A whole-candidate review of the frozen range `5c329c1..a55cc51` (three Claude Opus 5.5 reviewers, 2026-10-20) found 0 release-blocking issues; CI on the head commit is recorded in PROGRESS.md. That review is not GAP-10 acceptance by itself; see `ACCEPTANCE.md`.

**Operational incident handled before release.** On 2026-10-16 at 15:12Z the launchd job ran the unreviewed staged collector against the live database (run e0d815ba, failed/request_failed, 2,015 new rows). The older live backend then mislabelled it as the broad coverage run. The job was disabled and booted out under its lock, with the plist kept. A paired backend release and re-enabling the job are owner-authorized only after gates and CI, on normal cadence and without `--force`.

**Owner-decision boundaries unchanged:** public hosting, domain/TLS, repository visibility, license, paid infrastructure and any live collection beyond the scheduler's normal bounded cadence.
