import { describe, expect, it } from 'vitest';
import {
  formatCount,
  formatDateRange,
  formatEventDate,
  formatEventDateTime,
  formatMonthLabel,
  formatMonthShort,
  formatUtcTimestamp,
  mergeWarnings,
} from './format';

describe('formatEventDate', () => {
  it('says the date is unknown instead of inventing one', () => {
    expect(formatEventDate(null)).toBe('Date unknown');
    expect(formatEventDate('')).toBe('Date unknown');
    expect(formatEventDate('not a date')).toBe('Date unknown');
  });

  it('formats a Chicago-local calendar string without shifting the day', () => {
    expect(formatEventDate('2024-01-01T00:30:00')).toBe('Jan 1, 2024');
    expect(formatEventDate('2024-12-31T23:45:00')).toBe('Dec 31, 2024');
    expect(formatEventDate('2024-03-04')).toBe('Mar 4, 2024');
  });

  it('keeps the time when one is present', () => {
    expect(formatEventDateTime('2024-03-04T17:05:00')).toBe('Mar 4, 2024, 17:05');
    expect(formatEventDateTime('2024-03-04')).toBe('Mar 4, 2024');
  });
});

describe('formatUtcTimestamp', () => {
  it('labels import timestamps as UTC instants', () => {
    expect(formatUtcTimestamp('2026-09-20T14:03:00Z')).toContain('UTC');
    expect(formatUtcTimestamp('2026-09-20T14:03:00Z')).toContain('Sep 20, 2026');
  });

  it('reports a missing timestamp honestly', () => {
    expect(formatUtcTimestamp(null)).toBe('never');
  });
});

describe('month labels', () => {
  it('formats bucket keys', () => {
    expect(formatMonthLabel('2026-01')).toBe('Jan 2026');
    expect(formatMonthLabel('nonsense')).toBe('nonsense');
  });

  it('has a month-only short form for single-year axes', () => {
    expect(formatMonthShort('2026-02')).toBe('Feb');
    expect(formatMonthShort('nonsense')).toBe('nonsense');
  });
});

describe('formatCount', () => {
  it('groups thousands and marks missing values', () => {
    expect(formatCount(106190)).toBe('106,190');
    expect(formatCount(null)).toBe('—');
  });
});

describe('formatDateRange', () => {
  it('describes open and closed ranges', () => {
    expect(formatDateRange(null, null)).toBe('no dated records loaded');
    expect(formatDateRange('2021-09-20', '2026-09-11')).toBe('Sep 20, 2021 – Sep 11, 2026');
    expect(formatDateRange('2021-09-20', null)).toBe('from Sep 20, 2021');
    expect(formatDateRange(null, '2026-09-11')).toBe('through Sep 11, 2026');
  });
});

describe('mergeWarnings', () => {
  it('deduplicates while keeping first-seen order', () => {
    expect(
      mergeWarnings(['coverage is partial', 'records are not incidents'], ['coverage is partial', 'stale rows retained'], null),
    ).toEqual(['coverage is partial', 'records are not incidents', 'stale rows retained']);
  });

  it('drops blank entries', () => {
    expect(mergeWarnings(['  ', ''])).toEqual([]);
  });
});
