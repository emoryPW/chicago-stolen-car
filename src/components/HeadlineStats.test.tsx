import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { SummaryResponse } from '../types/api';
import HeadlineStats from './HeadlineStats';

const SUMMARY: SummaryResponse = {
  total: 1420,
  mapped: 1380,
  unmapped: 40,
  undated: 19,
  byType: [{ code: 'STLVEH', count: 800 }],
  bySource: [{ id: 'chicago-crimes', count: 800 }],
  monthly: [],
  dateRange: { from: '1970-01-10', to: '2024-02-15' },
  counting: { view: 'analytics', unit: 'source_records', suppressed: 14 },
  warnings: [],
};

describe('HeadlineStats', () => {
  it('renders primary count, Selection details, metadata, and shortened caveat', () => {
    const html = renderToStaticMarkup(
      <HeadlineStats
        summary={SUMMARY}
        loading={false}
        stale={false}
        error={null}
        onRetry={() => {}}
        emptySelection={false}
      />,
    );

    expect(html).toContain('Selected source records');
    expect(html).toContain('1,420');
    expect(html).toContain('Selection details');
    expect(html).toContain('1,380');
    expect(html).toContain('40');
    expect(html).toContain('19');
    expect(html).toContain('14');
    expect(html).toContain('Analytics view');
    expect(html).toContain('Jan 10, 1970 – Feb 15, 2024');
    expect(html).toContain('<strong>Source records</strong>—not unique crimes or current locations.');
    expect(html).not.toContain('Counts are source records');
  });

  it('renders active filter chips with removal labels and reset button', () => {
    const html = renderToStaticMarkup(
      <HeadlineStats
        summary={SUMMARY}
        loading={false}
        stale={false}
        error={null}
        onRetry={() => {}}
        emptySelection={false}
        chips={[
          { id: 't1', label: 'Stolen vehicle', removeLabel: 'Remove type', nextFilters: {} as never },
          { id: 't2', label: 'Tow', removeLabel: 'Remove type', nextFilters: {} as never },
        ]}
        onChangeFilters={() => {}}
      />,
    );

    expect(html).toContain('Stolen vehicle');
    expect(html).toContain('Tow');
    expect(html).toContain('Reset filters');
  });

  it('renders loading and error states honestly', () => {
    const loadingHtml = renderToStaticMarkup(
      <HeadlineStats
        summary={null}
        loading={true}
        stale={false}
        error={null}
        onRetry={() => {}}
        emptySelection={false}
      />,
    );
    expect(loadingHtml).toContain('Counting matching records…');

    const errorHtml = renderToStaticMarkup(
      <HeadlineStats
        summary={null}
        loading={false}
        stale={false}
        error="Synthetic summary error"
        onRetry={() => {}}
        emptySelection={false}
      />,
    );
    expect(errorHtml).toContain('Summary could not be loaded');
    expect(errorHtml).toContain('Synthetic summary error');
  });
});
