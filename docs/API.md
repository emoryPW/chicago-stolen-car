# API contract v1

All endpoints return JSON. Errors: `{ "error": "human-readable message" }` with HTTP 400/500. No vehicle identifiers. Dates are Chicago local calendar strings `YYYY-MM-DD` / timestamps `YYYY-MM-DDTHH:mm:ss` without a fabricated UTC suffix. Missing values null.

## Common filters
`types=TOW,PVTTOW,STLVEH` (omitted = all, empty = none); `from=YYYY-MM-DD`; `to=YYYY-MM-DD` (inclusive); `q=` occurrence block substring; `source=` exact source id (omitted = all). Types unknown to the app are allowed if a safe short code. All database values parameterized. Date range inversion/invalid inputs return 400. Counts exclude deduplicated CPD theft records if cross-source matching is supported; otherwise never claim unique incidents and explain possible overlaps.

## GET /api/meta
```
{
  "total": 0,
  "dateRange": {"from": null, "to": null},
  "lastUpdated": null,
  "types": [{"code":"STLVEH","label":"Stolen vehicle","description":"...","confidence":"confirmed","count":0}],
  "sources": [{"id":"chicago-crimes","name":"Chicago crime reports","url":"https://data.cityofchicago.org/...","status":"not_imported","count":0,"lastUpdated":null,"coverage":"..."}],
  "warnings": ["..."]
}
```
`status` is an informative string (e.g. ready, partial, unavailable, not_imported). Known types appear at zero; preserve extra types found. Meanings/confidence will be finalized from research. Source count/coverage reflect actual database, not upstream claims.

## GET /api/summary (+ common filters)
```
{
  "total": 0, "mapped": 0, "unmapped": 0,
  "byType": [{"code":"STLVEH","count":0}],
  "monthly": [{"month":"2026-01","count":0}],
  "dateRange":{"from":null,"to":null}
}
```
Monthly counts include all selected records, not just mapped records. Return zero-filled months within selected/observed bounds, bounded to a reasonable supported historical span.

## GET /api/events (+ common filters)
`limit` default 25, max 100; `offset` default 0. Returns `{ "total":0, "limit":25, "offset":0, "events": [] }`. Sort occurredAt descending then id.

Event:
```
{"id":"source:stable-id","recordType":"STLVEH","occurredAt":"2026-01-01T12:00:00","block":"001XX W EXAMPLE ST","latitude":null,"longitude":null,"locationMethod":"unmapped","source":"chicago-crimes","description":"MOTOR VEHICLE THEFT","make":null,"year":null}
```
`locationMethod`: source / block-centroid / unmapped; approximate geography explicitly labeled. Unknown dates stay null; date filters exclude undated records.

## GET /api/map (+ common filters)
`mode=points|heatmap` (default points). Points limit fixed at 3000; response includes `truncated` and full matched mapped total. Grid aggregation uses every matching mapped row, not the first 3000. `cell` numeric optional .002 to .05 degrees, default .005.
```
{"mode":"points","total":0,"truncated":false,"points":[{"id":"...","latitude":41.88,"longitude":-87.63,"recordType":"STLVEH","block":"...","occurredAt":"...","source":"chicago-crimes","locationMethod":"source"}],"cells":[]}
```
```
{"mode":"heatmap","total":0,"truncated":false,"points":[],"cells":[{"latitude":41.88,"longitude":-87.63,"count":25}],"cellSize":0.005}
```
Heatmap cells use a sequential single-hue ramp and explain counts are not population/parking-adjusted rates. No claim of precise addresses.

## GET /api/health
`{"ok":true}` after successful database query.

## Runtime
Vite dev port 5173 proxies /api to Express port 3001. `npm run dev` starts both. `npm run build` typechecks and builds UI. `npm start` starts API serving dist/. `DATABASE_PATH` defaults to data/vehicles.sqlite; init creates schema on empty DB. `PORT` defaults 3001; bind localhost by default with configurable HOST for deployment.
