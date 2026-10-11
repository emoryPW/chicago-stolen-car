import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';

// 1x1 transparent PNG so Leaflet tile requests stay local and deterministic.
const TRANSPARENT_PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  'base64',
);

const SYNTHETIC_WARNINGS = [
  'SYNTHETIC WARNING 1: Counts are source records, not unique incidents or vehicles.',
  'SYNTHETIC WARNING 2: Official crime reports have no freshness window, so a stale count of zero does not mean this copy is current.',
];

/**
 * Coherent synthetic population model:
 * - chicago-crimes: 800 STLVEH rows (760 source, 28 block-centroid = 788 mapped; 12 unmapped; all 800 dated across 2023-11..2024-02, including 2 pre-window in 1970-01).
 * - cpd-find-my-car: 634 stored raw rows, of which 14 STLVEH rows match crime cases (suppressed in analytics -> 620 analytics rows).
 *   Raw mapped = 606, unmapped = 28 (606 + 28 = 634).
 *   Analytics mapped = 592, unmapped = 28 (592 + 28 = 620).
 *   Analytics breakdown: 320 TOW (305 block-centroid, 15 unmapped, all dated), 290 PVTTOW (280 block-centroid, 10 unmapped, 281 dated + 9 undated), 8 REPOSS (5 block-centroid, 3 unmapped, all 8 undated), 2 ZZSYNTH (2 block-centroid, 0 unmapped, both undated).
 *   Total undated in analytics = 9 + 8 + 2 = 19.
 */
interface SynthSlice {
  source: 'chicago-crimes' | 'cpd-find-my-car';
  recordType: 'STLVEH' | 'TOW' | 'PVTTOW' | 'REPOSS' | 'ZZSYNTH';
  locationMethod: 'source' | 'block-centroid' | 'unmapped';
  month: '1970-01' | '2023-11' | '2023-12' | '2024-01' | '2024-02' | null;
  date: string | null;
  weekday: number | null;
  analyticsCount: number;
  suppressedCount: number;
  block: string;
  lat: number | null;
  lng: number | null;
}

const SYNTH_SLICES: SynthSlice[] = [
  // Chicago crimes (800 total: 760 source, 28 block-centroid, 12 unmapped; 2 outside 600-month window)
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'source',
    month: '1970-01',
    date: '1970-01-10',
    weekday: 6,
    analyticsCount: 2,
    suppressedCount: 0,
    block: '002XX N HISTORIC ST',
    lat: 41.88,
    lng: -87.63,
  },
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'source',
    month: '2023-11',
    date: '2023-11-10',
    weekday: 5,
    analyticsCount: 200,
    suppressedCount: 0,
    block: '001XX W SYNTHETIC AVE',
    lat: 41.88,
    lng: -87.63,
  },
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'source',
    month: '2023-12',
    date: '2023-12-11',
    weekday: 1,
    analyticsCount: 220,
    suppressedCount: 0,
    block: '002XX W LAKE ST',
    lat: 41.885,
    lng: -87.635,
  },
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'source',
    month: '2024-01',
    date: '2024-01-15',
    weekday: 1,
    analyticsCount: 250,
    suppressedCount: 0,
    block: '003XX S STATE ST',
    lat: 41.88,
    lng: -87.63,
  },
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'source',
    month: '2024-02',
    date: '2024-02-15',
    weekday: 4,
    analyticsCount: 88,
    suppressedCount: 0,
    block: '004XX N CLARK ST',
    lat: 41.89,
    lng: -87.64,
  },
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'block-centroid',
    month: '2024-02',
    date: '2024-02-15',
    weekday: 4,
    analyticsCount: 28,
    suppressedCount: 0,
    block: '005XX W MADISON ST',
    lat: 41.885,
    lng: -87.635,
  },
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'unmapped',
    month: '2024-02',
    date: '2024-02-15',
    weekday: 4,
    analyticsCount: 12,
    suppressedCount: 0,
    block: '009XX W UNMAPPED ST',
    lat: null,
    lng: null,
  },
  // Find My Car — TOW (320 total: 305 block-centroid, 15 unmapped)
  {
    source: 'cpd-find-my-car',
    recordType: 'TOW',
    locationMethod: 'block-centroid',
    month: '2023-11',
    date: '2023-11-14',
    weekday: 2,
    analyticsCount: 110,
    suppressedCount: 0,
    block: '001XX W SYNTHETIC AVE',
    lat: 41.88,
    lng: -87.63,
  },
  {
    source: 'cpd-find-my-car',
    recordType: 'TOW',
    locationMethod: 'block-centroid',
    month: '2024-01',
    date: '2024-01-17',
    weekday: 3,
    analyticsCount: 195,
    suppressedCount: 0,
    block: '002XX W LAKE ST',
    lat: 41.885,
    lng: -87.635,
  },
  {
    source: 'cpd-find-my-car',
    recordType: 'TOW',
    locationMethod: 'unmapped',
    month: '2024-01',
    date: '2024-01-17',
    weekday: 3,
    analyticsCount: 15,
    suppressedCount: 0,
    block: '008XX N UNMAPPED AVE',
    lat: null,
    lng: null,
  },
  // Find My Car — PVTTOW (290 total: 280 block-centroid, 10 unmapped; 281 dated + 9 undated)
  {
    source: 'cpd-find-my-car',
    recordType: 'PVTTOW',
    locationMethod: 'block-centroid',
    month: '2023-12',
    date: '2023-12-20',
    weekday: 3,
    analyticsCount: 200,
    suppressedCount: 0,
    block: '004XX N CLARK ST',
    lat: 41.89,
    lng: -87.64,
  },
  {
    source: 'cpd-find-my-car',
    recordType: 'PVTTOW',
    locationMethod: 'block-centroid',
    month: '2024-01',
    date: '2024-01-10',
    weekday: 3,
    analyticsCount: 80,
    suppressedCount: 0,
    block: '004XX N CLARK ST',
    lat: 41.89,
    lng: -87.64,
  },
  {
    source: 'cpd-find-my-car',
    recordType: 'PVTTOW',
    locationMethod: 'unmapped',
    month: '2024-01',
    date: '2024-01-10',
    weekday: 3,
    analyticsCount: 1,
    suppressedCount: 0,
    block: '007XX S UNMAPPED BLVD',
    lat: null,
    lng: null,
  },
  {
    source: 'cpd-find-my-car',
    recordType: 'PVTTOW',
    locationMethod: 'unmapped',
    month: null,
    date: null,
    weekday: null,
    analyticsCount: 9,
    suppressedCount: 0,
    block: '007XX S UNMAPPED BLVD',
    lat: null,
    lng: null,
  },
  // Find My Car — REPOSS (8 undated: 5 block-centroid, 3 unmapped)
  {
    source: 'cpd-find-my-car',
    recordType: 'REPOSS',
    locationMethod: 'block-centroid',
    month: null,
    date: null,
    weekday: null,
    analyticsCount: 5,
    suppressedCount: 0,
    block: '001XX W SYNTHETIC AVE',
    lat: 41.88,
    lng: -87.63,
  },
  {
    source: 'cpd-find-my-car',
    recordType: 'REPOSS',
    locationMethod: 'unmapped',
    month: null,
    date: null,
    weekday: null,
    analyticsCount: 3,
    suppressedCount: 0,
    block: '006XX E UNMAPPED RD',
    lat: null,
    lng: null,
  },
  // Find My Car — ZZSYNTH (2 undated: 2 block-centroid, 0 unmapped)
  {
    source: 'cpd-find-my-car',
    recordType: 'ZZSYNTH',
    locationMethod: 'block-centroid',
    month: null,
    date: null,
    weekday: null,
    analyticsCount: 2,
    suppressedCount: 0,
    block: '002XX W LAKE ST',
    lat: 41.885,
    lng: -87.635,
  },
  // Find My Car — suppressed STLVEH overlap (0 in analytics, 14 in records view, all mapped block-centroid)
  {
    source: 'cpd-find-my-car',
    recordType: 'STLVEH',
    locationMethod: 'block-centroid',
    month: '2024-01',
    date: '2024-01-12',
    weekday: 5,
    analyticsCount: 0,
    suppressedCount: 14,
    block: '001XX W SYNTHETIC AVE',
    lat: 41.88,
    lng: -87.63,
  },
];

const SYNTHETIC_META = {
  total: 1420,
  dateRange: { from: '1970-01-10', to: '2024-02-15' },
  lastUpdated: '2026-10-01T12:00:00Z',
  counting: { view: 'analytics', unit: 'source_records', suppressed: 14 },
  types: [
    { code: 'TOW', label: 'Tow', description: 'Synthetic municipal tow', confidence: 'confirmed', count: 320 },
    { code: 'STLVEH', label: 'Stolen vehicle', description: 'Synthetic theft report', confidence: 'confirmed', count: 800 },
    { code: 'PVTTOW', label: 'Private tow', description: 'Synthetic private tow', confidence: 'confirmed', count: 290 },
    { code: 'REPOSS', label: 'Repossession', description: 'Synthetic repossession', confidence: 'confirmed', count: 8 },
    { code: 'ZZSYNTH', label: 'ZZSYNTH', description: null, confidence: 'unknown', count: 2 },
  ],
  sources: [
    {
      id: 'chicago-crimes',
      name: 'Synthetic Chicago crime reports',
      url: 'https://example.invalid/crimes',
      status: 'ready',
      count: 800,
      analyticsCount: 800,
      lastUpdated: '2026-10-01T04:39:00Z',
      lastCompletedAt: '2026-10-01T04:39:00Z',
      loadedDateRange: { from: '1970-01-10', to: '2024-02-15' },
      undated: 0,
      mapped: 788,
      unmapped: 12,
      coverage: 'Synthetic official theft reports.',
      freshnessTtlSeconds: null,
      staleCount: 0,
      latestRun: {
        id: 'synth-run-crimes',
        status: 'complete',
        startedAt: '2026-10-01T04:20:00Z',
        finishedAt: '2026-10-01T04:39:00Z',
        requestedDateRange: null,
        pageBudget: 50,
        pagesCommitted: 40,
        rowsSeen: 800,
        reason: 'traversal_complete',
        scope: 'broad',
        recordType: null,
        order: null,
      },
      coverageRun: {
        id: 'synth-run-crimes',
        status: 'complete',
        startedAt: '2026-10-01T04:20:00Z',
        finishedAt: '2026-10-01T04:39:00Z',
        requestedDateRange: null,
        pageBudget: 50,
        pagesCommitted: 40,
        rowsSeen: 800,
        reason: 'traversal_complete',
        scope: 'broad',
        recordType: null,
        order: null,
      },
      lastCompletedRun: {
        id: 'synth-run-crimes',
        status: 'complete',
        startedAt: '2026-10-01T04:20:00Z',
        finishedAt: '2026-10-01T04:39:00Z',
        requestedDateRange: null,
        pageBudget: 50,
        pagesCommitted: 40,
        rowsSeen: 800,
        reason: 'traversal_complete',
        scope: 'broad',
        recordType: null,
        order: null,
      },
      backfill: {
        inProgress: false,
        order: null,
        frontierDate: null,
        stage: null,
        coveredTypes: [],
      },
    },
    {
      id: 'cpd-find-my-car',
      name: 'Synthetic Find My Car search',
      url: 'https://example.invalid/find-my-car',
      status: 'partial',
      count: 634,
      analyticsCount: 620,
      lastUpdated: '2026-09-28T17:42:00Z',
      lastCompletedAt: '2026-09-24T14:50:00Z',
      loadedDateRange: { from: '2023-11-14', to: '2024-01-17' },
      undated: 19,
      mapped: 606,
      unmapped: 28,
      coverage: 'Synthetic operational vehicle search.',
      freshnessTtlSeconds: 172800,
      staleCount: 610,
      latestRun: {
        id: 'synth-run-fmc',
        status: 'failed',
        startedAt: '2026-09-21T16:46:00Z',
        finishedAt: '2026-09-27T10:00:00Z',
        requestedDateRange: null,
        pageBudget: 500,
        pagesCommitted: 120,
        rowsSeen: 2400,
        reason: 'source_fault',
        scope: 'broad',
        recordType: null,
        order: 'oldest_first',
      },
      coverageRun: {
        id: 'synth-run-fmc',
        status: 'failed',
        startedAt: '2026-09-21T16:46:00Z',
        finishedAt: '2026-09-27T10:00:00Z',
        requestedDateRange: null,
        pageBudget: 500,
        pagesCommitted: 120,
        rowsSeen: 2400,
        reason: 'source_fault',
        scope: 'broad',
        recordType: null,
        order: 'oldest_first',
      },
      lastCompletedRun: {
        id: 'synth-run-tow',
        status: 'complete',
        startedAt: '2026-09-24T04:07:00Z',
        finishedAt: '2026-09-24T14:50:00Z',
        requestedDateRange: null,
        pageBudget: 500,
        pagesCommitted: 200,
        rowsSeen: 4000,
        reason: 'traversal_complete',
        scope: 'typed',
        recordType: 'TOW',
        order: 'newest_first',
      },
      backfill: {
        inProgress: true,
        order: 'oldest_first',
        frontierDate: '2024-01-17',
        stage: 'undated',
        coveredTypes: ['TOW'],
      },
    },
  ],
  warnings: SYNTHETIC_WARNINGS,
};

interface ParsedQuery {
  view: 'analytics' | 'records';
  types: string[] | null;
  sources: string[] | null;
  locations: string[] | null;
  dated: 'all' | 'known' | 'unknown';
  from: string | null;
  to: string | null;
  q: string;
  weekdays: number[] | null;
  bbox: [number, number, number, number] | null;
}

function parseQuery(searchParams: URLSearchParams): ParsedQuery {
  const view = searchParams.get('view') === 'records' ? 'records' : 'analytics';
  const parseList = (key: string): string[] | null => {
    if (!searchParams.has(key)) return null;
    const raw = searchParams.get(key) ?? '';
    if (raw === '') return [];
    return raw.split(',').filter(Boolean);
  };
  const types = parseList('types');
  const sources = searchParams.has('sources')
    ? parseList('sources')
    : searchParams.get('source')
      ? [searchParams.get('source') as string]
      : null;
  const locations = parseList('locations');
  const datedParam = searchParams.get('dated');
  const dated =
    datedParam === 'known' || datedParam === 'unknown' ? datedParam : 'all';
  const from = searchParams.get('from') || null;
  const to = searchParams.get('to') || null;
  const q = (searchParams.get('q') ?? '').trim().toUpperCase();
  const weekdaysParam = searchParams.get('weekdays');
  const weekdays =
    weekdaysParam !== null
      ? weekdaysParam === ''
        ? []
        : weekdaysParam.split(',').map(Number).filter((n) => Number.isInteger(n) && n >= 1 && n <= 7)
      : null;
  const bboxParam = searchParams.get('bbox');
  const bbox =
    bboxParam !== null
      ? (bboxParam.split(',').map(Number) as [number, number, number, number])
      : null;
  return { view, types, sources, locations, dated, from, to, q, weekdays, bbox };
}

function matchSlice(
  slice: SynthSlice,
  q: ParsedQuery,
  ignoreDimension?: 'types' | 'sources',
): boolean {
  if (ignoreDimension !== 'sources' && q.sources !== null && !q.sources.includes(slice.source)) {
    return false;
  }
  if (
    ignoreDimension !== 'types' &&
    q.types !== null &&
    !q.types.includes(slice.recordType)
  ) {
    return false;
  }
  if (q.locations !== null && !q.locations.includes(slice.locationMethod)) {
    return false;
  }
  if (q.dated === 'known' && slice.date === null) return false;
  if (q.dated === 'unknown' && slice.date !== null) return false;
  if (q.from && (slice.date === null || slice.date < q.from)) return false;
  if (q.to && (slice.date === null || slice.date > q.to)) return false;
  if (q.q && !slice.block.toUpperCase().includes(q.q)) return false;
  if (q.weekdays !== null) {
    if (slice.weekday === null) return false;
    if (!q.weekdays.includes(slice.weekday)) return false;
  }
  if (q.bbox !== null) {
    if (slice.lat === null || slice.lng === null) return false;
    const [w, s, e, n] = q.bbox;
    if (slice.lng < w || slice.lng > e || slice.lat < s || slice.lat > n) return false;
  }
  return true;
}

function sliceCount(slice: SynthSlice, view: 'analytics' | 'records'): number {
  return view === 'records' ? slice.analyticsCount + slice.suppressedCount : slice.analyticsCount;
}

const EXTRA_AREA_COORDS: readonly [number, number][] = [
  [41.881, -87.631],
  [41.882, -87.632],
  [41.883, -87.633],
  [41.884, -87.634],
  [41.886, -87.636],
  [41.887, -87.637],
  [41.888, -87.638],
  [41.889, -87.639],
  [41.882, -87.638],
];

function slicesForPopulation(expandAreas: boolean): SynthSlice[] {
  if (!expandAreas) return SYNTH_SLICES;
  return SYNTH_SLICES.flatMap((slice) => {
    if (
      slice.source === 'chicago-crimes' &&
      slice.recordType === 'STLVEH' &&
      slice.locationMethod === 'source' &&
      slice.month === '2024-01' &&
      slice.analyticsCount === 250
    ) {
      return [
        { ...slice, analyticsCount: 160 },
        ...EXTRA_AREA_COORDS.map(([lat, lng], index) => ({
          ...slice,
          analyticsCount: 10,
          block: `003XX S STATE ST #${index + 1}`,
          lat,
          lng,
        })),
      ];
    }
    return [slice];
  });
}

function evaluatePopulation(q: ParsedQuery, expandAreas = false) {
  const populationSlices = slicesForPopulation(expandAreas);
  const matched = populationSlices.filter((s) => matchSlice(s, q));
  let total = 0;
  let mapped = 0;
  let unmapped = 0;
  let dated = 0;
  let undated = 0;
  let suppressed = 0;
  let minDate: string | null = null;
  let maxDate: string | null = null;

  for (const s of matched) {
    const count = sliceCount(s, q.view);
    if (q.view === 'analytics') suppressed += s.suppressedCount;
    if (count === 0) continue;
    total += count;
    if (s.locationMethod === 'unmapped') unmapped += count;
    else mapped += count;
    if (s.date === null) {
      undated += count;
    } else {
      dated += count;
      if (minDate === null || s.date < minDate) minDate = s.date;
      if (maxDate === null || s.date > maxDate) maxDate = s.date;
    }
  }

  // Marginal facets
  const typeFacetMap = new Map<string, number>();
  for (const code of ['TOW', 'STLVEH', 'PVTTOW', 'REPOSS', 'ZZSYNTH']) typeFacetMap.set(code, 0);
  for (const s of populationSlices.filter((slice) => matchSlice(slice, q, 'types'))) {
    const c = sliceCount(s, q.view);
    typeFacetMap.set(s.recordType, (typeFacetMap.get(s.recordType) ?? 0) + c);
  }

  const sourceFacetMap = new Map<string, number>([
    ['chicago-crimes', 0],
    ['cpd-find-my-car', 0],
  ]);
  for (const s of populationSlices.filter((slice) => matchSlice(slice, q, 'sources'))) {
    const c = sliceCount(s, q.view);
    sourceFacetMap.set(s.source, (sourceFacetMap.get(s.source) ?? 0) + c);
  }

  // Monthly (rendered window 2023-11 .. 2024-02; 1970-01 is outside the 600-month window)
  const renderedMonths = ['2023-11', '2023-12', '2024-01', '2024-02'] as const;
  let excludedOutsideRange = 0;
  let monthlyIncluded = 0;
  for (const s of matched) {
    const c = sliceCount(s, q.view);
    if (c === 0 || s.month === null) continue;
    if (s.month === '1970-01') excludedOutsideRange += c;
    else monthlyIncluded += c;
  }

  const analysisMonthlyBuckets =
    monthlyIncluded === 0 && dated === 0
      ? []
      : renderedMonths.map((month) => ({
          month,
          counts: (['chicago-crimes', 'cpd-find-my-car'] as const).map((sourceId) => ({
            source: sourceId,
            count: matched
              .filter((s) => s.month === month && s.source === sourceId)
              .reduce((sum, s) => sum + sliceCount(s, q.view), 0),
          })),
        }));

  const summaryMonthly =
    monthlyIncluded === 0 && dated === 0
      ? []
      : renderedMonths.map((month) => ({
          month,
          count: matched
            .filter((s) => s.month === month)
            .reduce((sum, s) => sum + sliceCount(s, q.view), 0),
        }));

  // Composition
  const composition: { source: string; recordType: string; count: number }[] = [];
  for (const sourceId of ['chicago-crimes', 'cpd-find-my-car'] as const) {
    for (const code of ['STLVEH', 'TOW', 'PVTTOW', 'REPOSS', 'ZZSYNTH'] as const) {
      const count = matched
        .filter((s) => s.source === sourceId && s.recordType === code)
        .reduce((sum, s) => sum + sliceCount(s, q.view), 0);
      if (count > 0) composition.push({ source: sourceId, recordType: code, count });
    }
  }

  // Mapping
  const mapping: { source: string; locationMethod: string; count: number }[] = [];
  for (const sourceId of ['chicago-crimes', 'cpd-find-my-car'] as const) {
    for (const method of ['source', 'block-centroid', 'unmapped'] as const) {
      const count = matched
        .filter((s) => s.source === sourceId && s.locationMethod === method)
        .reduce((sum, s) => sum + sliceCount(s, q.view), 0);
      mapping.push({ source: sourceId, locationMethod: method, count });
    }
  }

  // Weekday
  const weekdayBuckets = [1, 2, 3, 4, 5, 6, 7].map((day) => ({
    weekday: day,
    counts: (['chicago-crimes', 'cpd-find-my-car'] as const).map((sourceId) => ({
      source: sourceId,
      count: matched
        .filter((s) => s.weekday === day && s.source === sourceId)
        .reduce((sum, s) => sum + sliceCount(s, q.view), 0),
    })),
  }));

  // Map clusters (grouped by lat,lng across mapped slices)
  const clusterMap = new Map<
    string,
    {
      key: string;
      latitude: number;
      longitude: number;
      count: number;
      byType: Map<string, number>;
      bySource: Map<string, number>;
    }
  >();

  for (const s of matched) {
    const c = sliceCount(s, q.view);
    if (c === 0 || s.locationMethod === 'unmapped' || s.lat === null || s.lng === null) continue;
    const key = `grid:${s.lat.toFixed(3)}:${s.lng.toFixed(3)}`;
    let entry = clusterMap.get(key);
    if (!entry) {
      entry = {
        key,
        latitude: s.lat,
        longitude: s.lng,
        count: 0,
        byType: new Map(),
        bySource: new Map(),
      };
      clusterMap.set(key, entry);
    }
    entry.count += c;
    entry.byType.set(s.recordType, (entry.byType.get(s.recordType) ?? 0) + c);
    entry.bySource.set(s.source, (entry.bySource.get(s.source) ?? 0) + c);
  }

  const clusters = Array.from(clusterMap.values())
    .map((c) => ({
      key: c.key,
      latitude: c.latitude,
      longitude: c.longitude,
      count: c.count,
      byType: Array.from(c.byType.entries())
        .map(([code, count]) => ({ code, count }))
        .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code)),
      bySource: Array.from(c.bySource.entries())
        .map(([id, count]) => ({ id, count }))
        .sort((a, b) => b.count - a.count || a.id.localeCompare(b.id)),
    }))
    .sort((a, b) => b.count - a.count || a.key.localeCompare(b.key));

  const cells = clusters.map((c) => ({
    latitude: c.latitude,
    longitude: c.longitude,
    count: c.count,
  }));

  return {
    total,
    mapped,
    unmapped,
    dated,
    undated,
    suppressed,
    dateRange: { from: minDate, to: maxDate },
    byType: Array.from(typeFacetMap.entries()).map(([code, count]) => ({ code, count })),
    bySource: Array.from(sourceFacetMap.entries()).map(([id, count]) => ({ id, count })),
    summaryMonthly,
    analysisMonthly: {
      from: analysisMonthlyBuckets.length > 0 ? '2023-11' : null,
      to: analysisMonthlyBuckets.length > 0 ? '2024-02' : null,
      capMonths: 600,
      included: monthlyIncluded,
      excludedUndated: undated,
      excludedOutsideRange,
      buckets: analysisMonthlyBuckets,
    },
    composition,
    mapping,
    weekday: {
      included: dated,
      excludedUndated: undated,
      buckets: weekdayBuckets,
    },
    clusters,
    cells,
  };
}

async function installSyntheticApi(
  page: Page,
  options: {
    coarsenClusters?: boolean;
    expandAreas?: boolean;
    meta?: Partial<typeof SYNTHETIC_META>;
    resolutionAwareClusters?: boolean;
    onRequest?: (url: URL) => void;
    onTileZoom?: (zoom: number) => void;
  } = {},
) {
  await page.route('https://tile.openstreetmap.org/**', async (route) => {
    const tileUrl = new URL(route.request().url());
    const match = tileUrl.pathname.match(/^\/(\d+)\/\d+\/\d+\.png$/);
    if (match) {
      options.onTileZoom?.(Number(match[1]));
    }
    await route.fulfill({
      status: 200,
      contentType: 'image/png',
      body: TRANSPARENT_PNG,
    });
  });

  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url());
    options.onRequest?.(url);

    if (url.pathname === '/api/meta') {
      const metaJson = options.meta ? { ...SYNTHETIC_META, ...options.meta } : SYNTHETIC_META;
      await route.fulfill({ status: 200, json: metaJson });
      return;
    }

    const q = parseQuery(url.searchParams);
    const pop = evaluatePopulation(q, Boolean(options.expandAreas));
    const counting = {
      view: q.view,
      unit: 'source_records',
      suppressed: pop.suppressed,
    };

    if (url.pathname === '/api/summary') {
      await route.fulfill({
        status: 200,
        json: {
          total: pop.total,
          mapped: pop.mapped,
          unmapped: pop.unmapped,
          undated: pop.undated,
          byType: pop.byType,
          bySource: pop.bySource,
          monthly: pop.summaryMonthly,
          dateRange: pop.dateRange,
          counting,
          warnings: SYNTHETIC_WARNINGS,
        },
      });
      return;
    }

    if (url.pathname === '/api/analysis') {
      await route.fulfill({
        status: 200,
        json: {
          scope: 'selected_records',
          total: pop.total,
          mapped: pop.mapped,
          unmapped: pop.unmapped,
          dated: pop.dated,
          undated: pop.undated,
          dateRange: pop.dateRange,
          composition: pop.composition,
          mapping: pop.mapping,
          monthly: pop.analysisMonthly,
          weekday: pop.weekday,
          counting,
          warnings: SYNTHETIC_WARNINGS,
        },
      });
      return;
    }

    if (url.pathname === '/api/events') {
      const limit = Number(url.searchParams.get('limit') ?? 25);
      const offset = Number(url.searchParams.get('offset') ?? 0);
      const count = Math.max(0, Math.min(limit, pop.total - offset));
      const events = Array.from({ length: count }, (_, i) => {
        const idx = offset + i;
        return {
          id: `synth-evt-${idx + 1}`,
          recordType: idx % 2 === 0 ? 'TOW' : 'STLVEH',
          occurredAt:
            idx === 24
              ? null
              : `2024-01-${String(17 - (idx % 15)).padStart(2, '0')}T10:00:00`,
          block: `00${(idx % 9) + 1}XX W SYNTHETIC AVE`,
          latitude: idx === 3 ? null : 41.88 + (idx % 3) * 0.005,
          longitude: idx === 3 ? null : -87.63 - (idx % 3) * 0.005,
          locationMethod:
            idx === 3 ? 'unmapped' : idx % 2 === 0 ? 'block-centroid' : 'source',
          source: idx % 2 === 0 ? 'cpd-find-my-car' : 'chicago-crimes',
          description: 'SYNTHETIC TEST RECORD',
          make: null,
          year: 2020,
          lastSeenAt: idx % 2 === 0 ? '2026-09-27T07:50:00Z' : null,
          freshness: idx % 2 === 0 ? 'stale' : 'not_applicable',
          overlap: q.view === 'records' && idx === 1 ? 'matched_crime_case' : 'none',
        };
      });

      await route.fulfill({
        status: 200,
        json: {
          total: pop.total,
          limit,
          offset,
          events,
          counting,
          warnings: SYNTHETIC_WARNINGS,
        },
      });
      return;
    }

    if (url.pathname === '/api/map') {
      const mode = url.searchParams.get('mode') ?? 'points';
      if (mode === 'clusters') {
        const zoom = Number(url.searchParams.get('zoom') ?? 11);
        const requestedCellSize =
          zoom <= 8 ? 0.05 : zoom <= 10 ? 0.02 : zoom <= 12 ? 0.01 : zoom <= 14 ? 0.005 : 0.002;
        const coarsened = Boolean(options.coarsenClusters) && pop.mapped > 0;
        const cellSize = coarsened ? Math.max(0.05, requestedCellSize * 2) : requestedCellSize;
        const resolutionSize = options.resolutionAwareClusters ? requestedCellSize : cellSize;

        let clusters = pop.clusters;
        if (options.resolutionAwareClusters && pop.mapped > 0) {
          const gridMap = new Map<
            string,
            {
              key: string;
              latitude: number;
              longitude: number;
              count: number;
              byType: Map<string, number>;
              bySource: Map<string, number>;
            }
          >();
          for (const s of pop.clusters) {
            const gridLat =
              Math.round(
                (Math.floor(s.latitude / resolutionSize) * resolutionSize + resolutionSize / 2) *
                  10000,
              ) / 10000;
            const gridLng =
              Math.round(
                (Math.floor(s.longitude / resolutionSize) * resolutionSize + resolutionSize / 2) *
                  10000,
              ) / 10000;
            const key = `grid:${resolutionSize}:${gridLat.toFixed(4)}:${gridLng.toFixed(4)}`;
            let entry = gridMap.get(key);
            if (!entry) {
              entry = {
                key,
                latitude: gridLat,
                longitude: gridLng,
                count: 0,
                byType: new Map(),
                bySource: new Map(),
              };
              gridMap.set(key, entry);
            }
            entry.count += s.count;
            for (const bt of s.byType) {
              entry.byType.set(bt.code, (entry.byType.get(bt.code) ?? 0) + bt.count);
            }
            for (const bs of s.bySource) {
              entry.bySource.set(bs.id, (entry.bySource.get(bs.id) ?? 0) + bs.count);
            }
          }
          clusters = Array.from(gridMap.values())
            .map((c) => ({
              key: c.key,
              latitude: c.latitude,
              longitude: c.longitude,
              count: c.count,
              byType: Array.from(c.byType.entries())
                .map(([code, count]) => ({ code, count }))
                .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code)),
              bySource: Array.from(c.bySource.entries())
                .map(([id, count]) => ({ id, count }))
                .sort((a, b) => b.count - a.count || a.id.localeCompare(b.id)),
            }))
            .sort((a, b) => b.count - a.count || a.key.localeCompare(b.key));
        }

        await route.fulfill({
          status: 200,
          json: {
            mode: 'clusters',
            total: pop.mapped,
            truncated: false,
            points: [],
            cells: [],
            clusters,
            cellSize: options.resolutionAwareClusters ? resolutionSize : cellSize,
            requestedCellSize,
            coarsened: options.resolutionAwareClusters ? false : coarsened,
            maxClusters: 1200,
            scope: 'all_matching_mapped_records',
            counting,
            warnings: SYNTHETIC_WARNINGS,
          },
        });
        return;
      }

      if (mode === 'heatmap') {
        await route.fulfill({
          status: 200,
          json: {
            mode: 'heatmap',
            total: pop.mapped,
            truncated: false,
            points: [],
            cells: pop.cells,
            cellSize: Number(url.searchParams.get('cell') ?? 0.005),
            counting,
            warnings: SYNTHETIC_WARNINGS,
          },
        });
        return;
      }

      await route.fulfill({
        status: 200,
        json: {
          mode: 'points',
          total: pop.mapped,
          truncated: pop.mapped > 2,
          points:
            pop.mapped === 0
              ? []
              : [
                  {
                    id: 'synth-pt-1',
                    latitude: 41.88,
                    longitude: -87.63,
                    recordType: 'TOW',
                    block: '001XX W SYNTHETIC AVE',
                    occurredAt: '2024-01-17T10:00:00',
                    source: 'cpd-find-my-car',
                    locationMethod: 'block-centroid',
                    freshness: 'stale',
                    overlap: 'none',
                  },
                  {
                    id: 'synth-pt-2',
                    latitude: 41.88,
                    longitude: -87.63,
                    recordType: 'STLVEH',
                    block: '001XX W SYNTHETIC AVE',
                    occurredAt: '2024-01-15T09:00:00',
                    source: 'chicago-crimes',
                    locationMethod: 'source',
                    freshness: 'not_applicable',
                    overlap: 'none',
                  },
                ],
          cells: [],
          counting,
          warnings: SYNTHETIC_WARNINGS,
        },
      });
    }
  });
}

test.describe('Chicago Vehicle Atlas synthetic E2E', () => {
  test('meets 390x844 phone, 320x720 small-phone, and 1440x1000 desktop geometry and h1 targets', async ({
    page,
  }) => {
    await installSyntheticApi(page);

    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/');
    await page.locator('.leaflet-container').waitFor();

    const phoneGeometry = await page.evaluate(() => {
      const rect = document.querySelector('.leaflet-container')!.getBoundingClientRect();
      return {
        pageHeight: document.documentElement.scrollHeight,
        mapTop: rect.top,
        mapHeight: rect.height,
        visibleMapHeight: Math.min(rect.bottom, window.innerHeight) - Math.max(rect.top, 0),
        h1Count: document.querySelectorAll('h1').length,
        overflow: document.documentElement.scrollWidth > window.innerWidth,
      };
    });

    expect(phoneGeometry.h1Count).toBe(1);
    expect(phoneGeometry.overflow).toBe(false);
    expect(phoneGeometry.mapTop).toBeLessThanOrEqual(320);
    expect(phoneGeometry.mapHeight).toBeGreaterThanOrEqual(320);
    expect(phoneGeometry.visibleMapHeight).toBeGreaterThanOrEqual(320);
    expect(phoneGeometry.pageHeight).toBeLessThan(3000);

    // 320px width check
    await page.setViewportSize({ width: 320, height: 720 });
    const smallPhoneOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(smallPhoneOverflow).toBe(false);

    // 1440x1000 desktop check + theme switch
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.getByRole('button', { name: 'Dark theme' }).click();
    const desktopState = await page.evaluate(() => ({
      overflow: document.documentElement.scrollWidth > window.innerWidth,
      theme: document.documentElement.dataset.theme,
      h1Count: document.querySelectorAll('h1').length,
    }));
    expect(desktopState.overflow).toBe(false);
    expect(desktopState.theme).toBe('dark');
    expect(desktopState.h1Count).toBe(1);
  });

  test('renders compact selection summary, raw-denominator metadata details, verbatim warnings, and collapsed methodology', async ({
    page,
  }) => {
    await installSyntheticApi(page);
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');

    const headline = page.locator('.headline');
    await expect(headline).toContainText('1,420');
    await expect(headline).toContainText('1,380');
    await expect(headline).toContainText('40');
    await expect(headline).toContainText('19');
    await expect(headline).toContainText('14');
    await expect(headline).toContainText('Analytics view');
    await expect(headline).toContainText('Jan 10, 1970 – Feb 15, 2024');
    await expect(headline).toContainText('source records');

    const coverage = page.locator('.coverage-strip');
    await expect(coverage).toContainText('Whole-database coverage');
    await expect(coverage).toContainText(
      'This database does not contain a complete historical tow archive.',
    );

    // Expand source-specific breakdown: raw metadata counts are paired with stored raw total, analytics separate
    await coverage.locator('summary').click();
    await expect(coverage).toContainText('Loaded through Feb 15, 2024');
    await expect(coverage).toContainText(
      '12 unmapped of 800 stored records (788 mapped; 800 in analytics)',
    );
    await expect(coverage).toContainText(
      '28 unmapped of 634 stored records (606 mapped; 620 in analytics after suppression)',
    );
    await expect(coverage).toContainText('stale count of zero does not mean current coverage');
    await expect(coverage).toContainText('610 expired observations (TTL 48 h)');
    await expect(coverage).toContainText('never establishes current missing or held status');

    // Warnings preserved verbatim
    const warnings = page.locator('details.warnings');
    await warnings.locator('summary').click();
    for (const warning of SYNTHETIC_WARNINGS) {
      await expect(warnings).toContainText(warning);
    }

    // Methodology starts closed and opens + focuses when Coverage details is clicked
    const methodologyDetails = page.locator('details.methodology__disclosure');
    await expect(methodologyDetails).not.toHaveAttribute('open', '');

    await coverage.getByRole('link', { name: 'Coverage details' }).click();
    await expect(methodologyDetails).toHaveAttribute('open', '');
    await expect(page.locator('#methodology-title')).toBeFocused();
  });

  test('supports combinable source/type/geography/datedness filters, presets, removable chips preserving unknown codes, and modal lifecycle', async ({
    page,
  }) => {
    await installSyntheticApi(page);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/');

    await expect(page.locator('form.filter-form')).toHaveCount(1);

    const trigger = page.locator('.masthead__filters');
    await trigger.focus();
    await trigger.click();

    const dialog = page.locator('dialog#filter-panel');
    await expect(dialog).toHaveAttribute('open', '');

    // Initial focus moves inside dialog and body scroll is locked
    const modalState = await page.evaluate(() => ({
      activeInside:
        document.getElementById('filter-panel')?.contains(document.activeElement) ?? false,
      bodyOverflow: document.body.style.overflow,
    }));
    expect(modalState.activeInside).toBe(true);
    expect(modalState.bodyOverflow).toBe('hidden');

    // Escape closes dialog, restores body overflow, and restores focus to trigger
    await page.keyboard.press('Escape');
    await expect(dialog).not.toHaveAttribute('open', '');
    await expect(trigger).toBeFocused();

    // Reopen on mobile, then cross breakpoint to desktop -> cleans up modal and renders aside
    await trigger.click();
    await expect(dialog).toHaveAttribute('open', '');
    await page.setViewportSize({ width: 1280, height: 900 });
    await expect(page.locator('aside#filter-panel')).toBeVisible();
    await expect(page.locator('dialog#filter-panel')).toHaveCount(0);

    // Geography shortcut: Unmapped only -> 40 unmapped records
    await page.getByRole('button', { name: 'Unmapped only' }).click();
    await expect(page.locator('.headline .hero-figure')).toHaveText('40');

    // Crime reports preset alters ONLY source and type, preserving Unmapped only (12 unmapped crime reports)
    await page.getByRole('button', { name: 'Crime reports', exact: true }).click();
    await expect(page.locator('.headline .hero-figure')).toHaveText('12');

    // Find My Car tows preset alters ONLY source and type, preserving Unmapped only (15 TOW + 10 PVTTOW = 25)
    await page.getByRole('button', { name: 'Find My Car tows', exact: true }).click();
    await expect(page.locator('.headline .hero-figure')).toHaveText('25');

    // Also check unknown code ZZSYNTH in Record types, then remove Geography chip while preserving ZZSYNTH
    await page.getByRole('checkbox', { name: /ZZSYNTH/ }).check();
    await page.getByRole('button', { name: /Remove geography filter/ }).click();
    // 320 TOW + 290 PVTTOW + 2 ZZSYNTH = 612
    await expect(page.locator('.headline .hero-figure')).toHaveText('612');
    await expect(page.locator('.active-chips')).toContainText('ZZSYNTH');

    // Date bounds select Known date only; selecting No event date only clears date bounds
    const fromInput = page.getByLabel('From');
    await fromInput.fill('2024-01-01');
    await expect(page.getByRole('button', { name: 'Known date only' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    await page.getByRole('button', { name: 'No event date only' }).click();
    await expect(fromInput).toHaveValue('');
    // Undated among Find My Car (TOW, PVTTOW, ZZSYNTH) = 9 PVTTOW + 2 ZZSYNTH = 11
    await expect(page.locator('.headline .hero-figure')).toHaveText('11');

    // Explicit None selection on sources yields 0 selected total while source marginal facets remain visible
    await page.getByRole('button', { name: 'No sources' }).click();
    await expect(page.locator('.headline .hero-figure')).toHaveText('0');
    await expect(page.locator('.headline')).toContainText('No sources are selected.');

    // Clear all resets everything back to 1,420
    await page.getByRole('button', { name: 'Clear all' }).click();
    await expect(page.locator('.headline .hero-figure')).toHaveText('1,420');
  });

  test('provides one AnalysisPanel switcher (Monthly, Composition, Weekday, Mapping), Chart/Table parity, and single keyboard entry', async ({
    page,
  }) => {
    await installSyntheticApi(page);
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');
    await page.locator('svg.chart-svg').waitFor();

    // Only one AnalysisPanel and one tabbable chart SVG, not four stacked chart cards
    await expect(page.locator('.analysis-panel')).toHaveCount(1);
    await expect(page.locator('svg.chart-svg[tabindex="0"]')).toHaveCount(1);

    const analysisPanel = page.locator('.analysis-panel');
    const readout = analysisPanel.locator('.chart-readout');

    // Default Monthly view shows denominator reconciliation including pre-2001 outside-window count
    await expect(analysisPanel).toContainText('1,399 dated records in rendered range');
    await expect(analysisPanel).toContainText('19 without an event date');
    await expect(analysisPanel).toContainText('2 outside the 600-month window');

    // Pointer hover updates readout with aria-live="off"
    await analysisPanel.locator('.chart-column').first().hover();
    await expect(readout).toContainText('310 records · Nov 2023');
    await expect(readout).toHaveAttribute('aria-live', 'off');

    // Keyboard navigation sets aria-live="polite" and steps through months
    const chartSvg = analysisPanel.locator('svg.chart-svg');
    await chartSvg.focus();
    await page.keyboard.press('Home');
    await expect(readout).toContainText('310 records · Nov 2023');
    await expect(readout).toHaveAttribute('aria-live', 'polite');

    await page.keyboard.press('End');
    await expect(readout).toContainText('Feb 2024');
    await expect(readout).toContainText('Not collected');

    // Switch to Table view on Monthly
    await analysisPanel.getByRole('button', { name: 'Table' }).click();
    await expect(analysisPanel.locator('table')).toContainText('Not collected');

    // Switch to Composition view (Table preserves unknown code ZZSYNTH)
    await analysisPanel.getByRole('button', { name: 'Composition' }).click();
    await expect(analysisPanel.locator('table')).toContainText('ZZSYNTH');
    await expect(analysisPanel.locator('table')).toContainText('Unrecognised code, preserved');

    // Switch to Weekday view and back to Chart
    await analysisPanel.getByRole('button', { name: 'Weekday' }).click();
    await analysisPanel.getByRole('button', { name: 'Chart' }).click();
    await expect(analysisPanel).toContainText('1,401 dated records included');

    // Switch to Mapping quality view
    await analysisPanel.getByRole('button', { name: 'Mapping quality' }).click();
    await expect(analysisPanel).toContainText('1,380 mapped + 40 unmapped = 1,420 selected records');
  });

  test('defaults to Areas map mode, synchronizes zoom across initial fit, area/record focus, and manual fit in both motion modes without refetching analysis', async ({
    page,
  }) => {
    const requests: string[] = [];
    const tileZooms: number[] = [];
    await installSyntheticApi(page, {
      coarsenClusters: true,
      expandAreas: true,
      onRequest: (url) => requests.push(`${url.pathname}?${url.searchParams.toString()}`),
      onTileZoom: (z) => tileZooms.push(z),
    });

    const mapRequests = () => requests.filter((r) => r.startsWith('/api/map?'));
    const latestMapZoom = () => {
      const list = mapRequests();
      if (list.length === 0) return null;
      const last = list[list.length - 1];
      return Number(new URL(last, 'http://localhost').searchParams.get('zoom'));
    };
    const latestTileZoom = () =>
      page.evaluate(() => {
        const tiles = Array.from(
          document.querySelectorAll<HTMLImageElement>('.leaflet-tile-pane img.leaflet-tile'),
        );
        const zooms = new Set<number>();
        for (const img of tiles) {
          const m = img.src.match(/\/(\d+)\/\d+\/\d+\.png$/);
          if (m) zooms.add(Number(m[1]));
        }
        return zooms.size === 1 ? Array.from(zooms)[0] : null;
      });

    // 1. Normal-animation path: initial load at DEFAULT_ZOOM=11 fits concentrated bounds to zoom=15
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');
    await page.locator('.leaflet-container').waitFor();

    const mapPanel = page.locator('.map-panel');
    await expect(mapPanel.getByRole('button', { name: 'Areas', exact: true })).toHaveAttribute(
      'aria-pressed',
      'true',
    );

    // Wait for first-fit zoom synchronization (11 -> 15) to settle
    await expect.poll(latestMapZoom).toBe(15);
    await expect.poll(latestTileZoom).toBe(15);
    expect(mapRequests()).toEqual([
      '/api/map?view=analytics&mode=clusters&zoom=11',
      '/api/map?view=analytics&mode=clusters&zoom=15',
    ]);

    await expect(mapPanel.locator('.map-resolution-banner')).toContainText(
      'Requested 0.002° at zoom 15',
    );
    await expect(mapPanel.locator('[aria-label="Area bubble size scale"]')).toBeVisible();
    const disclosureSummary = mapPanel.locator('details.areas-disclosure summary');
    await disclosureSummary.click();
    await expect(mapPanel.locator('.pager__status')).toHaveText('Showing 1–10 of 12 areas');

    expect(requests.filter((r) => r.startsWith('/api/analysis'))).toHaveLength(1);
    expect(requests.filter((r) => r.startsWith('/api/summary'))).toHaveLength(1);
    expect(requests.filter((r) => r.startsWith('/api/events'))).toHaveLength(1);

    // 2. Zoom below 14 (15 -> 14 -> 13 -> 12), then click Show area (animates back to 14)
    for (const targetZoom of [14, 13, 12]) {
      const before = mapRequests().length;
      await page.locator('.leaflet-control-zoom-out').click();
      await expect.poll(() => mapRequests().length).toBe(before + 1);
      expect(latestMapZoom()).toBe(targetZoom);
      await expect.poll(latestTileZoom).toBe(targetZoom);
    }

    const beforeShowAreaAnimated = mapRequests().length;
    const showAreaButton = mapPanel.getByRole('button', { name: /Show area/ }).first();
    await expect(showAreaButton).toBeVisible();
    await showAreaButton.click();

    await expect.poll(() => mapRequests().length).toBe(beforeShowAreaAnimated + 1);
    expect(latestMapZoom()).toBe(14);
    await expect.poll(latestTileZoom).toBe(14);
    await expect(mapPanel.locator('.map-resolution-banner')).toContainText(
      'Requested 0.005° at zoom 14',
    );
    await expect(page.locator('.leaflet-popup-content')).toContainText(
      '477 mapped records in this area',
    );
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    // 3. Switch to reduced-motion and exercise record focus (14 -> 16), repeat focus (no duplicate request), and manual Fit to results (16 -> 15)
    await page.emulateMedia({ reducedMotion: 'reduce' });

    const beforeFocusRecord = mapRequests().length;
    const focusRecordButton = page
      .locator('.table-panel')
      .getByRole('button', { name: /Show record on map/ })
      .first();
    await focusRecordButton.click();

    await expect.poll(() => mapRequests().length).toBe(beforeFocusRecord + 1);
    expect(latestMapZoom()).toBe(16);
    await expect.poll(latestTileZoom).toBe(16);
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    // Repeating focus at zoom 16 does not emit a duplicate same-zoom request
    await focusRecordButton.click();
    expect(mapRequests().length).toBe(beforeFocusRecord + 1);

    // Manual Fit to results returns to zoom 15 once; clicking again at zoom 15 emits no duplicate request
    const beforeManualFit = mapRequests().length;
    const fitButton = mapPanel.getByRole('button', { name: 'Fit to results' });
    await fitButton.click();
    await expect.poll(() => mapRequests().length).toBe(beforeManualFit + 1);
    expect(latestMapZoom()).toBe(15);
    await expect.poll(latestTileZoom).toBe(15);

    await fitButton.click();
    expect(mapRequests().length).toBe(beforeManualFit + 1);

    // Zooming and focusing never refetched analysis, summary, or events
    expect(requests.filter((r) => r.startsWith('/api/analysis'))).toHaveLength(1);
    expect(requests.filter((r) => r.startsWith('/api/summary'))).toHaveLength(1);
    expect(requests.filter((r) => r.startsWith('/api/events'))).toHaveLength(1);

    // Switch to Points and Count grid modes
    await mapPanel.getByRole('button', { name: 'Points', exact: true }).click();
    await expect(mapPanel).toContainText('Showing 2 of 1,380 mapped matching records');

    await mapPanel.getByRole('button', { name: 'Count grid', exact: true }).click();
    await expect(mapPanel).toContainText('12 cells covering 1,380 mapped records');
  });

  test('renders stale map areas inert while updating, resets pagination, and clears obsolete scope on rapid filters, mode switches, delayed events, empty, invalid dates, and map errors', async ({
    page,
  }) => {
    const requests: string[] = [];
    let holdMap = false;
    let mapGateResolvers: (() => void)[] = [];
    let failMap = false;
    let holdEvents = false;
    let eventsGateResolvers: (() => void)[] = [];

    const releaseAllHeldMap = () => {
      const pending = mapGateResolvers.splice(0, mapGateResolvers.length);
      for (const resolve of pending) resolve();
    };
    const releaseAllHeldEvents = () => {
      const pending = eventsGateResolvers.splice(0, eventsGateResolvers.length);
      for (const resolve of pending) resolve();
    };

    await installSyntheticApi(page, {
      coarsenClusters: true,
      expandAreas: true,
      onRequest: (url) => requests.push(`${url.pathname}?${url.searchParams.toString()}`),
    });

    await page.route('**/api/map**', async (route) => {
      if (holdMap) {
        await new Promise<void>((resolve) => {
          mapGateResolvers.push(resolve);
        });
      }
      if (failMap) {
        await route.fulfill({
          status: 500,
          json: { error: 'Synthetic map snapshot error.' },
        });
        return;
      }
      await route.fallback();
    });

    await page.route('**/api/events**', async (route) => {
      if (holdEvents) {
        await new Promise<void>((resolve) => {
          eventsGateResolvers.push(resolve);
        });
      }
      await route.fallback();
    });

    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');

    const mapPanel = page.locator('.map-panel');
    await mapPanel.locator('details.areas-disclosure summary').click();
    await expect(mapPanel.locator('.pager__status')).toHaveText('Showing 1–10 of 12 areas');

    const prevAreasButton = mapPanel.getByRole('button', { name: /Previous areas/ });
    const nextAreasButton = mapPanel.getByRole('button', { name: /Next areas/ });
    const fitButton = mapPanel.getByRole('button', { name: 'Fit to results' });

    await expect(prevAreasButton).toBeDisabled();
    await expect(nextAreasButton).toBeEnabled();
    await expect(fitButton).toBeEnabled();

    // Open a popup + focus overlay on page 1, then paginate to page 2 (11–12 of 12) and back/forth
    await mapPanel.getByRole('button', { name: /Show area/ }).first().click();
    await expect(page.locator('.leaflet-popup-content')).toContainText(
      '477 mapped records in this area',
    );
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    await nextAreasButton.click();
    await expect(mapPanel.locator('.pager__status')).toHaveText('Showing 11–12 of 12 areas');
    await expect(prevAreasButton).toBeEnabled();
    await expect(nextAreasButton).toBeDisabled();

    // Hold the next map response behind an explicit release gate and change filters
    holdMap = true;
    await page.getByRole('button', { name: 'All tows' }).click();
    await expect.poll(() => mapGateResolvers.length).toBeGreaterThan(0);

    // While pending: visible updating badge, aria-busy, disabled fit/show/pagers, reset pagination, closed popup/tooltip/focus ring, hidden old resolution banner
    await expect(mapPanel).toHaveAttribute('aria-busy', 'true');
    await expect(mapPanel.locator('.updating-pill')).toHaveText('Updating for current filters…');
    await expect(mapPanel.locator('.map-shell')).toHaveClass(/is-stale/);
    await expect(mapPanel.locator('.area-table-block')).toHaveClass(/is-stale/);
    await expect(mapPanel.locator('.map-resolution-banner')).toHaveCount(0);
    await expect(mapPanel.locator('.pager__status')).toHaveText('Showing 1–10 of 12 areas');
    await expect(fitButton).toBeDisabled();
    await expect(prevAreasButton).toBeDisabled();
    await expect(nextAreasButton).toBeDisabled();
    for (const btn of await mapPanel.getByRole('button', { name: /Show area/ }).all()) {
      await expect(btn).toBeDisabled();
    }
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);
    await expect(page.locator('.leaflet-tooltip')).toHaveCount(0);
    await expect(page.locator('.focus-ring')).toHaveCount(0);

    // Pointer and keyboard interactions on the canvas (centered on the old bubble) must not open popups or tooltips while stale
    const canvas = mapPanel.locator('.leaflet-container');
    const box = await canvas.boundingBox();
    expect(box).not.toBeNull();
    await page.mouse.move(box!.x + box!.width / 2, box!.y + box!.height / 2);
    await page.mouse.click(box!.x + box!.width / 2, box!.y + box!.height / 2);
    await canvas.focus();
    await page.keyboard.press('Enter');
    await page.keyboard.press('Space');
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);
    await expect(page.locator('.leaflet-tooltip')).toHaveCount(0);
    await expect(page.locator('.focus-ring')).toHaveCount(0);

    // Release the held map response -> new scope (All tows: 3 areas, 585 mapped) becomes interactive
    holdMap = false;
    releaseAllHeldMap();

    await expect(mapPanel).toHaveAttribute('aria-busy', 'false');
    await expect(mapPanel.locator('.updating-pill')).toHaveCount(0);
    await expect(mapPanel).toContainText(
      '3 aggregate areas covering all 585 mapped matching records',
    );
    await expect(fitButton).toBeEnabled();
    await expect(mapPanel.getByRole('button', { name: /Show area/ }).first()).toBeEnabled();

    await mapPanel.getByRole('button', { name: /Show area/ }).first().click();
    await expect(page.locator('.leaflet-popup-content').first()).toContainText(
      '280 mapped records in this area',
    );
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    // Rapid successive filters: hold map, click Municipal tow only then Crime reports -> resolves to Crime reports with no obsolete focus
    holdMap = true;
    await page.getByRole('button', { name: 'Municipal tow only' }).click();
    await page.getByRole('button', { name: 'Crime reports', exact: true }).click();
    holdMap = false;
    releaseAllHeldMap();

    await expect(mapPanel).toContainText(
      '12 aggregate areas covering all 788 mapped matching records',
    );
    await expect(mapPanel.locator('.pager__status')).toHaveText('Showing 1–10 of 12 areas');
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);
    await expect(page.locator('.focus-ring')).toHaveCount(0);

    // Mode switches clear focus and do not restore obsolete focus when switching back
    await mapPanel.getByRole('button', { name: /Show area/ }).first().click();
    await expect(page.locator('.leaflet-popup-content')).toBeVisible();
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    await mapPanel.getByRole('button', { name: 'Points', exact: true }).click();
    await expect(mapPanel).toContainText('Showing 2 of 788 mapped matching records');
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);
    await expect(page.locator('.focus-ring')).toHaveCount(0);

    await mapPanel.getByRole('button', { name: 'Areas', exact: true }).click();
    await expect(mapPanel).toContainText(
      '12 aggregate areas covering all 788 mapped matching records',
    );
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);
    await expect(page.locator('.focus-ring')).toHaveCount(0);

    // Delayed events response: stale record rows cannot recreate obsolete focus on the updated map
    holdEvents = true;
    await page.getByRole('button', { name: 'Find My Car tows', exact: true }).click();
    await expect(mapPanel).toContainText(
      '3 aggregate areas covering all 585 mapped matching records',
    );
    await expect(page.locator('.table-scroll--records')).toHaveClass(/is-stale/);

    const mapReqCountWhileEventsStale = requests.filter((r) => r.startsWith('/api/map?')).length;
    await page
      .locator('.table-panel')
      .getByRole('button', { name: /Show record on map/ })
      .first()
      .click();
    await expect(page.locator('.focus-ring')).toHaveCount(0);
    expect(requests.filter((r) => r.startsWith('/api/map?')).length).toBe(
      mapReqCountWhileEventsStale,
    );

    holdEvents = false;
    releaseAllHeldEvents();
    await expect(page.locator('.table-scroll--records')).not.toHaveClass(/is-stale/);
    await page
      .locator('.table-panel')
      .getByRole('button', { name: /Show record on map/ })
      .first()
      .click();
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    // Empty results clear old scope, table, overlays, and disable Fit to results
    await page.getByRole('button', { name: 'Unmapped only' }).click();
    await expect(mapPanel).toContainText('No mapped records match these filters');
    await expect(mapPanel.locator('.area-table-block')).toHaveCount(0);
    await expect(mapPanel.locator('.map-resolution-banner')).toHaveCount(0);
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);
    await expect(page.locator('.focus-ring')).toHaveCount(0);
    await expect(fitButton).toBeDisabled();

    // Restore all records, focus an area, then enter invalid dates -> clears old scope and does not replay focus when fixed
    await page.getByRole('button', { name: 'Clear all' }).click();
    await expect(mapPanel).toContainText(
      '12 aggregate areas covering all 1,380 mapped matching records',
    );
    await mapPanel.locator('details.areas-disclosure summary').click();
    await mapPanel.getByRole('button', { name: /Show area/ }).first().click();
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    await page.getByLabel('From', { exact: true }).fill('2024-02-10');
    await page.getByLabel('To', { exact: true }).fill('2024-01-01');
    await expect(page.locator('#main-content').getByRole('alert')).toContainText(
      'Nothing was requested from the API with this range.',
    );
    await expect(mapPanel.locator('.area-table-block')).toHaveCount(0);
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);
    await expect(page.locator('.focus-ring')).toHaveCount(0);
    await expect(fitButton).toBeDisabled();

    await page.getByRole('button', { name: 'Clear all' }).click();
    await expect(mapPanel).toContainText(
      '12 aggregate areas covering all 1,380 mapped matching records',
    );
    await expect(page.locator('.focus-ring')).toHaveCount(0);
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);

    // Map failure and retry: clears old scope on error and recovers cleanly without restoring obsolete focus
    await mapPanel.locator('details.areas-disclosure summary').click();
    await mapPanel.getByRole('button', { name: /Show area/ }).first().click();
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    failMap = true;
    await page.getByRole('button', { name: 'Municipal tow only' }).click();
    await expect(mapPanel).toContainText('Map data could not be loaded');
    await expect(mapPanel).toContainText('Synthetic map snapshot error.');
    await expect(mapPanel.locator('.area-table-block')).toHaveCount(0);
    await expect(mapPanel).not.toContainText('1,380');
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);
    await expect(page.locator('.focus-ring')).toHaveCount(0);
    await expect(fitButton).toBeDisabled();

    failMap = false;
    await mapPanel.getByRole('button', { name: 'Try again' }).click();
    await expect(mapPanel).toContainText(
      '2 aggregate areas covering all 305 mapped matching records',
    );
    await expect(fitButton).toBeEnabled();
    await expect(page.locator('.focus-ring')).toHaveCount(0);
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);
  });

  test('marks stale data as updating during slow filter transitions and recovers cleanly from API errors on retry', async ({
    page,
  }) => {
    let failAnalysis = false;
    let holdAnalysis = false;
    let analysisGateResolvers: (() => void)[] = [];

    await installSyntheticApi(page);
    await page.route('**/api/analysis**', async (route) => {
      if (holdAnalysis) {
        await new Promise<void>((resolve) => {
          analysisGateResolvers.push(resolve);
        });
      }
      if (failAnalysis) {
        await route.fulfill({
          status: 500,
          json: { error: 'Synthetic database snapshot error.' },
        });
        return;
      }
      await route.fallback();
    });

    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');
    await expect(page.locator('.analysis-panel')).toContainText('1,399 dated records');

    // Trigger a slow filter change -> AnalysisPanel shows Updating for current filters… with previous response key
    holdAnalysis = true;
    await page.getByRole('button', { name: 'Municipal tow only' }).click();
    await expect(page.locator('.analysis-panel')).toContainText('Updating for current filters…');
    holdAnalysis = false;
    for (const resolve of analysisGateResolvers.splice(0, analysisGateResolvers.length)) {
      resolve();
    }
    await expect(page.locator('.analysis-panel')).toContainText('320 dated records in rendered range');

    // Next request fails -> clears stale numbers and offers Try again
    failAnalysis = true;
    await page.getByRole('button', { name: 'All tows' }).click();
    await expect(page.locator('.analysis-panel')).toContainText('Analysis could not be loaded');
    await expect(page.locator('.analysis-panel')).toContainText(
      'Synthetic database snapshot error.',
    );

    // Retry succeeds
    failAnalysis = false;
    await page.locator('.analysis-panel').getByRole('button', { name: 'Try again' }).click();
    await expect(page.locator('.analysis-panel')).toContainText(
      '601 dated records in rendered range',
    );
  });

  test('meets 390px mapTop <= 320 target and no overflow on 320px with real-length metadata', async ({
    page,
  }) => {
    // Install synthetic API with realistic 12 long warnings, detailed per-source loaded copy, and coarsened clusters
    const realLengthWarnings = [
      'Official crime reports are preliminary and can still change; the publisher describes the dataset as refreshed daily with the most recent seven days withheld. This copy holds reports dated through Oct 2, 2026, from a load that finished on Oct 11, 2026 (UTC); later reports are not in it until it is loaded again. Crime rows have no freshness window, so a stale count of zero does not mean this copy is current.',
      'The Find My Car historical backfill reads the source oldest record first. This traversal read dated records through Sep 27, 2026 and has moved on to the records the source lists without a tow date, which are only partly collected, so counts of record types that carry no tow date are provisional.',
      'Find My Car returned a server error for 47 results page(s) that could not be read after repeated attempts, so up to 940 records near Sep 24, 2026 are missing from this collection.',
      'Find My Car periodically reorders rows that share a tow date (observed roughly every 30 minutes in September 2026), so a date read across a reorder can miss records. Of the 209 tow dates re-read to check for that, 17 have not been verified.',
      'Counts are source records, not unique incidents or vehicles.',
      'Residual overlap exists between municipal tow records, private tow records, and police reports.',
      'Source records are mapped to approximate block centroids or block coordinates, never pound addresses.',
      'Vehicles marked as observed recently are historical records and not confirmed current inventory.',
      'Chicago city limits only; suburban jurisdiction vehicles are not included in this atlas.',
      'Historical record preservation: no live records are deleted when upstream entries shift.',
      'Offset pagination can cause records near boundaries to be collected in subsequent chunk passes.',
      'Public coordinate allowlist enforces hundred-block masking for privacy protection.',
    ];

    const longSources = [
      {
        ...SYNTHETIC_META.sources[0],
        name: 'Chicago Police Department Historical Motor Vehicle Theft Archive (Citywide Official Incident Records)',
        coverage:
          'Preliminary official crime incident reports published by the City of Chicago data portal; records are refreshed daily with the most recent seven days withheld.',
      },
      {
        ...SYNTHETIC_META.sources[1],
        name: 'Chicago Police Department Online Stolen and Towed Vehicle Public Inquiries (Find My Car Database)',
        coverage:
          'Public vehicle impoundment and relocation records collected sequentially via web queries; tow dates reflect municipal and private towing actions.',
      },
    ];

    await installSyntheticApi(page, {
      coarsenClusters: true,
      meta: {
        warnings: realLengthWarnings,
        sources: longSources,
      },
    });

    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/');
    await page.locator('.leaflet-container').waitFor();

    const geometry = await page.evaluate(() => {
      const rect = document.querySelector('.leaflet-container')!.getBoundingClientRect();
      return {
        mapTop: rect.top,
        mapHeight: rect.height,
        visibleMapHeight: Math.min(rect.bottom, window.innerHeight) - Math.max(rect.top, 0),
        overflow: document.documentElement.scrollWidth > window.innerWidth,
        scrollWidth: document.documentElement.scrollWidth,
      };
    });

    expect(geometry.overflow).toBe(false);
    expect(geometry.mapTop).toBeLessThanOrEqual(320);
    expect(geometry.mapHeight).toBeGreaterThanOrEqual(320);
    expect(geometry.visibleMapHeight).toBeGreaterThanOrEqual(320);

    // 320px viewport has no horizontal overflow
    await page.setViewportSize({ width: 320, height: 720 });
    const smallOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(smallOverflow).toBe(false);
  });

  test('supports weekdays and bbox filters, explicit Apply visible area, and mutual constraints', async ({
    page,
  }) => {
    await installSyntheticApi(page);
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');

    const mapPanel = page.locator('.map-panel');
    await mapPanel.locator('.leaflet-container').waitFor();

    // 1. Weekdays filter in FilterPanel
    await page.getByRole('button', { name: 'Weekdays', exact: true }).click();
    // Monday through Friday: 200 (Nov 10 Fri) + 220 (Dec 11 Mon) + 250 (Jan 15 Mon) + 88 (Feb 15 Thu) + FMC = 1,401 dated records minus weekend
    await expect(page.locator('.headline .hero-figure')).not.toHaveText('1,420');
    await expect(page.locator('.active-chips')).toContainText('Weekdays: Mon–Fri');

    // Weekends preset
    await page.getByRole('button', { name: 'Weekends', exact: true }).click();
    await expect(page.locator('.active-chips')).toContainText('Weekdays: Sat–Sun');

    // Selecting No event date only clears weekday selection
    await page.getByRole('button', { name: 'No event date only' }).click();
    await expect(page.locator('.active-chips')).not.toContainText('Weekdays');
    await expect(page.locator('.headline .hero-figure')).toHaveText('19');

    // Clear all
    await page.getByRole('button', { name: 'Clear all' }).click();
    await expect(page.locator('.headline .hero-figure')).toHaveText('1,420');

    // 2. Explicit Apply visible area button on map
    const applyVisibleButton = mapPanel.getByRole('button', { name: /Apply visible area/ });
    await expect(applyVisibleButton).toBeVisible();
    await applyVisibleButton.click();

    // Active bbox chip is created
    await expect(page.locator('.active-chips')).toContainText('Area bounds:');
    const bboxChip = page.locator('.active-chips').getByRole('button', { name: /Remove area bounds filter/ });
    await expect(bboxChip).toBeVisible();

    // Removing bbox chip clears area bounds
    await bboxChip.click();
    await expect(page.locator('.active-chips')).toHaveCount(0);
  });

  test('provides Year x Month calendar matrix within Monthly analysis, with hover/keyboard readouts and table parity', async ({
    page,
  }) => {
    await installSyntheticApi(page);
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');

    const analysisPanel = page.locator('.analysis-panel');
    await analysisPanel.locator('svg.chart-svg').waitFor();

    const matrixOption = analysisPanel.getByRole('button', { name: /Calendar matrix/ });

    // Monthly presentation switcher
    await expect(matrixOption).toBeVisible();
    await matrixOption.click();

    // Calendar matrix view is rendered
    await expect(analysisPanel.locator('.matrix-workspace')).toBeVisible();
    await expect(analysisPanel.locator('.matrix-grid-table')).toHaveCount(2); // Two sources

    // One roving entry per facet (2 facets)
    await expect(analysisPanel.locator('.matrix-cell[tabindex="0"]')).toHaveCount(2);

    // Cells exist with months and titles
    const cells = analysisPanel.locator('.matrix-cell');
    await expect(cells.first()).toBeVisible();

    // Nonzero partial cell (FMC Jan 2024) retains exact same CountLegend fill as same-magnitude collected cell (Crimes Jan 2024) in light and dark themes, with status indicator present
    const fullCell = analysisPanel.locator(
      '.matrix-facet-card[data-source="chicago-crimes"] .matrix-cell[data-month="2024-01"]',
    );
    const partialCell = analysisPanel.locator(
      '.matrix-facet-card[data-source="cpd-find-my-car"] .matrix-cell[data-month="2024-01"]',
    );
    const uncollectedCell = analysisPanel.locator(
      '.matrix-facet-card[data-source="cpd-find-my-car"] .matrix-cell[data-month="2024-02"]',
    );
    const missingCell = analysisPanel.locator(
      '.matrix-facet-card[data-source="cpd-find-my-car"] .matrix-cell[data-month="2024-03"]',
    );

    await expect(fullCell).toHaveClass(/matrix-cell--collected/);
    await expect(partialCell).toHaveClass(/matrix-cell--partial/);
    await expect(uncollectedCell).toHaveClass(/matrix-cell--uncollected/);
    await expect(missingCell).toHaveClass(/matrix-cell--missing/);
    await expect(partialCell.locator('.matrix-cell__partial-dot')).toBeVisible();
    await expect(fullCell.locator('.matrix-cell__partial-dot')).toHaveCount(0);

    const lightFullBg = await fullCell.evaluate((el) => getComputedStyle(el).backgroundColor);
    const lightPartialBg = await partialCell.evaluate((el) => getComputedStyle(el).backgroundColor);
    const lightUncollectedBg = await uncollectedCell.evaluate(
      (el) => getComputedStyle(el).backgroundColor,
    );
    const lightMissingBg = await missingCell.evaluate((el) => getComputedStyle(el).backgroundColor);

    expect(lightPartialBg).toBe(lightFullBg);
    expect(lightPartialBg).not.toBe('rgba(0, 0, 0, 0)');
    expect(lightPartialBg).not.toBe('transparent');
    expect(lightUncollectedBg).not.toBe(lightPartialBg);
    expect(lightMissingBg).toBe('rgba(0, 0, 0, 0)');

    await page.getByRole('button', { name: 'Dark theme' }).click();
    const darkFullBg = await fullCell.evaluate((el) => getComputedStyle(el).backgroundColor);
    const darkPartialBg = await partialCell.evaluate((el) => getComputedStyle(el).backgroundColor);
    const darkUncollectedBg = await uncollectedCell.evaluate(
      (el) => getComputedStyle(el).backgroundColor,
    );
    const darkMissingBg = await missingCell.evaluate((el) => getComputedStyle(el).backgroundColor);

    expect(darkPartialBg).toBe(darkFullBg);
    expect(darkPartialBg).not.toBe(lightPartialBg);
    expect(darkPartialBg).not.toBe('rgba(0, 0, 0, 0)');
    expect(darkPartialBg).not.toBe('transparent');
    expect(darkUncollectedBg).not.toBe(darkPartialBg);
    expect(darkMissingBg).toBe('rgba(0, 0, 0, 0)');
    await expect(partialCell.locator('.matrix-cell__partial-dot')).toBeVisible();

    await page.getByRole('button', { name: 'Light theme' }).click();

    // Hover a cell updates the monthly readout with aria-live="off"
    const janCell = analysisPanel.locator('.matrix-cell[aria-label*="Jan 2024"]').first();
    await janCell.hover();
    await expect(analysisPanel.locator('.chart-readout')).toContainText('Jan 2024');
    await expect(analysisPanel.locator('.chart-readout')).toHaveAttribute('aria-live', 'off');

    // Keyboard focus and navigation sets aria-live="polite" and moves through rendered months
    const rovingCell = analysisPanel.locator('.matrix-cell[tabindex="0"]').first();
    await rovingCell.focus();
    await expect(analysisPanel.locator('.chart-readout')).toHaveAttribute('aria-live', 'polite');
    await page.keyboard.press('Home');
    await expect(analysisPanel.locator('.chart-readout')).toContainText('Nov 2023');
    await page.keyboard.press('ArrowRight');
    await expect(analysisPanel.locator('.chart-readout')).toContainText('Dec 2023');

    // Switch back to Columns
    await analysisPanel.getByRole('button', { name: /Columns/ }).click();
    await expect(analysisPanel.locator('svg.chart-svg')).toBeVisible();
  });

  test('selected area inspector persists across same-scope resolution changes and clears on new scope', async ({
    page,
  }) => {
    let holdMap = false;
    let mapGateResolvers: (() => void)[] = [];

    await installSyntheticApi(page, {
      expandAreas: true,
      coarsenClusters: true,
      resolutionAwareClusters: true,
    });

    await page.route('**/api/map**', async (route) => {
      if (holdMap) {
        await new Promise<void>((resolve) => {
          mapGateResolvers.push(resolve);
        });
      }
      await route.fallback();
    });

    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');

    const mapPanel = page.locator('.map-panel');
    await mapPanel.locator('details.areas-disclosure summary').click();

    // Click Show area to select an area
    await mapPanel.getByRole('button', { name: /Show area/ }).first().click();

    // Area inspector card is displayed
    const inspector = mapPanel.locator('.area-inspector');
    await expect(inspector).toBeVisible();
    await expect(inspector).toContainText('Selected area:');
    await expect(inspector).toContainText('Record types:');
    await expect(inspector).toContainText('Sources:');

    // Filter to area button is active
    const filterToAreaBtn = inspector.getByRole('button', { name: /Filter to area/ });
    await expect(filterToAreaBtn).toBeEnabled();

    // Same-scope resolution change (zoom out) resolves anchor into coarser cell and preserves inspector
    await page.locator('.leaflet-control-zoom-out').click();
    await expect(inspector).toBeVisible();
    await expect(inspector).toContainText('Selected area:');

    // Trigger stale state on new filter scope
    holdMap = true;
    await page.getByRole('button', { name: 'Municipal tow only' }).click();
    await expect(inspector).toHaveClass(/is-stale/);
    await expect(filterToAreaBtn).toBeDisabled();

    // Release -> obsolete area inspector clears on completed filter change
    holdMap = false;
    for (const res of mapGateResolvers.splice(0, mapGateResolvers.length)) res();
    await expect(mapPanel.locator('.area-inspector')).toHaveCount(0);

    // Select an area in the new scope, then exercise Close inspector and Filter to area
    await mapPanel.getByRole('button', { name: /Show area/ }).first().click();
    await expect(inspector).toBeVisible();
    await inspector.getByRole('button', { name: /Filter to area/ }).click();
    await expect(page.locator('.active-chips')).toContainText('Area bounds:');
  });
});
