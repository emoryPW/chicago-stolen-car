import type { DatabaseSync } from 'node:sqlite';
import {
  ANALYSIS_MONTHLY_CAP_MONTHS,
  ISO_WEEKDAYS,
  LOCATION_METHODS,
  type AnalysisCompositionRow,
  type AnalysisMappingRow,
  type AnalysisMonthly,
  type AnalysisMonthlyBucket,
  type AnalysisResponse,
  type AnalysisWeekday,
  type AnalysisWeekdayBucket,
  type IsoWeekday,
} from '../shared/api';
import type { Config } from './config';
import { all, num } from './db';
import { buildWarnings } from './meta';
import {
  buildWhere,
  chicagoToday,
  counting,
  dateBounds,
  PUBLIC_LOCATION_METHOD_SQL,
  totals,
  type WhereClause,
} from './query';
import { isValidDate, selectedSourceIds, type Filters } from './validate';

const MONTH_OFFSETS = [0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4] as const;

/**
 * Proleptic Gregorian weekday (1 = Monday .. 7 = Sunday) from a YYYY-MM-DD calendar date.
 * Uses pure integer calendar arithmetic so recorded calendar dates are never converted into
 * UTC/local timestamps or shifted across timezones.
 */
export function isoWeekday(calendarDate: string): IsoWeekday | null {
  if (!isValidDate(calendarDate)) return null;
  let year = Number(calendarDate.slice(0, 4));
  const month = Number(calendarDate.slice(5, 7));
  const day = Number(calendarDate.slice(8, 10));
  if (month < 3) year -= 1;
  const dow =
    (year +
      Math.floor(year / 4) -
      Math.floor(year / 100) +
      Math.floor(year / 400) +
      MONTH_OFFSETS[month - 1] +
      day) %
    7;
  return (dow === 0 ? 7 : dow) as IsoWeekday;
}

function monthIndex(yearMonth: string): number {
  const year = Number(yearMonth.slice(0, 4));
  const month = Number(yearMonth.slice(5, 7));
  return year * 12 + (month - 1);
}

function monthFromIndex(index: number): string {
  const year = Math.floor(index / 12);
  const month = (index % 12) + 1;
  return `${String(year).padStart(4, '0')}-${String(month).padStart(2, '0')}`;
}

interface DailySourceRow {
  source: string;
  occurredDate: string;
  count: number;
}

/**
 * Memoized plain SELECT of daily source counts for the active filter clause.
 * Both monthly and weekday series are derived in-memory from these daily rows so no
 * volatile SQL date functions are used and current-month caps can be evaluated per request.
 */
function readDailySourceCounts(db: DatabaseSync, where: WhereClause): DailySourceRow[] {
  const rows = all(
    db,
    `SELECT e.source_id AS source, e.occurred_date AS occurredDate, COUNT(*) AS count
       FROM events e
      WHERE ${where.sql} AND e.occurred_date IS NOT NULL
      GROUP BY e.source_id, e.occurred_date
      ORDER BY e.occurred_date ASC, e.source_id ASC`,
    where.params,
  );
  return rows.map((row) => ({
    source: String(row.source),
    occurredDate: String(row.occurredDate),
    count: num(row.count),
  }));
}

function buildComposition(db: DatabaseSync, where: WhereClause): AnalysisCompositionRow[] {
  const rows = all(
    db,
    `SELECT e.source_id AS source, e.record_type AS recordType, COUNT(*) AS count
       FROM events e
      WHERE ${where.sql}
      GROUP BY e.source_id, e.record_type
      ORDER BY e.source_id ASC, count DESC, e.record_type ASC`,
    where.params,
  );
  return rows.map((row) => ({
    source: String(row.source),
    recordType: String(row.recordType),
    count: num(row.count),
  }));
}

function buildMapping(
  db: DatabaseSync,
  where: WhereClause,
  activeSources: readonly string[],
): AnalysisMappingRow[] {
  const rows = all(
    db,
    `SELECT e.source_id AS source,
            ${PUBLIC_LOCATION_METHOD_SQL} AS locationMethod,
            COUNT(*) AS count
       FROM events e
      WHERE ${where.sql}
      GROUP BY e.source_id, locationMethod`,
    where.params,
  );
  const counts = new Map<string, number>();
  for (const row of rows) {
    counts.set(`${String(row.source)}\u0000${String(row.locationMethod)}`, num(row.count));
  }
  const mapping: AnalysisMappingRow[] = [];
  for (const source of activeSources) {
    for (const locationMethod of LOCATION_METHODS) {
      mapping.push({
        source,
        locationMethod,
        count: counts.get(`${source}\u0000${locationMethod}`) ?? 0,
      });
    }
  }
  return mapping;
}

function buildWeekday(
  dailyRows: readonly DailySourceRow[],
  activeSources: readonly string[],
  datedTotal: number,
  undatedTotal: number,
): AnalysisWeekday {
  const byWeekday = new Map<IsoWeekday, Map<string, number>>();
  for (const weekday of ISO_WEEKDAYS) {
    byWeekday.set(weekday, new Map<string, number>());
  }

  for (const row of dailyRows) {
    const weekday = isoWeekday(row.occurredDate);
    if (weekday === null) continue;
    const sourceMap = byWeekday.get(weekday)!;
    sourceMap.set(row.source, (sourceMap.get(row.source) ?? 0) + row.count);
  }

  const buckets: AnalysisWeekdayBucket[] = ISO_WEEKDAYS.map((weekday) => {
    const sourceMap = byWeekday.get(weekday)!;
    return {
      weekday,
      counts: activeSources.map((source) => ({
        source,
        count: sourceMap.get(source) ?? 0,
      })),
    };
  });

  return {
    included: datedTotal,
    excludedUndated: undatedTotal,
    buckets,
  };
}

function buildAnalysisMonthly(
  dailyRows: readonly DailySourceRow[],
  activeSources: readonly string[],
  filters: Filters,
  observedBounds: { from: string | null; to: string | null },
  datedTotal: number,
  undatedTotal: number,
  currentTime: Date,
): AnalysisMonthly {
  if (datedTotal === 0 || !observedBounds.from || !observedBounds.to) {
    return {
      from: null,
      to: null,
      capMonths: ANALYSIS_MONTHLY_CAP_MONTHS,
      included: 0,
      excludedUndated: undatedTotal,
      excludedOutsideRange: 0,
      buckets: [],
    };
  }

  const startDate = filters.from ?? observedBounds.from;
  const endDate = filters.to ?? observedBounds.to;
  const rawStartMonth = startDate.slice(0, 7);
  const rawEndMonth = endDate.slice(0, 7);
  const currentChicagoMonth = chicagoToday(currentTime).slice(0, 7);
  const cappedEndMonth = rawEndMonth > currentChicagoMonth ? currentChicagoMonth : rawEndMonth;

  if (rawStartMonth > cappedEndMonth) {
    return {
      from: null,
      to: null,
      capMonths: ANALYSIS_MONTHLY_CAP_MONTHS,
      included: 0,
      excludedUndated: undatedTotal,
      excludedOutsideRange: datedTotal,
      buckets: [],
    };
  }

  const startIdx = monthIndex(rawStartMonth);
  const endIdx = monthIndex(cappedEndMonth);
  const effectiveStartIdx = Math.max(startIdx, endIdx - ANALYSIS_MONTHLY_CAP_MONTHS + 1);
  const fromMonth = monthFromIndex(effectiveStartIdx);
  const toMonth = monthFromIndex(endIdx);

  const byMonth = new Map<string, Map<string, number>>();
  for (const row of dailyRows) {
    const month = row.occurredDate.slice(0, 7);
    let sourceMap = byMonth.get(month);
    if (!sourceMap) {
      sourceMap = new Map<string, number>();
      byMonth.set(month, sourceMap);
    }
    sourceMap.set(row.source, (sourceMap.get(row.source) ?? 0) + row.count);
  }

  const buckets: AnalysisMonthlyBucket[] = [];
  let included = 0;
  for (let idx = effectiveStartIdx; idx <= endIdx; idx += 1) {
    const month = monthFromIndex(idx);
    const sourceMap = byMonth.get(month);
    const counts = activeSources.map((source) => {
      const count = sourceMap?.get(source) ?? 0;
      included += count;
      return { source, count };
    });
    buckets.push({ month, counts });
  }

  return {
    from: fromMonth,
    to: toMonth,
    capMonths: ANALYSIS_MONTHLY_CAP_MONTHS,
    included,
    excludedUndated: undatedTotal,
    excludedOutsideRange: datedTotal - included,
    buckets,
  };
}

export function buildAnalysis(
  db: DatabaseSync,
  filters: Filters,
  knownSourceIds: readonly string[],
  config: Config,
  currentTime: Date = new Date(),
): AnalysisResponse {
  const where = buildWhere(filters, filters.view);
  const base = totals(db, where);
  const dated = base.total - base.undated;
  const bounds = dateBounds(db, where);
  const activeSources = selectedSourceIds(filters, knownSourceIds);
  const dailyRows = readDailySourceCounts(db, where);

  return {
    scope: 'selected_records',
    total: base.total,
    mapped: base.mapped,
    unmapped: base.unmapped,
    dated,
    undated: base.undated,
    dateRange: bounds,
    composition: buildComposition(db, where),
    mapping: buildMapping(db, where, activeSources),
    monthly: buildAnalysisMonthly(
      dailyRows,
      activeSources,
      filters,
      bounds,
      dated,
      base.undated,
      currentTime,
    ),
    weekday: buildWeekday(dailyRows, activeSources, dated, base.undated),
    counting: counting(db, filters, filters.view),
    warnings: buildWarnings(db, filters, filters.view, config, currentTime),
  };
}
