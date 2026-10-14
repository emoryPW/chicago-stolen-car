import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { MetaSource } from '../types/api';
import RecentCpdStatus from './RecentCpdStatus';

const SOURCE: MetaSource = {
  id: 'cpd-find-my-car',
  name: 'Synthetic Find My Car',
  url: null,
  status: 'partial',
  count: 10,
  analyticsCount: 10,
  lastUpdated: '2026-10-14T22:56:00Z',
  lastCompletedAt: null,
  loadedDateRange: { from: '2023-01-01', to: '2026-09-30' },
  undated: 0,
  mapped: 10,
  unmapped: 0,
  coverage: null,
  freshnessTtlSeconds: null,
  staleCount: 0,
  latestRun: null,
  backfill: { inProgress: false, order: null, frontierDate: null, stage: null, coveredTypes: [] },
};

function render(patch: Partial<Parameters<typeof RecentCpdStatus>[0]> = {}) {
  return renderToStaticMarkup(
    <RecentCpdStatus
      days={7}
      from="2026-10-08"
      to="2026-10-14"
      source={SOURCE}
      metaLoading={false}
      metaError={null}
      selectedTotal={0}
      mapMode="districts"
      boundaryScheme="police"
      localReadAt={new Date('2026-10-14T20:05:00Z')}
      {...patch}
    />,
  );
}

describe('RecentCpdStatus', () => {
  it('is a labelled region with the actual window, retained date and caveats', () => {
    const html = render();
    expect(html).toContain('aria-label="Recent CPD coverage"');
    expect(html).toContain('data-from="2026-10-08"');
    expect(html).toContain('data-to="2026-10-14"');
    expect(html).toContain('data-retained-through="2026-09-30"');
    expect(html).toContain('Last 7 days: 2026-10-08 to 2026-10-14');
    expect(html).toContain('date held is 2026-09-30');
    expect(html).toContain('No held rows is not evidence of no events');
    expect(html).toContain('Partial coverage');
    expect(html).toContain('0 held Find My Car records match');
  });

  it('states local-only five-minute polling and never claims a source refresh or scheduler', () => {
    const html = render();
    expect(html).toContain('every 5 minutes while the tab is visible');
    expect(html).toContain('not the police source');
    expect(html).toContain('3:05 PM CT');
    expect(html).toContain('cannot tell whether one is scheduled');
    expect(html).not.toMatch(/refreshed from|scheduler (is )?(installed|running)/i);
  });

  it('shows no zero count while the selected total is pending (stale or loading)', () => {
    const html = render({ selectedTotal: null, localReadAt: null });
    expect(html).not.toContain('0 held Find My Car');
    expect(html).toContain('has not finished a local re-read yet');
  });

  it('explains how to switch between grid heatmap and official zones', () => {
    expect(render({ mapMode: 'districts' })).toContain(
      'Showing official police districts. Choose Heatmap above for grid cells instead.',
    );
    expect(render({ mapMode: 'districts', boundaryScheme: 'community' })).toContain('77 official community areas');
    expect(render({ mapMode: 'heatmap' })).toContain('Showing grid heatmap cells. Choose Areas above');
  });
});
