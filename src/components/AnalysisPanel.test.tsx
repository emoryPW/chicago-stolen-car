import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { AnalysisResponse, MetaSource } from '../types/api';
import { DEFAULT_FILTERS } from '../lib/filters';
import { heatBucketIndex, heatBuckets, heatRamp } from '../lib/palette';
import { mergeTypeCatalog } from '../lib/typeCatalog';
import AnalysisPanel, { isStationaryReentry } from './AnalysisPanel';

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

  it('provides both Columns and Calendar matrix presentation controls within Monthly tab', () => {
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

    expect(html).toContain('Columns');
    expect(html).toContain('Calendar matrix');
    expect(html).toContain('Monthly presentation');
  });

  it('defaults to Calendar matrix for long ranges (> 24 months) with one roving tabindex per facet and status parity', () => {
    const months26: string[] = [];
    for (let y = 2022; y <= 2024; y += 1) {
      const endM = y === 2024 ? 2 : 12;
      for (let m = 1; m <= endM; m += 1) {
        months26.push(`${y}-${String(m).padStart(2, '0')}`);
      }
    }

    const longAnalysis: AnalysisResponse = {
      ...ANALYSIS,
      dateRange: { from: '2022-01-01', to: '2024-02-15' },
      monthly: {
        from: '2022-01',
        to: '2024-02',
        capMonths: 600,
        included: 1399,
        excludedUndated: 19,
        excludedOutsideRange: 2,
        buckets: months26.map((month, idx) => ({
          month,
          counts: [
            { source: CRIMES, count: idx % 3 === 0 ? 0 : 50 },
            { source: FMC, count: month === '2024-02' ? 0 : 25 },
          ],
        })),
      },
    };

    const html = renderToStaticMarkup(
      <AnalysisPanel
        data={longAnalysis}
        loading={false}
        stale={false}
        error={null}
        responseUrl="/api/analysis?view=analytics"
        onRetry={() => {}}
        sources={SOURCES}
        sourceNames={NAMES}
        catalog={catalog}
        filters={DEFAULT_FILTERS}
        theme="dark"
      />,
    );

    // Defaults to matrix when > 24 months
    expect(html).toContain('matrix-workspace');
    expect(html).toContain('Records per month');
    // One roving tabindex="0" cell per facet (2 facets -> 2 roving cells)
    const rovingCells = html.match(/class="matrix-cell[^"]*"[^>]*tabindex="0"/g) ?? [];
    expect(rovingCells).toHaveLength(2);
    // Preserves status distinctions
    expect(html).toContain('matrix-cell--collected');
    expect(html).toContain('matrix-cell--zero');
    expect(html).toContain('matrix-cell--partial');
    expect(html).toContain('matrix-cell--uncollected');
    expect(html).toContain('matrix-cell--missing');
  });

  it('retains exact CountLegend quantitative fill on nonzero partial and pending months in light and dark themes while keeping status indicators and distinct zero/uncollected/missing meanings', () => {
    const months26: string[] = [];
    for (let y = 2024; y <= 2026; y += 1) {
      const endM = y === 2026 ? 10 : 12;
      const startM = y === 2024 ? 9 : 1;
      for (let m = startM; m <= endM; m += 1) {
        months26.push(`${y}-${String(m).padStart(2, '0')}`);
      }
    }

    const candidateSources: MetaSource[] = [
      {
        ...SOURCES[0],
        loadedDateRange: { from: '2024-09-01', to: '2026-10-02' },
      },
      {
        ...SOURCES[1],
        loadedDateRange: { from: '2024-09-01', to: '2026-09-28' },
        backfill: {
          inProgress: true,
          order: 'oldest_first',
          frontierDate: '2026-09-27',
          stage: 'undated',
          coveredTypes: ['TOW'],
        },
      },
    ];

    const matrixAnalysis: AnalysisResponse = {
      ...ANALYSIS,
      dateRange: { from: '2024-09-01', to: '2026-10-02' },
      monthly: {
        from: '2024-09',
        to: '2026-10',
        capMonths: 600,
        included: 50000,
        excludedUndated: 19,
        excludedOutsideRange: 0,
        buckets: months26.map((month) => {
          if (month === '2026-08') {
            return {
              month,
              counts: [
                { source: CRIMES, count: 7305 },
                { source: FMC, count: 8375 },
              ],
            };
          }
          if (month === '2026-09') {
            return {
              month,
              counts: [
                { source: CRIMES, count: 1485 },
                { source: FMC, count: 7305 },
              ],
            };
          }
          if (month === '2026-10') {
            return {
              month,
              counts: [
                { source: CRIMES, count: 0 },
                { source: FMC, count: 0 },
              ],
            };
          }
          return {
            month,
            counts: [
              { source: CRIMES, count: 400 },
              { source: FMC, count: 400 },
            ],
          };
        }),
      },
    };

    const buckets = heatBuckets(8375, 6);
    const bucketIdx7305 = heatBucketIndex(7305, buckets);
    const bucketIdx8375 = heatBucketIndex(8375, buckets);
    expect(bucketIdx7305).toBe(bucketIdx8375);

    for (const theme of ['light', 'dark'] as const) {
      const ramp = heatRamp(buckets.length, theme);
      const topFill = ramp[bucketIdx7305];

      const html = renderToStaticMarkup(
        <AnalysisPanel
          data={matrixAnalysis}
          loading={false}
          stale={false}
          error={null}
          responseUrl="/api/analysis?view=analytics"
          onRetry={() => {}}
          sources={candidateSources}
          sourceNames={NAMES}
          catalog={catalog}
          filters={DEFAULT_FILTERS}
          theme={theme}
        />,
      );

      // Full (collected) cell with count 7305 (Crimes Aug 2026) and count 8375 (FMC Aug 2026)
      expect(html).toContain(
        `data-month="2026-08" data-month-index="23" class="matrix-cell matrix-cell--collected" style="background-color:${topFill}" title="Aug 2026: 7,305 records"`,
      );
      expect(html).toContain(
        `data-month="2026-08" data-month-index="23" class="matrix-cell matrix-cell--collected" style="background-color:${topFill}" title="Aug 2026: 8,375 records"`,
      );

      // Partial cell with same count 7305 / same top bucket (FMC Sep 2026) receives identical quantitative fill + partial dot marker
      expect(html).toContain(
        `data-month="2026-09" data-month-index="24" class="matrix-cell matrix-cell--partial" style="background-color:${topFill}" title="Sep 2026: 7,305 records (frontier month, partly collected)"`,
      );
      expect(html).toMatch(
        /data-month="2026-09"[^>]*class="matrix-cell matrix-cell--partial"[^>]*style="background-color:[^"]+"[^>]*><span class="matrix-cell__partial-dot" aria-hidden="true"><\/span><\/td>/,
      );

      // Zero, uncollected (0 count), and missing cells never receive a quantitative ramp color
      expect(html).toMatch(
        /data-month="2026-10"[^>]*class="matrix-cell matrix-cell--zero"(?![^>]*background-color)[^>]*title="Oct 2026: 0 records"/,
      );
      expect(html).toMatch(
        /data-month="2026-10"[^>]*class="matrix-cell matrix-cell--uncollected"(?![^>]*background-color)[^>]*title="Oct 2026: Not collected by backfill"/,
      );
      expect(html).toMatch(
        /data-month="2026-11"[^>]*class="matrix-cell matrix-cell--missing"(?![^>]*background-color)[^>]*title="Nov 2026: outside range"/,
      );
    }

    // Nonzero pending / uncollected-but-held month retains quantitative background-color under hatch
    const pendingAnalysis: AnalysisResponse = {
      ...matrixAnalysis,
      monthly: {
        ...matrixAnalysis.monthly,
        buckets: matrixAnalysis.monthly.buckets.map((b) =>
          b.month === '2026-10'
            ? {
                month: '2026-10',
                counts: [
                  { source: CRIMES, count: 7305 },
                  { source: FMC, count: 7305 },
                ],
              }
            : b,
        ),
      },
    };

    const pendingLightHtml = renderToStaticMarkup(
      <AnalysisPanel
        data={pendingAnalysis}
        loading={false}
        stale={false}
        error={null}
        responseUrl="/api/analysis?view=analytics"
        onRetry={() => {}}
        sources={candidateSources}
        sourceNames={NAMES}
        catalog={catalog}
        filters={DEFAULT_FILTERS}
        theme="light"
      />,
    );
    const lightTopFill = heatRamp(buckets.length, 'light')[bucketIdx7305];
    expect(pendingLightHtml).toContain(
      `data-month="2026-10" data-month-index="25" class="matrix-cell matrix-cell--pending" style="background-color:${lightTopFill}" title="Oct 2026: 7,305 records (not yet fully collected)"`,
    );
  });
});

describe('isStationaryReentry', () => {
  const anchor = { x: 412, y: 640 };

  it('ignores a same-position re-entry only while the keyboard owns the selection', () => {
    expect(isStationaryReentry('keyboard', anchor, { x: 412, y: 640 })).toBe(true);
    expect(isStationaryReentry('keyboard', anchor, { x: 413, y: 639 })).toBe(true);
    expect(isStationaryReentry('pointer', anchor, { x: 412, y: 640 })).toBe(false);
    expect(isStationaryReentry(null, anchor, { x: 412, y: 640 })).toBe(false);
  });

  it('lets real pointer movement through on either axis', () => {
    expect(isStationaryReentry('keyboard', anchor, { x: 414, y: 640 })).toBe(false);
    expect(isStationaryReentry('keyboard', anchor, { x: 412, y: 642 })).toBe(false);
    expect(isStationaryReentry('keyboard', anchor, { x: 520, y: 700 })).toBe(false);
  });

  it('never guesses when the pointer position was never observed', () => {
    expect(isStationaryReentry('keyboard', null, { x: 0, y: 0 })).toBe(false);
  });
});
