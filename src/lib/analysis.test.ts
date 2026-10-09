import { describe, expect, it } from 'vitest';
import type { AnalysisResponse, MetaSource } from '../types/api';
import {
  analysisSourceIds,
  buildCompositionView,
  buildMappingView,
  buildMonthlyView,
  buildWeekdayView,
  formatShare,
  weekdayLabel,
} from './analysis';
import { mergeTypeCatalog } from './typeCatalog';

const CRIMES = 'chicago-crimes';
const FMC = 'cpd-find-my-car';
const NAMES = { [CRIMES]: 'Synthetic crimes', [FMC]: 'Synthetic Find My Car' };

const META_SOURCES: MetaSource[] = [
  {
    id: CRIMES,
    name: NAMES[CRIMES],
    url: null,
    status: 'ready',
    count: 800,
    analyticsCount: 800,
    lastUpdated: null,
    lastCompletedAt: null,
    loadedDateRange: { from: '2023-11-01', to: '2024-02-15' },
    undated: 0,
    mapped: 788,
    unmapped: 12,
    coverage: null,
    freshnessTtlSeconds: null,
    staleCount: 0,
    latestRun: null,
    backfill: { inProgress: false, order: null, frontierDate: null, stage: null, coveredTypes: [] },
  },
  {
    id: FMC,
    name: NAMES[FMC],
    url: null,
    status: 'partial',
    count: 634,
    analyticsCount: 620,
    lastUpdated: null,
    lastCompletedAt: null,
    loadedDateRange: { from: '2023-11-01', to: '2024-01-17' },
    undated: 19,
    mapped: 592,
    unmapped: 28,
    coverage: null,
    freshnessTtlSeconds: 172800,
    staleCount: 610,
    latestRun: null,
    backfill: {
      inProgress: true,
      order: 'oldest_first',
      frontierDate: '2024-01-17',
      stage: 'undated',
      coveredTypes: ['TOW'],
    },
  },
];

const SAMPLE_ANALYSIS: AnalysisResponse = {
  scope: 'selected_records',
  total: 1420,
  mapped: 1380,
  unmapped: 40,
  dated: 1401,
  undated: 19,
  dateRange: { from: '2023-11-01', to: '2024-02-15' },
  composition: [
    { source: CRIMES, recordType: 'STLVEH', count: 800 },
    { source: FMC, recordType: 'TOW', count: 320 },
    { source: FMC, recordType: 'PVTTOW', count: 290 },
    { source: FMC, recordType: 'REPOSS', count: 8 },
    { source: FMC, recordType: 'ZZSYNTH', count: 2 },
  ],
  mapping: [
    { source: CRIMES, locationMethod: 'source', count: 760 },
    { source: CRIMES, locationMethod: 'block-centroid', count: 28 },
    { source: CRIMES, locationMethod: 'unmapped', count: 12 },
    { source: FMC, locationMethod: 'source', count: 0 },
    { source: FMC, locationMethod: 'block-centroid', count: 592 },
    { source: FMC, locationMethod: 'unmapped', count: 28 },
  ],
  monthly: {
    from: '2023-11',
    to: '2024-02',
    capMonths: 600,
    included: 1399,
    excludedUndated: 19,
    excludedOutsideRange: 2,
    buckets: [
      {
        month: '2023-11',
        counts: [
          { source: CRIMES, count: 200 },
          { source: FMC, count: 110 },
        ],
      },
      {
        month: '2023-12',
        counts: [
          { source: CRIMES, count: 220 },
          { source: FMC, count: 200 },
        ],
      },
      {
        month: '2024-01',
        counts: [
          { source: CRIMES, count: 250 },
          { source: FMC, count: 291 },
        ],
      },
      {
        month: '2024-02',
        counts: [
          { source: CRIMES, count: 128 },
          { source: FMC, count: 0 },
        ],
      },
    ],
  },
  weekday: {
    included: 1401,
    excludedUndated: 19,
    buckets: [1, 2, 3, 4, 5, 6, 7].map((day) => ({
      weekday: day,
      counts: [
        { source: CRIMES, count: 100 + day * 2 },
        { source: FMC, count: 80 + day },
      ],
    })),
  },
  counting: { view: 'analytics', unit: 'source_records', suppressed: 14 },
  warnings: [],
};

describe('formatShare', () => {
  it('returns Not applicable when the denominator is zero or non-finite', () => {
    expect(formatShare(0, 0)).toBe('Not applicable');
    expect(formatShare(5, 0)).toBe('Not applicable');
    expect(formatShare(0, Number.NaN)).toBe('Not applicable');
  });

  it('formats zero, small non-zero (<0.1%), normal and full shares', () => {
    expect(formatShare(0, 100)).toBe('0.0%');
    expect(formatShare(1, 5000)).toBe('<0.1%');
    expect(formatShare(25, 100)).toBe('25.0%');
    expect(formatShare(100, 100)).toBe('100.0%');
  });
});

describe('analysisSourceIds', () => {
  it('returns selected sources in meta order and empty array when sources=[]', () => {
    expect(analysisSourceIds(SAMPLE_ANALYSIS, META_SOURCES, { sources: null })).toEqual([
      CRIMES,
      FMC,
    ]);
    expect(analysisSourceIds(SAMPLE_ANALYSIS, META_SOURCES, { sources: [FMC] })).toEqual([FMC]);
    expect(analysisSourceIds(SAMPLE_ANALYSIS, META_SOURCES, { sources: [] })).toEqual([]);
  });
});

describe('buildCompositionView', () => {
  it('computes source-faceted composition, preserves unknown codes, and shares maxCount', () => {
    const catalog = mergeTypeCatalog(null, null);
    const model = buildCompositionView(
      SAMPLE_ANALYSIS,
      [CRIMES, FMC],
      catalog,
      NAMES,
      META_SOURCES,
      { types: null, source: null, sources: null },
    );

    expect(model.total).toBe(1420);
    expect(model.maxCount).toBe(800);
    expect(model.facets).toHaveLength(2);

    const fmcFacet = model.facets[1];
    expect(fmcFacet.sourceTotal).toBe(620);
    const unknownRow = fmcFacet.rows.find((row) => row.code === 'ZZSYNTH');
    expect(unknownRow).toBeDefined();
    expect(unknownRow?.unknown).toBe(true);
    expect(unknownRow?.count).toBe(2);
    expect(unknownRow?.sourceShare).toBe('0.3%');
    expect(unknownRow?.totalShare).toBe('0.1%');
  });
});

describe('buildMonthlyView', () => {
  it('shares maxCount across source facets, shades only the backfilling source, and discloses denominators', () => {
    const model = buildMonthlyView(SAMPLE_ANALYSIS, [CRIMES, FMC], NAMES, META_SOURCES, {
      types: null,
    });
    expect(model.months).toEqual(['2023-11', '2023-12', '2024-01', '2024-02']);
    expect(model.maxCount).toBe(291);
    expect(model.facets[0].uncollected).toBeNull();
    expect(model.facets[1].uncollected).not.toBeNull();
    expect(model.facets[1].uncollected?.fromIndex).toBe(3);
    expect(model.denominatorSummary).toContain('1,399 dated records in rendered range');
    expect(model.denominatorSummary).toContain('19 without an event date');
    expect(model.denominatorSummary).toContain('2 outside the 600-month window');
  });
});

describe('buildWeekdayView', () => {
  it('orders Monday through Sunday with shared maxCount and undated exclusion disclosure', () => {
    const model = buildWeekdayView(SAMPLE_ANALYSIS, [CRIMES, FMC], NAMES);
    expect(model.weekdays).toEqual([1, 2, 3, 4, 5, 6, 7]);
    expect(weekdayLabel(1, 'long')).toBe('Monday');
    expect(weekdayLabel(7, 'long')).toBe('Sunday');
    expect(model.facets[0].points[0].shortLabel).toBe('Mon');
    expect(model.facets[0].points[6].shortLabel).toBe('Sun');
    expect(model.denominatorSummary).toContain('1,401 dated records included');
    expect(model.denominatorSummary).toContain('19 without an event date excluded');
  });
});

describe('buildMappingView', () => {
  it('reconciles mapped and unmapped counts across source facets', () => {
    const model = buildMappingView(SAMPLE_ANALYSIS, [CRIMES, FMC], NAMES);
    expect(model.total).toBe(1420);
    expect(model.mapped).toBe(1380);
    expect(model.unmapped).toBe(40);
    expect(model.facets[0].mappedCount).toBe(788);
    expect(model.facets[0].unmappedCount).toBe(12);
    expect(model.facets[1].mappedCount).toBe(592);
    expect(model.facets[1].unmappedCount).toBe(28);
  });
});
