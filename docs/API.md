# API contract v1

All endpoints return JSON. Errors: `{ "error": "human-readable message" }` with HTTP 400/500; sanitize errors, never echo raw source responses or private identifiers. Use explicit public-field allowlists. No VINs, plates, case/RD numbers, inventory numbers, precise occurrence addresses, pound addresses, cookies or internal matching keys. Missing values are null.

Event dates are Chicago local calendar strings `YYYY-MM-DD` / timestamps `YYYY-MM-DDTHH:mm:ss` without a fabricated UTC suffix. CPD tow dates later than the collection's Chicago calendar date are unverified: retain the record, set both event-date fields to null, and preserve the reported ISO date with an explicit future-date warning in `description`. Never guess a replacement date. Import/observation timestamps (`lastUpdated`, `lastSeenAt`, run timestamps) are actual UTC instants with `Z`. Never substitute an import timestamp for an unknown event date.

## Common filters and counting semantics
`types=TOW,PVTTOW,STLVEH` (omitted = all, empty = none); `from=YYYY-MM-DD`; `to=YYYY-MM-DD` (inclusive); `q=` normalized occurrence block substring; `source=` exact source id (omitted = all); `view=analytics|records` (default analytics). Types unknown to the app are allowed if a safe short code. All database values parameterized. Invalid inputs, unknown view or inverted date bounds return 400.

- `analytics`: exclude CPD STLVEH rows with a nonempty exact normalized RD/case-number match to any loaded official motor-vehicle-theft report. Normalize case and surrounding whitespace only. Apply this rule globally **before** source/date/type filters; a CPD-only analytics view still excludes matched CPD theft rows even when the corresponding crime row falls outside the filters. Never suppress tow/other types, or infer matches from dates, locations or vehicle attributes.
- `records`: retain all distinct source rows after within-source idempotent upserts. Provide this explicit source-inspection view in the UI. Cross-source links do not delete records. Recompute links when either source is added or corrected. Several vehicle rows can share one case, so neither view guarantees unique incidents or vehicles.
- All totals, charts, tables, points and heatmap weights use the same selected view and filters. Unknown dates remain null and are excluded by either date bound. Without date bounds they count toward totals but not monthly buckets; summary exposes `undated`.
- Summary, events and map responses include `counting: {"view":"analytics","unit":"source_records","suppressed":0}` and `warnings: []`. `suppressed` is the number of raw rows satisfying those same filters that analytics excludes (zero in records view). Warn in both views about residual overlap and record-versus-incident differences; in records view explicitly warn that matched overlap is retained. Include selected-source partial/stale coverage warnings, also when results are empty. A source whose status is `importing` additionally warns that coverage is still moving and its counts will change. For CPD, whenever `backfill.inProgress` — including while a chunk has ended failed and while a heartbeat has gone stale, neither of which means the later records arrived — a further warning says the historical backfill loads oldest records first and, when `backfill.frontierDate` is known, how far it has reached: "The Find My Car historical backfill collects oldest records first and has reached {YYYY-MM-DD}; Find My Car records dated after that are only partially collected until it finishes, so recent months, and municipal tows (TOW) in particular, are underrepresented and record-type counts are provisional." Without a frontier date it keeps the undated wording. When `backfill.coveredTypes` is non-empty the warning adds that a separate pass over every date has collected those types, subject to the same offset-pagination caveat — and when `TOW` is one of them it drops the clause naming municipal tows as the worst case, which that pass has just made false.

For CPD, whenever a standing run of **any** record-type scope recorded results pages the source refused to render, one further warning discloses that loss in aggregate: "Find My Car returned a server error for {n} results page(s) that could not be read after repeated attempts, so up to {n × 20} records near {date(s)} are missing from this collection." The count covers pages skipped outright *and* pages a resume could not re-read: the page a resume replays cannot have held the unrenderable record when it was committed, so an unreadable replay means that record, and whatever shifted onto the page with it, was never collected either. The runs counted are, per scope, its latest run **and** its last finished traversal, each pass being its own collection: a scope traversed again in full supersedes its earlier attempt, while a later short run — a one-page sample, an early stop — neither fills the hole a finished pass left nor may conceal it. Dates are the collection frontier recorded beside each skip, de-duplicated and ascending, and the clause is dropped entirely when none of them is a strictly valid `YYYY-MM-DD`. The warning does not depend on run status and deliberately survives a completed traversal, which is when nothing else would still report the hole. It is aggregate by design: page numbers, run identity, timestamps and every other cursor value stay internal, and malformed skip records are ignored rather than guessed at or allowed to fail the request.

## GET /api/meta
Unfiltered metadata; headline total/type counts use analytics. Per-source `count` is stored raw records; `analyticsCount` is that source's contribution after suppression. Counts and loaded bounds describe the actual database, not upstream claims.
```
{
  "total": 0,
  "dateRange": {"from": null, "to": null},
  "lastUpdated": null,
  "counting": {"view":"analytics","unit":"source_records","suppressed":0},
  "types": [{"code":"STLVEH","label":"Stolen vehicle","description":"...","confidence":"confirmed","count":0}],
  "sources": [{
    "id":"chicago-crimes","name":"Chicago crime reports","url":"https://data.cityofchicago.org/...",
    "status":"not_imported","count":0,"analyticsCount":0,"lastUpdated":null,"lastCompletedAt":null,
    "loadedDateRange":{"from":null,"to":null},"undated":0,"mapped":0,"unmapped":0,
    "coverage":"...","freshnessTtlSeconds":null,"staleCount":0,"latestRun":null,
    "backfill":{"inProgress":false,"order":null,"frontierDate":null,"coveredTypes":[]}
  }],
  "warnings": []
}
```
Known types appear at zero; preserve extra types found. Use verified labels from SOURCES.md. Official crime reports use STLVEH as the UI category, with description/source warnings that this is not equivalent to CPD operational status.

Source `status` enum: `not_imported`, `importing`, `partial`, `ready`, `failed`, `unavailable`. `ready` means the last requested bounded scope finished successfully, not complete historical coverage or current vehicle status. `status` is derived from the source's **coverage run**, not from its latest run (see below): a finished record-type-scoped pass covers a narrower population and must never report the source as a whole as `ready`. `lastUpdated` means last committed data write, not last successful reconciliation. `lastCompletedAt` remains unchanged on a failed/partial refresh. `staleCount` reflects TTL expiry at request time, independently of run status; historical crime rows have no operational freshness TTL.

When present, `latestRun` is a sanitized object with `id`, `status` (`running|partial|complete|failed|unavailable`), `startedAt`, `finishedAt`, `requestedDateRange`, `pageBudget`, `pagesCommitted`, `rowsSeen`, `reason`. It is the latest run of **any** scope. Counts describe run processing, not additional unique events. `reason` uses safe codes only — `budget_reached`, `schema_changed`, `access_denied`, `interrupted`, `request_failed`, `source_fault`, `no_results`, `traversal_complete` — and anything else stored publishes as null; never expose raw errors or request URLs containing private filters. Persist full replay parameters/cursors privately. Recover abandoned running runs as interrupted/partial, not permanently importing. Loaded bounds alone do not prove gap-free coverage. For CPD, even a complete traversal must carry an offset-pagination/unknown-retention warning.

### Coverage run and `backfill`
A run's **scope** is the `record_type` of its private query signature (`""` when the key is absent, as in every crimes run). The **coverage run** is the source's latest broad-scope run — the one with scope `""` — because only that traversal describes the source as a whole; a source with no broad-scope run falls back to its latest run. `status` and `backfill` both come from the coverage run, after the same stale-heartbeat conversion `latestRun` applies. A signature that cannot be parsed counts as broad scope and never fails the request.

**Recheck runs are never reported.** A targeted recheck (`ingestion recheck`, see SOURCES.md) re-reads a few dates the blank traversal lost to the source's listing rebuild, so its signature is the blank ascending one plus `"mode":"recheck"`. It covers dates, not the source, and it finishes while the historical traversal is still years behind — so it is excluded from the run ledger altogether: never the coverage run and so never `status` or `backfill`, never `latestRun`, never a covered type, never counted in the unreadable-pages warning, and never `lastCompletedAt`. Only a signature that parses and carries exactly the string `"recheck"` there is excluded; anything else keeps reading as a run of the source, as an unparseable signature always has.

`backfill` is always present:

- `inProgress` — true only when `order` is `oldest_first` and the coverage run's effective status is `running`, `partial` or `failed`. A complete or unavailable run, a descending sample and every crimes run give false.
- `order` — `oldest_first` when the coverage run's signature sorts ascending, `newest_first` when it sorts descending, otherwise null.
- `frontierDate` — `YYYY-MM-DD`, how far the traversal has actually got: the newest committed event date for `oldest_first`, the oldest for `newest_first`. Null when `order` is null, until the first page is committed after resuming from a cursor written before this field existed, and whenever the stored value is not a strictly valid calendar date. Dated Find My Car records **after** the frontier are only partially collected until the traversal finishes, so recent months — municipal `TOW` above all, since almost all of it is recent — are underrepresented and record-type counts are provisional.
- `coveredTypes` — record type codes whose own latest scoped traversal finished (`complete` with reason `traversal_complete`). Such a pass reads every date even while the broad backfill is behind, so those counts are no longer provisional *against the frontier*. That is a claim about date coverage, not about completeness: a scoped pass runs over the same live offset pagination and is subject to the same re-serves and skips as any other traversal. A later unfinished run of the same scope retracts the claim.

No other part of the private cursor or signature is ever published: page numbers, re-serve counters, skipped-page records and endpoints stay internal. Skipped pages reach the public surface only as the aggregate warning described above — a count, and the dates those pages sat near.

## GET /api/summary (+ common filters)
```
{
  "total": 0, "mapped": 0, "unmapped": 0, "undated": 0,
  "byType": [{"code":"STLVEH","count":0}],
  "monthly": [{"month":"2026-01","count":0}],
  "dateRange":{"from":null,"to":null},
  "counting":{"view":"analytics","unit":"source_records","suppressed":0},
  "warnings":[]
}
```
`mapped + unmapped = total`. `byType` is a facet count: it applies every filter except `types`, so each entry reports what selecting that type would return under the remaining date, source and search filters, and an unchecked type shows its real holdings instead of the zero its own exclusion would produce. It therefore does **not** sum to `total` whenever a type filter is active. Selected types with no matching records stay present at zero. Monthly counts include all selected dated records, not just mapped records. Return zero-filled months within selected/observed bounds, capped to the supported dataset span (2001 through the current Chicago calendar date). When no dated records or date bounds supply a range, return an empty monthly array. Undated records are counted separately, never assigned a synthetic month.

## GET /api/events (+ common filters)
`limit` default 25, max 100; `offset` default 0. Nonnegative integers required. Returns `{ "total":0, "limit":25, "offset":0, "events": [], "counting":{"view":"analytics","unit":"source_records","suppressed":0}, "warnings":[] }`. Sort occurredAt descending, nulls last, then id ascending. Pagination is deterministic for unchanged data, not a snapshot across concurrent writes.

Event:
```
{"id":"opaque-public-id","recordType":"STLVEH","occurredAt":"2026-01-01T12:00:00","block":"001XX W EXAMPLE ST","latitude":null,"longitude":null,"locationMethod":"unmapped","source":"chicago-crimes","description":"MOTOR VEHICLE THEFT","make":null,"year":null,"lastSeenAt":null,"freshness":"not_applicable","overlap":"none"}
```
Public IDs must not encode private identifiers; use a persistent opaque ID where source identity includes sensitive fields. `year` is vehicle model year, never event year. `block` is normalized hundred-block occurrence text or null; never expose precise CPD numbers or pound/storage locations. Search uses this same normalized text. `locationMethod`: source / block-centroid / unmapped. `source` coordinates are permitted only for verified official block-level crime geography; CPD maps only to a local block centroid. Invalid/ambiguous locations have both coordinates null. Approximate geography must be labeled.

`overlap`: `matched_crime_case|none`; matched CPD rows are visible only in records view, without exposing matching identifiers. `none` means no known match, not proof of uniqueness. `freshness`: `recent_observation|stale|unknown|not_applicable`. CPD uses last-seen time and a configured, documented TTL evaluated on every read; missing observation evidence is unknown, expired evidence is stale. Historical crime rows use not_applicable. Even recent_observation does not mean currently missing/held. Retained stale observations remain historical records with clear labels, never a current inventory. Partial runs cannot establish that unseen rows disappeared.

## GET /api/map (+ common filters)
`mode=points|heatmap` (default points). Points limit fixed at 3000; response includes `truncated` and full matched mapped total. Grid aggregation uses every matching mapped row, not the first 3000. `cell` numeric optional .002 to .05 degrees, default .005; invalid values return 400.
```
{"mode":"points","total":1,"truncated":false,"points":[{"id":"opaque-public-id","latitude":41.88,"longitude":-87.63,"recordType":"STLVEH","block":"001XX W EXAMPLE ST","occurredAt":null,"source":"chicago-crimes","locationMethod":"source","freshness":"not_applicable","overlap":"none"}],"cells":[],"counting":{"view":"analytics","unit":"source_records","suppressed":0},"warnings":[]}
```
```
{"mode":"heatmap","total":0,"truncated":false,"points":[],"cells":[],"cellSize":0.005,"counting":{"view":"analytics","unit":"source_records","suppressed":0},"warnings":[]}
```
Each cell is `{ "latitude":41.88, "longitude":-87.63, "count":25 }`; coordinates denote the **cell center**, not its south-west anchor. Render bounds at center ± cellSize/2 in both dimensions. Cell counts sum to mapped total. Points use the same ordering as events. Heatmap cells use a sequential single-hue ramp and explain counts are not population/parking-adjusted rates or current vehicle locations. No claim of precise addresses. Per-response queries should share one database read snapshot so totals and returned rows/cells agree during ingestion.

## GET /api/health
`{"ok":true}` after successful database query. Database health does not imply imports are complete or fresh; use meta for coverage.

## Runtime
Vite dev port 5173 proxies /api to Express port 3001. `npm run dev` starts both. `npm run build` typechecks and builds UI. `npm start` starts API serving dist/. `DATABASE_PATH` defaults to data/vehicles.sqlite; init creates schema on empty DB. `PORT` defaults 3001; bind localhost by default with configurable HOST for deployment.
