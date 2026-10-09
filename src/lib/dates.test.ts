import { describe, expect, it } from 'vitest';
import { activeDatePresetId, daysInCalendarMonth, presetWindow, shiftIsoDateYears, toIsoDate } from './dates';

// 2026-09-20 at 15:00 UTC is 2026-09-20 in America/Chicago regardless of host OS timezone.
const TODAY = new Date('2026-09-20T15:00:00Z');

describe('toIsoDate', () => {
  it('formats the America/Chicago calendar date with padding', () => {
    expect(toIsoDate(new Date('2024-01-05T15:00:00Z'))).toBe('2024-01-05');
  });

  it('uses America/Chicago rather than UTC when UTC has already crossed midnight', () => {
    // 2026-10-09T02:30:00Z is 2026-10-08 21:30 CDT in Chicago.
    expect(toIsoDate(new Date('2026-10-09T02:30:00Z'))).toBe('2026-10-08');
    // 2026-01-01T04:59:00Z is 2025-12-31 22:59 CST in Chicago.
    expect(toIsoDate(new Date('2026-01-01T04:59:00Z'))).toBe('2025-12-31');
  });

  it('passes an already-formatted YYYY-MM-DD string through unchanged', () => {
    expect(toIsoDate('2024-02-29')).toBe('2024-02-29');
  });
});

describe('shiftIsoDateYears and Feb-29 clamping', () => {
  it('clamps Feb 29 to Feb 28 in non-leap target years instead of overflowing to Mar 1', () => {
    expect(shiftIsoDateYears('2024-02-29', -1)).toBe('2023-02-28');
    expect(shiftIsoDateYears('2024-02-29', -3)).toBe('2021-02-28');
    expect(shiftIsoDateYears('2024-02-29', -5)).toBe('2019-02-28');
  });

  it('preserves Feb 29 when the target year is also a leap year', () => {
    expect(shiftIsoDateYears('2024-02-29', -4)).toBe('2020-02-29');
    expect(daysInCalendarMonth(2024, 2)).toBe(29);
    expect(daysInCalendarMonth(2023, 2)).toBe(28);
  });
});

describe('presetWindow', () => {
  it('returns no bounds for "all dates"', () => {
    expect(presetWindow(null, TODAY)).toEqual({ from: null, to: null });
  });

  it('opens a three-year window ending open', () => {
    expect(presetWindow(3, TODAY)).toEqual({ from: '2023-09-20', to: null });
  });

  it('opens a five-year window', () => {
    expect(presetWindow(5, TODAY)).toEqual({ from: '2021-09-20', to: null });
  });

  it('clamps a leap-day today in America/Chicago to Feb 28 for 3y and 5y presets', () => {
    const leapDayChicago = new Date('2024-02-29T18:00:00Z');
    expect(presetWindow(3, leapDayChicago)).toEqual({ from: '2021-02-28', to: null });
    expect(presetWindow(5, leapDayChicago)).toEqual({ from: '2019-02-28', to: null });
  });

  it('does not mutate the supplied date', () => {
    const today = new Date('2026-09-20T15:00:00Z');
    const before = today.getTime();
    presetWindow(3, today);
    expect(today.getTime()).toBe(before);
    expect(toIsoDate(today)).toBe('2026-09-20');
  });
});

describe('activeDatePresetId', () => {
  it('identifies the all-dates default only when dated is all', () => {
    expect(activeDatePresetId(null, null, TODAY)).toBe('all');
    expect(activeDatePresetId(null, null, TODAY, 'all')).toBe('all');
    expect(activeDatePresetId(null, null, TODAY, 'known')).toBeNull();
    expect(activeDatePresetId(null, null, TODAY, 'unknown')).toBeNull();
  });

  it('identifies preset windows', () => {
    expect(activeDatePresetId('2023-09-20', null, TODAY)).toBe('3y');
    expect(activeDatePresetId('2021-09-20', null, TODAY)).toBe('5y');
    expect(activeDatePresetId('2023-09-20', null, TODAY, 'known')).toBe('3y');
  });

  it('returns null for a custom range', () => {
    expect(activeDatePresetId('2023-09-20', '2024-01-01', TODAY)).toBeNull();
    expect(activeDatePresetId('2022-01-01', null, TODAY)).toBeNull();
  });
});
