import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { AnalysisResponse, MetaSource } from '../types/api';
import { DEFAULT_FILTERS } from '../lib/filters';
import { mergeTypeCatalog } from '../lib/typeCatalog';
import AnalysisPanel from './AnalysisPanel';

const CRIMES = 'chicago-crimes';
const FMC = 'cpd-find-my-car';
const NAMES = { [CRIMES]: 'Synthetic crimes', [FMC]: 'Synthetic Find My Car' };

const SOURCES: MetaSource[] = [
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

const ANALYSIS: AnalysisResponse = {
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
        { source: CRIMES, count: 100 },
        { source: FMC, count: 100 },
      ],
    })),
  },
  counting: { view: 'analytics', unit: 'source_records', suppressed: 14 },
  warnings: [],
};

describe('AnalysisPanel', () => {
  const catalog = mergeTypeCatalog(null, null, ['ZZSYNTH']);

  it('defaults to Monthly view with one switcher, denominator disclosure, and no stacked four-card layout', () => {
    const html = renderToStaticMarkup(
      <AnalysisPanel
        data={ANALYSIS}
        loading={false}
        stale={false}
        error={null}
        responseUrl="/api/analysis?view=analytics"
        onRetry={() => {}}
        sources={SOURCES}
        sourceNames={NAMES}
        catalog={catalog}
        filters={DEFAULT_FILTERS}
      />,
    );

    expect(html).toContain('Records per month by source');
    expect(html).toContain('1,399 dated records in rendered range');
    expect(html).toContain('19 without an event date');
    expect(html).toContain('2 outside the 600-month window');
    expect(html).toContain('data-response-key="/api/analysis?view=analytics"');
    expect(html).not.toContain('Updating for current filters');
  });

  it('labels stale data as updating and marks the panel busy when filters change', () => {
    const html = renderToStaticMarkup(
      <AnalysisPanel
        data={ANALYSIS}
        loading={true}
        stale={true}
        error={null}
        responseUrl="/api/analysis?view=analytics"
        onRetry={() => {}}
        sources={SOURCES}
        sourceNames={NAMES}
        catalog={catalog}
        filters={{ ...DEFAULT_FILTERS, types: ['TOW'] }}
      />,
    );

    expect(html).toContain('Updating for current filters…');
    expect(html).toContain('is-stale');
    expect(html).toContain('aria-busy="true"');
  });

  it('renders an honest error state with Try again button and no stale numbers', () => {
    const html = renderToStaticMarkup(
      <AnalysisPanel
        data={null}
        loading={false}
        stale={false}
        error="Synthetic failure"
        onRetry={() => {}}
        sources={SOURCES}
        sourceNames={NAMES}
        catalog={catalog}
        filters={DEFAULT_FILTERS}
      />,
    );

    expect(html).toContain('Analysis could not be loaded');
    expect(html).toContain('Synthetic failure');
    expect(html).toContain('Try again');
    expect(html).not.toContain('1,399');
  });
});
