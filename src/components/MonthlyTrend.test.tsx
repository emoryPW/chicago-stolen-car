import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { uncollectedMonths } from '../lib/backfill';
import type { MetaSource } from '../types/api';
import { UncollectedNote, describeMonthBucket, pendingCount } from './MonthlyTrend';

// Synthetic fixtures only.
function past(loadedTo: string | null = null): MetaSource {
  return {
    id: 'synthetic-vehicle-search',
    loadedDateRange: { from: null, to: loadedTo },
    backfill: {
      inProgress: true,
      order: 'oldest_first',
      frontierDate: '2024-01-17',
      stage: 'undated',
      coveredTypes: ['TOW'],
    },
  } as unknown as MetaSource;
}

const MONTHS = ['2023-12', '2024-01', '2024-02', '2024-03'];

describe('months after a traversal that has passed the dated records', () => {
  it('are shaded and never drawn as a zero count', () => {
    const band = uncollectedMonths(MONTHS, [past()], { source: null, types: null });
    expect(band).not.toBeNull();
    expect(band?.fromIndex).toBe(2);
    expect(pendingCount(0, true, band)).toBe('Not collected');
    expect(pendingCount(0, false, band)).toBe('0');
    expect(pendingCount(12, true, band)).toBe('12');
    expect(describeMonthBucket({ month: '2024-02', count: 0 }, true, band)).toBe(
      'Feb 2024: not collected',
    );
    expect(describeMonthBucket({ month: '2024-02', count: 5 }, true, band)).toBe(
      'Feb 2024: 5 records, not collected by the backfill',
    );
  });

  it('say nothing was collected, not that counts will rise', () => {
    const band = uncollectedMonths(MONTHS, [past()], { source: null, types: null })!;
    const html = renderToStaticMarkup(<UncollectedNote uncollected={band} />);
    expect(html).toContain('Not collected.');
    expect(html).toContain('nothing was collected');
    expect(html).not.toContain('will rise');
  });

  it('keep the rising wording before the traversal passes the dated records', () => {
    const source = { ...past(), backfill: { ...past().backfill, stage: 'dated' } } as MetaSource;
    const band = uncollectedMonths(MONTHS, [source], { source: null, types: null })!;
    expect(renderToStaticMarkup(<UncollectedNote uncollected={band} />)).toContain('will rise');
    expect(pendingCount(0, true, band)).toBe('0');
    expect(describeMonthBucket({ month: '2024-02', count: 7 }, true, band)).toBe(
      'Feb 2024: 7 records, not yet fully collected',
    );
  });
});
