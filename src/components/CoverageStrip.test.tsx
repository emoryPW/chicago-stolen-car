import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { MetaResponse } from '../types/api';
import CoverageStrip from './CoverageStrip';

const META: MetaResponse = {
  total: 1420,
  dateRange: { from: '1970-01-10', to: '2024-02-15' },
  lastUpdated: '2026-10-01T12:00:00Z',
  counting: { view: 'analytics', unit: 'source_records', suppressed: 14 },
  types: [],
  sources: [
    {
      id: 'chicago-crimes',
      name: 'Chicago Police Department Historical Motor Vehicle Theft Archive',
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
      latestRun: null,
      coverageRun: null,
      lastCompletedRun: null,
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
      name: 'Chicago Police Department Online Stolen and Towed Vehicle Public Inquiries',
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
      latestRun: null,
      coverageRun: null,
      lastCompletedRun: null,
      backfill: {
        inProgress: true,
        order: 'oldest_first',
        frontierDate: '2024-01-17',
        stage: 'undated',
        coveredTypes: ['TOW'],
      },
    },
  ],
  warnings: [],
};

describe('CoverageStrip', () => {
  it('renders deliberate source rows, badge alongside Source details summary, and full expanded details', () => {
    const html = renderToStaticMarkup(
      <CoverageStrip meta={META} loading={false} error={null} />,
    );

    expect(html).toContain('coverage-strip__sources');
    expect(html).toContain('Crime reports');
    expect(html).toContain('through Feb 15, 2024');
    expect(html).toContain('Find My Car');
    expect(html).toContain('through Jan 17, 2024');
    expect(html).toContain('Source details (2)');
    expect(html).toContain('Tow history incomplete');
    expect(html).toContain(
      'Chicago Police Department Historical Motor Vehicle Theft Archive',
    );
    expect(html).toContain(
      'Chicago Police Department Online Stolen and Towed Vehicle Public Inquiries',
    );
    expect(html).toContain('12 unmapped of 800 stored records (788 mapped; 800 in analytics)');
    expect(html).toContain(
      '28 unmapped of 634 stored records (606 mapped; 620 in analytics after suppression)',
    );
    expect(html).toContain('This database does not contain a complete historical tow archive.');
  });

  it('preserves unknown source names visibly in the brief list', () => {
    const unknownMeta: MetaResponse = {
      ...META,
      sources: [
        ...META.sources,
        {
          ...META.sources[0],
          id: 'custom-source-id',
          name: 'Custom External Tow Registry',
        },
      ],
    };
    const html = renderToStaticMarkup(
      <CoverageStrip meta={unknownMeta} loading={false} error={null} />,
    );
    expect(html).toContain('Custom External Tow Registry');
    expect(html).toContain('Source details (3)');
  });
});
