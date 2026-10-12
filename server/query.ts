import type { DatabaseSync } from 'node:sqlite';
import { all, get, num, str } from './db';
import { CPD_SOURCE_ID, CRIME_SOURCE_ID } from './catalog';
import { likePattern, MAP_POINT_LIMIT, type Filters, type Paging, type View } from './validate';
import type { GeographyScheme, SourceCount } from '../shared/api';
import {
  getCompiledGeography,
  selectedAreaComponentBounds,
  type CandidateAreaBounds,
  type CompiledCatalog,
} from './geography';

/**
 * Default analytics suppression, expressed once and reused by every endpoint so totals,
 * tables, maps and monthly buckets cannot drift apart.
 *
 * Only Find My Car STLVEH rows whose nonempty normalized case key exactly matches a loaded
 * official motor-vehicle-theft report are suppressed. Tows, other types and other sources are
 * never suppressed, and nothing is inferred from dates, locations or vehicle attributes.
 * Because it is evaluated live, adding or correcting either side relinks automatically.
 */
const SUPPRESSED_SQL = `(
  e.source_id = '${CPD_SOURCE_ID}' AND e.record_type = 'STLVEH' AND EXISTS (
    SELECT 1
      FROM event_case_keys ck
      JOIN event_case_keys mk ON mk.case_key = ck.case_key
      JOIN events ce ON ce.id = mk.event_id AND ce.source_id = '${CRIME_SOURCE_ID}'
     WHERE ck.event_id = e.id AND ck.case_key <> ''
  )
)`;

/**
 * Public geography semantics: a row is mapped only when both coordinates are present and its
 * stored location method is not 'unmapped'. Missing paired coordinates are treated as 'unmapped'.
 */
export const MAPPED_SQL =
  "e.latitude IS NOT NULL AND e.longitude IS NOT NULL AND e.location_method <> 'unmapped'";

export const PUBLIC_LOCATION_METHOD_SQL = `CASE WHEN ${MAPPED_SQL} THEN e.location_method ELSE 'unmapped' END`;

/**
 * Calendar weekday 1=Monday..7=Sunday derived via proleptic Gregorian integer arithmetic.
 * Never calls volatile date/time functions so pure SELECT queries remain memoizable in ReadCache.
 */
export const ISO_WEEKDAY_SQL = `CASE WHEN ((
  (CAST(substr(e.occurred_date, 1, 4) AS INTEGER) - CASE WHEN CAST(substr(e.occurred_date, 6, 2) AS INTEGER) < 3 THEN 1 ELSE 0 END)
  + (CAST(substr(e.occurred_date, 1, 4) AS INTEGER) - CASE WHEN CAST(substr(e.occurred_date, 6, 2) AS INTEGER) < 3 THEN 1 ELSE 0 END) / 4
  - (CAST(substr(e.occurred_date, 1, 4) AS INTEGER) - CASE WHEN CAST(substr(e.occurred_date, 6, 2) AS INTEGER) < 3 THEN 1 ELSE 0 END) / 100
  + (CAST(substr(e.occurred_date, 1, 4) AS INTEGER) - CASE WHEN CAST(substr(e.occurred_date, 6, 2) AS INTEGER) < 3 THEN 1 ELSE 0 END) / 400
  + CASE CAST(substr(e.occurred_date, 6, 2) AS INTEGER)
      WHEN 1 THEN 0 WHEN 2 THEN 3 WHEN 3 THEN 2 WHEN 4 THEN 5
      WHEN 5 THEN 0 WHEN 6 THEN 3 WHEN 7 THEN 5 WHEN 8 THEN 1
      WHEN 9 THEN 4 WHEN 10 THEN 6 WHEN 11 THEN 2 WHEN 12 THEN 4
    END
  + CAST(substr(e.occurred_date, 9, 2) AS INTEGER)
) % 7) = 0 THEN 7 ELSE ((
  (CAST(substr(e.occurred_date, 1, 4) AS INTEGER) - CASE WHEN CAST(substr(e.occurred_date, 6, 2) AS INTEGER) < 3 THEN 1 ELSE 0 END)
  + (CAST(substr(e.occurred_date, 1, 4) AS INTEGER) - CASE WHEN CAST(substr(e.occurred_date, 6, 2) AS INTEGER) < 3 THEN 1 ELSE 0 END) / 4
  - (CAST(substr(e.occurred_date, 1, 4) AS INTEGER) - CASE WHEN CAST(substr(e.occurred_date, 6, 2) AS INTEGER) < 3 THEN 1 ELSE 0 END) / 100
  + (CAST(substr(e.occurred_date, 1, 4) AS INTEGER) - CASE WHEN CAST(substr(e.occurred_date, 6, 2) AS INTEGER) < 3 THEN 1 ELSE 0 END) / 400
  + CASE CAST(substr(e.occurred_date, 6, 2) AS INTEGER)
      WHEN 1 THEN 0 WHEN 2 THEN 3 WHEN 3 THEN 2 WHEN 4 THEN 5
      WHEN 5 THEN 0 WHEN 6 THEN 3 WHEN 7 THEN 5 WHEN 8 THEN 1
      WHEN 9 THEN 4 WHEN 10 THEN 6 WHEN 11 THEN 2 WHEN 12 THEN 4
    END
  + CAST(substr(e.occurred_date, 9, 2) AS INTEGER)
) % 7) END`;

export interface WhereClause {
  sql: string;
  params: unknown[];
}

export interface AreaPredicateClause {
  /** Candidate bounding-box disjunction SQL (`(e.latitude >= ? AND ...) OR ...`). */
  candidateBoundsSql: string;
  /** Parameters for `candidateBoundsSql` (`[south, north, west, east, ...]`). */
  candidateBoundsParams: number[];
  /** Complete SQL predicate including MAPPED_SQL, candidate bounds, and lazy CASE-guarded exact atlas_area. */
  sql: string;
  /** Complete bound parameters for `sql`. */
  params: unknown[];
  /** The resolved candidate component bounds from the catalog. */
  bounds: readonly CandidateAreaBounds[];
}

/**
 * Builds a parameterized area predicate that prunes candidate rows by selected polygon
 * component bounding boxes before evaluating the authoritative scalar `atlas_area`.
 *
 * Guarded inside lazy SQL `CASE` so SQLite's query optimizer cannot invoke the JavaScript
 * scalar function on rows outside the selected component boxes, even under complex joins,
 * facets or alternative index selections.
 */
export function buildAreaPredicate(
  scheme: GeographyScheme,
  areas: readonly string[],
  catalog: CompiledCatalog = getCompiledGeography(scheme),
): AreaPredicateClause {
  if (areas.length === 0) {
    return {
      candidateBoundsSql: '1 = 0',
      candidateBoundsParams: [],
      sql: '1 = 0',
      params: [],
      bounds: Object.freeze([]),
    };
  }

  const canonicalAreas = Array.from(new Set(areas)).sort((a, b) => Number(a) - Number(b));
  const bounds = selectedAreaComponentBounds(catalog, canonicalAreas);
  if (bounds.length === 0) {
    return {
      candidateBoundsSql: '1 = 0',
      candidateBoundsParams: [],
      sql: '1 = 0',
      params: [],
      bounds: Object.freeze([]),
    };
  }

  const boxClauses = bounds.map(
    () => '(e.latitude >= ? AND e.latitude <= ? AND e.longitude >= ? AND e.longitude <= ?)',
  );
  const candidateBoundsSql =
    boxClauses.length === 1 ? boxClauses[0] : `(${boxClauses.join(' OR ')})`;
  const candidateBoundsParams = bounds.flatMap((b) => [b.south, b.north, b.west, b.east]);

  const matchSql =
    canonicalAreas.length === 1
      ? 'atlas_area(?, e.latitude, e.longitude) = ?'
      : `atlas_area(?, e.latitude, e.longitude) IN (${canonicalAreas.map(() => '?').join(', ')})`;
  const matchParams: unknown[] = [scheme, ...canonicalAreas];

  const guardedSql = `CASE WHEN (${MAPPED_SQL}) AND ${candidateBoundsSql} THEN ${matchSql} ELSE 0 END`;
  const sql = `(${MAPPED_SQL}) AND ${candidateBoundsSql} AND (${guardedSql})`;
  const params: unknown[] = [...candidateBoundsParams, ...candidateBoundsParams, ...matchParams];

  return {
    candidateBoundsSql,
    candidateBoundsParams,
    sql,
    params,
    bounds,
  };
}

/**
 * Suppression is applied before the user filters: a CPD-only analytics view still excludes
 * matched theft rows even when the matching crime row falls outside the selected filters.
 */
export function buildWhere(filters: Filters, view: View): WhereClause {
  const parts: string[] = ['1 = 1'];
  const params: unknown[] = [];

  if (view === 'analytics') {
    parts.push(`NOT ${SUPPRESSED_SQL}`);
  }

  if (filters.types !== null) {
    if (filters.types.length === 0) {
      parts.push('1 = 0');
    } else {
      parts.push(`e.record_type IN (${filters.types.map(() => '?').join(', ')})`);
      params.push(...filters.types);
    }
  }

  if (filters.from) {
    parts.push('e.occurred_date IS NOT NULL AND e.occurred_date >= ?');
    params.push(filters.from);
  }
  if (filters.to) {
    parts.push('e.occurred_date IS NOT NULL AND e.occurred_date <= ?');
    params.push(filters.to);
  }

  const dated = filters.dated ?? 'all';
  if (dated === 'known') {
    parts.push('e.occurred_date IS NOT NULL');
  } else if (dated === 'unknown') {
    parts.push('e.occurred_date IS NULL');
  }

  if (filters.q) {
    parts.push("e.block IS NOT NULL AND UPPER(e.block) LIKE ? ESCAPE '\\'");
    params.push(likePattern(filters.q));
  }

  if (filters.sources !== undefined && filters.sources !== null) {
    if (filters.sources.length === 0) {
      parts.push('1 = 0');
    } else if (filters.sources.length === 1) {
      parts.push('e.source_id = ?');
      params.push(filters.sources[0]);
    } else {
      parts.push(`e.source_id IN (${filters.sources.map(() => '?').join(', ')})`);
      params.push(...filters.sources);
    }
  } else if (filters.source) {
    parts.push('e.source_id = ?');
    params.push(filters.source);
  }

  if (filters.locations !== undefined && filters.locations !== null) {
    if (filters.locations.length === 0) {
      parts.push('1 = 0');
    } else if (filters.locations.length === 1) {
      parts.push(`(${PUBLIC_LOCATION_METHOD_SQL}) = ?`);
      params.push(filters.locations[0]);
    } else {
      parts.push(
        `(${PUBLIC_LOCATION_METHOD_SQL}) IN (${filters.locations.map(() => '?').join(', ')})`,
      );
      params.push(...filters.locations);
    }
  }

  if (filters.bbox) {
    const [west, south, east, north] = filters.bbox;
    parts.push(
      `(${MAPPED_SQL}) AND e.latitude >= ? AND e.latitude <= ? AND e.longitude >= ? AND e.longitude <= ?`,
    );
    params.push(south, north, west, east);
  }

  if (filters.weekdays !== undefined && filters.weekdays !== null) {
    if (filters.weekdays.length === 0) {
      parts.push('1 = 0');
    } else if (filters.weekdays.length === 1) {
      parts.push(`e.occurred_date IS NOT NULL AND (${ISO_WEEKDAY_SQL}) = ?`);
      params.push(filters.weekdays[0]);
    } else {
      parts.push(
        `e.occurred_date IS NOT NULL AND (${ISO_WEEKDAY_SQL}) IN (${filters.weekdays.map(() => '?').join(', ')})`,
      );
      params.push(...filters.weekdays);
    }
  }

  if (filters.areas !== undefined && filters.areas !== null) {
    if (filters.areas.length === 0) {
      parts.push('1 = 0');
    } else {
      const scheme = filters.areaScheme ?? 'police';
      const areaPredicate = buildAreaPredicate(scheme, filters.areas);
      parts.push(areaPredicate.sql);
      params.push(...areaPredicate.params);
    }
  }

  return { sql: parts.join(' AND '), params };
}

/**
 * Facet counts for the record-type control apply every filter except the type selection,
 * so each type reports what selecting it would return under the current date, source, location,
 * datedness and search filters. Reusing the fully-filtered clause here would report zero for
 * every unchecked type, which reads as "this type holds no records" rather than "you filtered
 * it out" — with one preset selected the sidebar claimed the database held no stolen vehicles.
 * This is the deliberate marginal-facet exception to the shared-clause rule above; totals,
 * tables, maps and monthly buckets all still use buildWhere so they cannot drift apart.
 */
export function buildFacetWhere(filters: Filters, view: View): WhereClause {
  return buildWhere({ ...filters, types: null }, view);
}

/**
 * Marginal facet counts for the source control apply every filter except source selection
 * (`source` and `sources`), so each registered source reports what selecting it would return
 * under the remaining type, date, location, datedness and search filters.
 */
export function buildSourceFacetWhere(filters: Filters, view: View): WhereClause {
  return buildWhere({ ...filters, source: null, sources: null }, view);
}

export interface CountingBlock {
  view: View;
  unit: 'source_records';
  suppressed: number;
}

/** Rows that satisfy the same filters but are excluded by analytics suppression. */
export function countSuppressed(db: DatabaseSync, filters: Filters, view: View): number {
  if (view === 'records') return 0;
  const raw = buildWhere(filters, 'records');
  const row = get(
    db,
    `SELECT COUNT(*) AS c FROM events e WHERE ${raw.sql} AND ${SUPPRESSED_SQL}`,
    raw.params,
  );
  return num(row?.c);
}

export function counting(db: DatabaseSync, filters: Filters, view: View): CountingBlock {
  return { view, unit: 'source_records', suppressed: countSuppressed(db, filters, view) };
}

export interface Totals {
  total: number;
  mapped: number;
  unmapped: number;
  undated: number;
}

export function totals(db: DatabaseSync, where: WhereClause): Totals {
  const row = get(
    db,
    `SELECT COUNT(*) AS total,
            SUM(CASE WHEN ${MAPPED_SQL} THEN 1 ELSE 0 END) AS mapped,
            SUM(CASE WHEN e.occurred_date IS NULL THEN 1 ELSE 0 END) AS undated
       FROM events e
      WHERE ${where.sql}`,
    where.params,
  );
  const total = num(row?.total);
  const mapped = num(row?.mapped);
  return { total, mapped, unmapped: total - mapped, undated: num(row?.undated) };
}

/**
 * Counts per record type. `where` is expected to come from buildFacetWhere, so these do not
 * sum to the summary total whenever a type filter is active.
 */
export function byType(db: DatabaseSync, where: WhereClause, selected: string[] | null) {
  const rows = all(
    db,
    `SELECT e.record_type AS code, COUNT(*) AS count
       FROM events e
      WHERE ${where.sql}
      GROUP BY e.record_type`,
    where.params,
  );
  const counts = new Map<string, number>();
  for (const row of rows) counts.set(String(row.code), num(row.count));
  // Explicitly selected types stay visible at zero so the UI can reflect the selection.
  if (selected) for (const code of selected) if (!counts.has(code)) counts.set(code, 0);
  return Array.from(counts.entries())
    .map(([code, count]) => ({ code, count }))
    .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code));
}

/**
 * Counts per source. `where` is expected to come from buildSourceFacetWhere, and registered
 * sources stay present at zero.
 */
export function bySource(
  db: DatabaseSync,
  where: WhereClause,
  knownSourceIds: readonly string[],
): SourceCount[] {
  const rows = all(
    db,
    `SELECT e.source_id AS id, COUNT(*) AS count
       FROM events e
      WHERE ${where.sql}
      GROUP BY e.source_id`,
    where.params,
  );
  const counts = new Map<string, number>();
  for (const id of knownSourceIds) counts.set(id, 0);
  for (const row of rows) counts.set(String(row.id), num(row.count));
  return Array.from(counts.entries()).map(([id, count]) => ({ id, count }));
}

export function dateBounds(
  db: DatabaseSync,
  where: WhereClause,
): { from: string | null; to: string | null } {
  const row = get(
    db,
    `SELECT MIN(e.occurred_date) AS lo, MAX(e.occurred_date) AS hi
       FROM events e
      WHERE ${where.sql} AND e.occurred_date IS NOT NULL`,
    where.params,
  );
  return { from: str(row?.lo), to: str(row?.hi) };
}

/** Current Chicago calendar date; monthly buckets never run past it. */
export function chicagoToday(now: Date = new Date()): string {
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: 'America/Chicago',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(now);
}

export function nextMonth(month: string): string {
  const year = Number(month.slice(0, 4));
  const value = Number(month.slice(5, 7));
  return value === 12
    ? `${year + 1}-01`
    : `${year}-${String(value + 1).padStart(2, '0')}`;
}

export interface MonthlyBucket {
  month: string;
  count: number;
}

/**
 * Zero-filled monthly buckets across the selected or observed bounds, capped to the supported
 * dataset span (2001 through the current Chicago month). Undated records are never given a
 * synthetic month; they are reported separately as `undated`.
 */
export function monthly(
  db: DatabaseSync,
  where: WhereClause,
  filters: Filters,
  now: Date = new Date(),
): MonthlyBucket[] {
  const observed = dateBounds(db, where);
  const startDate = filters.from ?? observed.from;
  const endDate = filters.to ?? observed.to;
  if (!startDate || !endDate) return [];

  const supportedEnd = chicagoToday(now).slice(0, 7);
  let month = startDate.slice(0, 7);
  const end = endDate.slice(0, 7);
  if (month < '2001-01') month = '2001-01';
  const last = end > supportedEnd ? supportedEnd : end;
  if (month > last) return [];

  const rows = all(
    db,
    `SELECT substr(e.occurred_date, 1, 7) AS month, COUNT(*) AS count
       FROM events e
      WHERE ${where.sql} AND e.occurred_date IS NOT NULL
      GROUP BY month`,
    where.params,
  );
  const counts = new Map<string, number>();
  for (const row of rows) counts.set(String(row.month), num(row.count));

  const buckets: MonthlyBucket[] = [];
  while (month <= last) {
    buckets.push({ month, count: counts.get(month) ?? 0 });
    month = nextMonth(month);
  }
  return buckets;
}

/** Public field allowlist. No VIN, plate, RD/case, inventory number or precise address. */
const EVENT_COLUMNS = `e.public_id        AS publicId,
       e.record_type      AS recordType,
       e.occurred_at      AS occurredAt,
       e.block            AS block,
       e.latitude         AS latitude,
       e.longitude        AS longitude,
       e.location_method  AS locationMethod,
       e.source_id        AS source,
       e.description      AS description,
       e.vehicle_make     AS make,
       e.vehicle_year     AS year,
       e.last_seen_at     AS lastSeenAt,
       ${SUPPRESSED_SQL}  AS matchedCase`;

const EVENT_ORDER = 'ORDER BY (e.occurred_at IS NULL) ASC, e.occurred_at DESC, e.id ASC';

export interface SerializeContext {
  /** source id -> observation TTL in seconds (null = freshness not applicable). */
  ttlBySource: Map<string, number | null>;
  nowMs: number;
}

export type Freshness = 'recent_observation' | 'stale' | 'unknown' | 'not_applicable';

export function freshnessFor(
  sourceId: string,
  lastSeenAt: string | null,
  ctx: SerializeContext,
): Freshness {
  const ttl = ctx.ttlBySource.get(sourceId) ?? null;
  if (ttl === null) return 'not_applicable';
  if (!lastSeenAt) return 'unknown';
  const seen = Date.parse(lastSeenAt.endsWith('Z') ? lastSeenAt : `${lastSeenAt}Z`);
  if (!Number.isFinite(seen)) return 'unknown';
  // Evaluated on every read, so observations expire without any collector run.
  return ctx.nowMs - seen <= ttl * 1000 ? 'recent_observation' : 'stale';
}

function utc(value: string | null): string | null {
  if (!value) return null;
  return value.endsWith('Z') ? value : `${value}Z`;
}

export interface PublicEvent {
  id: string;
  recordType: string;
  occurredAt: string | null;
  block: string | null;
  latitude: number | null;
  longitude: number | null;
  locationMethod: string;
  source: string;
  description: string | null;
  make: string | null;
  year: number | null;
  lastSeenAt: string | null;
  freshness: Freshness;
  overlap: 'matched_crime_case' | 'none';
}

function toPublicEvent(row: Record<string, unknown>, ctx: SerializeContext): PublicEvent {
  const source = String(row.source);
  const lastSeenAt = utc(str(row.lastSeenAt));
  const latitude = row.latitude === null || row.latitude === undefined ? null : Number(row.latitude);
  const longitude = row.longitude === null || row.longitude === undefined ? null : Number(row.longitude);
  const method = String(row.locationMethod);
  const mapped = latitude !== null && longitude !== null && method !== 'unmapped';
  return {
    id: String(row.publicId),
    recordType: String(row.recordType),
    occurredAt: str(row.occurredAt),
    block: str(row.block),
    latitude: mapped ? latitude : null,
    longitude: mapped ? longitude : null,
    locationMethod: mapped ? method : 'unmapped',
    source,
    description: str(row.description),
    make: str(row.make),
    year: row.year === null || row.year === undefined ? null : num(row.year),
    lastSeenAt,
    freshness: freshnessFor(source, lastSeenAt, ctx),
    overlap: num(row.matchedCase) === 1 ? 'matched_crime_case' : 'none',
  };
}

export function listEvents(
  db: DatabaseSync,
  where: WhereClause,
  paging: Paging,
  ctx: SerializeContext,
): PublicEvent[] {
  if (paging.limit === 0) return [];
  const rows = all(
    db,
    `SELECT ${EVENT_COLUMNS} FROM events e WHERE ${where.sql} ${EVENT_ORDER} LIMIT ? OFFSET ?`,
    [...where.params, paging.limit, paging.offset],
  );
  return rows.map((row) => toPublicEvent(row, ctx));
}

export interface MapPoint {
  id: string;
  latitude: number;
  longitude: number;
  recordType: string;
  block: string | null;
  occurredAt: string | null;
  source: string;
  locationMethod: string;
  freshness: Freshness;
  overlap: 'matched_crime_case' | 'none';
}

export function countMapped(db: DatabaseSync, where: WhereClause): number {
  const row = get(
    db,
    `SELECT COUNT(*) AS c FROM events e WHERE ${where.sql} AND ${MAPPED_SQL}`,
    where.params,
  );
  return num(row?.c);
}

/**
 * Up to MAP_POINT_LIMIT points, returned in the events ordering. When more mapped rows match,
 * the points are an evenly spaced sample of them, not their newest end: the matching rows are
 * ranked from 0 in table (id) order and rank r is kept when (r × limit) mod total < limit. That
 * keeps exactly `limit` rows, with gaps between kept ranks that differ by at most one, so the
 * sample follows the selection in proportion to its records. The newest matching row is not
 * guaranteed to be in it.
 *
 * Ranking is by id on purpose. Ranking in the events ordering needs a sort of every matching
 * row and was measured to block the event loop for much longer than the 400 ms this synchronous
 * call may take; ranking by id walks the table once with no sort. Timings are measurements, not
 * guarantees: see the dated figures in the project docs.
 *
 * The newest 3000 used to be drawn instead, and on the default selection they could all come from
 * the most recent Find My Car tows, so the default map showed no official theft reports. The
 * heatmap is unaffected: listMapCells still aggregates every matching row.
 *
 * The sample is not guaranteed to cover every period or source: a period or source with few
 * matching records may have few points or none.
 *
 * `total` must be countMapped under the same clause, in the same read snapshot. SQLite's %
 * casts both operands to INTEGER, so the REAL that node:sqlite binds for a JS number is safe.
 */
export function listMapPoints(
  db: DatabaseSync,
  where: WhereClause,
  ctx: SerializeContext,
  total: number,
): MapPoint[] {
  const rows =
    total <= MAP_POINT_LIMIT
      ? all(
          db,
          `SELECT ${EVENT_COLUMNS} FROM events e WHERE ${where.sql} AND ${MAPPED_SQL} ${EVENT_ORDER} LIMIT ?`,
          [...where.params, MAP_POINT_LIMIT],
        )
      : all(
          db,
          `SELECT ${EVENT_COLUMNS}
             FROM (SELECT e.id AS id, ROW_NUMBER() OVER (ORDER BY e.id) - 1 AS rn
                     FROM events e
                    WHERE ${where.sql} AND ${MAPPED_SQL}) ranked
             JOIN events e ON e.id = ranked.id
            WHERE (ranked.rn * ?) % ? < ?
            ${EVENT_ORDER}
            LIMIT ?`,
          [...where.params, MAP_POINT_LIMIT, total, MAP_POINT_LIMIT, MAP_POINT_LIMIT],
        );
  return rows.map((row) => {
    const event = toPublicEvent(row, ctx);
    return {
      id: event.id,
      latitude: event.latitude as number,
      longitude: event.longitude as number,
      recordType: event.recordType,
      block: event.block,
      occurredAt: event.occurredAt,
      source: event.source,
      locationMethod: event.locationMethod,
      freshness: event.freshness,
      overlap: event.overlap,
    };
  });
}

export interface MapCell {
  latitude: number;
  longitude: number;
  count: number;
}

/**
 * Grid aggregation over every matching mapped row, not just the 3000 sampled points.
 * FLOOR() is emulated so the query works on SQLite builds without math functions.
 */
export function floorDiv(column: string): string {
  return `(CAST(${column} / ? AS INTEGER) - CASE WHEN ${column} < 0 AND ${column} / ? <> CAST(${column} / ? AS INTEGER) THEN 1 ELSE 0 END)`;
}

export function listMapCells(db: DatabaseSync, where: WhereClause, cell: number): MapCell[] {
  const rows = all(
    db,
    `SELECT ${floorDiv('e.latitude')} AS gy, ${floorDiv('e.longitude')} AS gx, COUNT(*) AS count
       FROM events e
      WHERE ${where.sql} AND ${MAPPED_SQL}
      GROUP BY gy, gx
      ORDER BY count DESC, gy ASC, gx ASC`,
    [cell, cell, cell, cell, cell, cell, ...where.params],
  );
  const round = (value: number) => Number(value.toFixed(6));
  return rows.map((row) => ({
    latitude: round((num(row.gy) + 0.5) * cell),
    longitude: round((num(row.gx) + 0.5) * cell),
    count: num(row.count),
  }));
}
