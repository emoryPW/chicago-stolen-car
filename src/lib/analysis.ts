import type {
  AnalysisResponse,
  AnalysisTab,
  KnownLocationMethod,
  MetaSource,
  SourceFilterSelection,
} from '../types/api';
import { ISO_WEEKDAYS, LOCATION_METHODS } from '../types/api';
import type { UncollectedMonths } from './backfill';
import { backfillFrontierMonth, uncollectedMonths } from './backfill';
import type { Filters } from './filters';
import { isEmptySourceSelection, isSourceSelected, isTypeSelected } from './filters';
import { formatCount, formatMonthLabel } from './format';
import { locationMethodLabel } from './geo';
import { PRIMARY_TYPE_CODES } from './palette';
import { sourceName } from './sources';
import type { TypeCatalogEntry } from './typeCatalog';
import { OFFICIAL_TYPE_LABELS, typeLabel } from './typeCatalog';
import { undatedTailTypes, unreadUndatedTail } from './undated';

export interface AnalysisTabMeta {
  id: AnalysisTab;
  label: string;
  title: string;
  subtitle: string;
}

export const ANALYSIS_TABS: readonly AnalysisTabMeta[] = [
  {
    id: 'monthly',
    label: 'Monthly',
    title: 'Records per month by source',
    subtitle:
      'Source-faceted monthly counts on shared zero-based axes. Pre-2001 holdings within the 600-month window are included; undated and out-of-window records are accounted for separately.',
  },
  {
    id: 'composition',
    label: 'Composition',
    title: 'Selected record-type composition by source',
    subtitle:
      'Exact counts and shares of the selected source-record population (never the marginal filter facet). Unknown codes stay visible.',
  },
  {
    id: 'weekday',
    label: 'Weekday',
    title: 'Recorded calendar weekday by source',
    subtitle:
      'Monday through Sunday from recorded event calendar dates. Find My Car provides calendar dates without tow times; crime midnight timestamps can reflect publisher defaults.',
  },
  {
    id: 'mapping',
    label: 'Mapping quality',
    title: 'Geography provenance by source',
    subtitle:
      'Public coordinate method for selected records. Mapping coverage reflects coordinate provenance, not historical completeness or location precision.',
  },
];

export const CALENDAR_MONTH_SHORTS: readonly string[] = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
];

export const WEEKDAY_NAMES: Record<number, { short: string; long: string }> = {
  1: { short: 'Mon', long: 'Monday' },
  2: { short: 'Tue', long: 'Tuesday' },
  3: { short: 'Wed', long: 'Wednesday' },
  4: { short: 'Thu', long: 'Thursday' },
  5: { short: 'Fri', long: 'Friday' },
  6: { short: 'Sat', long: 'Saturday' },
  7: { short: 'Sun', long: 'Sunday' },
};

export function weekdayLabel(weekday: number, form: 'short' | 'long' = 'short'): string {
  const entry = WEEKDAY_NAMES[weekday];
  if (!entry) return `Day ${weekday}`;
  return form === 'long' ? entry.long : entry.short;
}

/**
 * Format a share of a selected denominator. A zero denominator has no percentage
 * and must read "Not applicable", never a fabricated 0% or NaN%.
 */
export function formatShare(count: number, denominator: number): string {
  if (!Number.isFinite(denominator) || denominator <= 0) return 'Not applicable';
  if (!Number.isFinite(count) || count <= 0) return '0.0%';
  if (count >= denominator) return '100.0%';
  const pct = (count / denominator) * 100;
  if (pct < 0.05) return '<0.1%';
  return `${pct.toFixed(1)}%`;
}

/**
 * Ordered list of source IDs to render as facets in the analysis views.
 */
export function analysisSourceIds(
  analysis: AnalysisResponse | null,
  metaSources: readonly MetaSource[],
  filters: SourceFilterSelection,
): string[] {
  if (isEmptySourceSelection(filters)) return [];
  const ordered: string[] = [];
  const seen = new Set<string>();

  const add = (id: string) => {
    if (!id || seen.has(id) || !isSourceSelected(filters, id)) return;
    seen.add(id);
    ordered.push(id);
  };

  for (const source of metaSources) add(source.id);

  if (analysis) {
    for (const row of analysis.composition) add(row.source);
    for (const row of analysis.mapping) add(row.source);
    for (const bucket of analysis.monthly.buckets) {
      for (const entry of bucket.counts) add(entry.source);
    }
    for (const bucket of analysis.weekday.buckets) {
      for (const entry of bucket.counts) add(entry.source);
    }
  }

  return ordered;
}

export interface CompositionBarRow {
  code: string;
  label: string;
  count: number;
  sourceShare: string;
  totalShare: string;
  primary: boolean;
  unknown: boolean;
  undatedTail: boolean;
}

export interface CompositionSourceFacet {
  sourceId: string;
  sourceName: string;
  sourceTotal: number;
  sourceShareOfTotal: string;
  rows: CompositionBarRow[];
}

export interface CompositionViewModel {
  total: number;
  maxCount: number;
  facets: CompositionSourceFacet[];
}

export function buildCompositionView(
  analysis: AnalysisResponse,
  sourceIds: readonly string[],
  catalog: readonly TypeCatalogEntry[],
  sourceNames: Record<string, string>,
  metaSources: readonly MetaSource[],
  filters: Pick<Filters, 'types' | 'source' | 'sources'>,
): CompositionViewModel {
  const codeSet = new Set<string>();
  for (const entry of catalog) {
    if (isTypeSelected(filters.types, entry.code)) codeSet.add(entry.code);
  }
  for (const row of analysis.composition) {
    codeSet.add(row.recordType);
  }

  const catalogCodes = catalog.map((entry) => entry.code);
  const rankOf = (code: string): number => {
    if (PRIMARY_TYPE_CODES.includes(code)) return PRIMARY_TYPE_CODES.indexOf(code);
    const idx = catalogCodes.indexOf(code);
    if (idx >= 0) return 100 + idx;
    return 1000;
  };
  const orderedCodes = Array.from(codeSet).sort((a, b) => {
    const ra = rankOf(a);
    const rb = rankOf(b);
    return ra === rb ? a.localeCompare(b) : ra - rb;
  });

  let maxCount = 0;
  const facets: CompositionSourceFacet[] = sourceIds.map((sourceId) => {
    const countsByType = new Map<string, number>();
    let sourceTotal = 0;
    for (const row of analysis.composition) {
      if (row.source !== sourceId) continue;
      countsByType.set(row.recordType, (countsByType.get(row.recordType) ?? 0) + row.count);
      sourceTotal += row.count;
    }

    const tail = unreadUndatedTail(metaSources, { sources: [sourceId] });
    const tailCodes = new Set(undatedTailTypes(orderedCodes, tail, { sources: [sourceId] }));

    const rows: CompositionBarRow[] = orderedCodes.map((code) => {
      const count = countsByType.get(code) ?? 0;
      if (count > maxCount) maxCount = count;
      const catalogEntry = catalog.find((item) => item.code === code);
      return {
        code,
        label: typeLabel(code, catalog),
        count,
        sourceShare: formatShare(count, sourceTotal),
        totalShare: formatShare(count, analysis.total),
        primary: PRIMARY_TYPE_CODES.includes(code),
        unknown: catalogEntry ? catalogEntry.unknown : !(code in OFFICIAL_TYPE_LABELS),
        undatedTail: tailCodes.has(code),
      };
    });

    return {
      sourceId,
      sourceName: sourceName(sourceId, sourceNames),
      sourceTotal,
      sourceShareOfTotal: formatShare(sourceTotal, analysis.total),
      rows,
    };
  });

  return {
    total: analysis.total,
    maxCount,
    facets,
  };
}

export interface MonthlySourcePoint {
  month: string;
  count: number;
}

export type MatrixCellStatus =
  | 'missing'
  | 'uncollected'
  | 'pending'
  | 'partial'
  | 'zero'
  | 'collected';

export interface MatrixCell {
  month: string;
  year: number;
  monthNumber: number;
  monthIndex: number | null;
  count: number | null;
  status: MatrixCellStatus;
}

export interface MatrixYearRow {
  year: number;
  yearTotal: number;
  cells: MatrixCell[];
}

export interface MonthlySourceFacet {
  sourceId: string;
  sourceName: string;
  sourceTotal: number;
  points: MonthlySourcePoint[];
  uncollected: UncollectedMonths | null;
  matrixRows: MatrixYearRow[];
}

export function buildMatrixYearRows(
  points: readonly MonthlySourcePoint[],
  months: readonly string[],
  uncollected: UncollectedMonths | null,
  frontierMonth: string | null = null,
): MatrixYearRow[] {
  if (months.length === 0) return [];
  const pointMap = new Map<string, number>();
  for (const pt of points) pointMap.set(pt.month, pt.count);
  const monthIndexMap = new Map<string, number>();
  for (let i = 0; i < months.length; i += 1) monthIndexMap.set(months[i], i);

  const activeFrontier = frontierMonth ?? uncollected?.frontierMonth ?? null;

  const yearsSet = new Set<number>();
  for (const m of months) {
    const y = Number(m.slice(0, 4));
    if (Number.isFinite(y)) yearsSet.add(y);
  }
  const sortedYears = Array.from(yearsSet).sort((a, b) => b - a);

  return sortedYears.map((year) => {
    let yearTotal = 0;
    const cells: MatrixCell[] = [];
    for (let monthNum = 1; monthNum <= 12; monthNum += 1) {
      const monthStr = `${year}-${String(monthNum).padStart(2, '0')}`;
      const monthIdx = monthIndexMap.has(monthStr) ? monthIndexMap.get(monthStr)! : null;
      if (monthIdx === null) {
        cells.push({
          month: monthStr,
          year,
          monthNumber: monthNum,
          monthIndex: null,
          count: null,
          status: 'missing',
        });
        continue;
      }

      const count = pointMap.get(monthStr) ?? 0;
      yearTotal += count;

      let status: MatrixCellStatus = count > 0 ? 'collected' : 'zero';
      if (uncollected !== null && monthIdx >= uncollected.fromIndex) {
        if (uncollected.pastDated) {
          status = count === 0 ? 'uncollected' : 'pending';
        } else {
          status = 'pending';
        }
      } else if (activeFrontier !== null && monthStr === activeFrontier) {
        status = 'partial';
      }

      cells.push({
        month: monthStr,
        year,
        monthNumber: monthNum,
        monthIndex: monthIdx,
        count,
        status,
      });
    }

    return {
      year,
      yearTotal,
      cells,
    };
  });
}

export interface MonthlyViewModel {
  months: string[];
  maxCount: number;
  included: number;
  excludedUndated: number;
  excludedOutsideRange: number;
  capMonths: number;
  total: number;
  from: string | null;
  to: string | null;
  denominatorSummary: string;
  facets: MonthlySourceFacet[];
}

export function buildMonthlyView(
  analysis: AnalysisResponse,
  sourceIds: readonly string[],
  sourceNames: Record<string, string>,
  metaSources: readonly MetaSource[],
  filters: Pick<Filters, 'types'>,
): MonthlyViewModel {
  const { monthly } = analysis;
  const months = monthly.buckets.map((bucket) => bucket.month);
  let maxCount = 0;

  const facets: MonthlySourceFacet[] = sourceIds.map((sourceId) => {
    let sourceTotal = 0;
    const points: MonthlySourcePoint[] = monthly.buckets.map((bucket) => {
      const count = bucket.counts.find((entry) => entry.source === sourceId)?.count ?? 0;
      sourceTotal += count;
      if (count > maxCount) maxCount = count;
      return { month: bucket.month, count };
    });

    const uncollected = uncollectedMonths(months, metaSources, {
      sources: [sourceId],
      types: filters.types,
    });
    const frontierMonth = backfillFrontierMonth(metaSources, {
      sources: [sourceId],
      types: filters.types,
    });

    const matrixRows = buildMatrixYearRows(points, months, uncollected, frontierMonth);

    return {
      sourceId,
      sourceName: sourceName(sourceId, sourceNames),
      sourceTotal,
      points,
      uncollected,
      matrixRows,
    };
  });

  const rangeText =
    monthly.from && monthly.to
      ? ` (${formatMonthLabel(monthly.from)} – ${formatMonthLabel(monthly.to)})`
      : '';
  const denominatorSummary = `${formatCount(monthly.included)} dated records in rendered range${rangeText} · ${formatCount(
    monthly.excludedUndated,
  )} without an event date · ${formatCount(monthly.excludedOutsideRange)} outside the ${formatCount(
    monthly.capMonths,
  )}-month window · ${formatCount(analysis.total)} selected total.`;

  return {
    months,
    maxCount,
    included: monthly.included,
    excludedUndated: monthly.excludedUndated,
    excludedOutsideRange: monthly.excludedOutsideRange,
    capMonths: monthly.capMonths,
    total: analysis.total,
    from: monthly.from,
    to: monthly.to,
    denominatorSummary,
    facets,
  };
}

export interface WeekdaySourcePoint {
  weekday: number;
  shortLabel: string;
  longLabel: string;
  count: number;
  sourceShare: string;
  datedShare: string;
}

export interface WeekdaySourceFacet {
  sourceId: string;
  sourceName: string;
  sourceTotal: number;
  points: WeekdaySourcePoint[];
}

export interface WeekdayViewModel {
  weekdays: readonly number[];
  maxCount: number;
  included: number;
  excludedUndated: number;
  total: number;
  denominatorSummary: string;
  facets: WeekdaySourceFacet[];
}

export function buildWeekdayView(
  analysis: AnalysisResponse,
  sourceIds: readonly string[],
  sourceNames: Record<string, string>,
): WeekdayViewModel {
  const { weekday } = analysis;
  const bucketMap = new Map<number, Map<string, number>>();
  for (const bucket of weekday.buckets) {
    const bySource = new Map<string, number>();
    for (const item of bucket.counts) bySource.set(item.source, item.count);
    bucketMap.set(bucket.weekday, bySource);
  }

  let maxCount = 0;
  const facets: WeekdaySourceFacet[] = sourceIds.map((sourceId) => {
    const rawCounts = ISO_WEEKDAYS.map((day) => bucketMap.get(day)?.get(sourceId) ?? 0);
    const sourceTotal = rawCounts.reduce((sum, val) => sum + val, 0);
    const points: WeekdaySourcePoint[] = ISO_WEEKDAYS.map((day, idx) => {
      const count = rawCounts[idx];
      if (count > maxCount) maxCount = count;
      return {
        weekday: day,
        shortLabel: weekdayLabel(day, 'short'),
        longLabel: weekdayLabel(day, 'long'),
        count,
        sourceShare: formatShare(count, sourceTotal),
        datedShare: formatShare(count, weekday.included),
      };
    });
    return {
      sourceId,
      sourceName: sourceName(sourceId, sourceNames),
      sourceTotal,
      points,
    };
  });

  const denominatorSummary = `${formatCount(weekday.included)} dated records included · ${formatCount(
    weekday.excludedUndated,
  )} without an event date excluded · ${formatCount(analysis.total)} selected total.`;

  return {
    weekdays: ISO_WEEKDAYS,
    maxCount,
    included: weekday.included,
    excludedUndated: weekday.excludedUndated,
    total: analysis.total,
    denominatorSummary,
    facets,
  };
}

export interface MappingMethodRow {
  method: KnownLocationMethod | string;
  label: string;
  count: number;
  sourceShare: string;
  totalShare: string;
}

export interface MappingSourceFacet {
  sourceId: string;
  sourceName: string;
  sourceTotal: number;
  mappedCount: number;
  unmappedCount: number;
  rows: MappingMethodRow[];
}

export interface MappingViewModel {
  total: number;
  mapped: number;
  unmapped: number;
  maxCount: number;
  denominatorSummary: string;
  facets: MappingSourceFacet[];
}

export function buildMappingView(
  analysis: AnalysisResponse,
  sourceIds: readonly string[],
  sourceNames: Record<string, string>,
): MappingViewModel {
  const methodSet = new Set<string>(LOCATION_METHODS);
  for (const row of analysis.mapping) methodSet.add(row.locationMethod);
  const methods = Array.from(methodSet);

  let maxCount = 0;
  const facets: MappingSourceFacet[] = sourceIds.map((sourceId) => {
    const byMethod = new Map<string, number>();
    let sourceTotal = 0;
    for (const row of analysis.mapping) {
      if (row.source !== sourceId) continue;
      byMethod.set(row.locationMethod, (byMethod.get(row.locationMethod) ?? 0) + row.count);
      sourceTotal += row.count;
    }

    const rows: MappingMethodRow[] = methods.map((method) => {
      const count = byMethod.get(method) ?? 0;
      if (count > maxCount) maxCount = count;
      return {
        method,
        label: locationMethodLabel(method),
        count,
        sourceShare: formatShare(count, sourceTotal),
        totalShare: formatShare(count, analysis.total),
      };
    });

    const unmappedCount = byMethod.get('unmapped') ?? 0;
    const mappedCount = Math.max(0, sourceTotal - unmappedCount);

    return {
      sourceId,
      sourceName: sourceName(sourceId, sourceNames),
      sourceTotal,
      mappedCount,
      unmappedCount,
      rows,
    };
  });

  const denominatorSummary = `${formatCount(analysis.mapped)} mapped + ${formatCount(
    analysis.unmapped,
  )} unmapped = ${formatCount(analysis.total)} selected records.`;

  return {
    total: analysis.total,
    mapped: analysis.mapped,
    unmapped: analysis.unmapped,
    maxCount,
    denominatorSummary,
    facets,
  };
}
