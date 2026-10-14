import { describe, expect, it } from 'vitest';
import {
  activeDatePresetId,
  availableYearsList,
  daysInCalendarMonth,
  derivePeriodSelection,
  periodBounds,
  parseRecentOptionValue,
  presetWindow,
  recentOptionValue,
  recentWindow,
  shiftIsoDateDays,
  shiftIsoDateYears,
  stepYearPeriod,
  toIsoDate,
} from './dates';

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

describe('periodBounds and seasonal dates', () => {
  it('computes 2026 Autumn as Sep 1 through Nov 30', () => {
    expect(periodBounds(2026, 'autumn')).toEqual({
      from: '2026-09-01',
      to: '2026-11-30',
    });
  });

  it('computes Winter of year Y as Dec 1 of Y through end of Feb of Y+1 with leap day handling', () => {
    // 2026 Winter -> 2026-12-01 to 2027-02-28 (2027 is non-leap)
    expect(periodBounds(2026, 'winter')).toEqual({
      from: '2026-12-01',
      to: '2027-02-28',
    });
    // 2023 Winter -> 2023-12-01 to 2024-02-29 (2024 is leap year!)
    expect(periodBounds(2023, 'winter')).toEqual({
      from: '2023-12-01',
      to: '2024-02-29',
    });
  });

  it('computes Spring and Summer bounds', () => {
    expect(periodBounds(2025, 'spring')).toEqual({
      from: '2025-03-01',
      to: '2025-05-31',
    });
    expect(periodBounds(2025, 'summer')).toEqual({
      from: '2025-06-01',
      to: '2025-08-31',
    });
  });

  it('computes full year bounds', () => {
    expect(periodBounds(2024, 'year')).toEqual({
      from: '2024-01-01',
      to: '2024-12-31',
    });
  });

  it('computes real month bounds including leap February', () => {
    expect(periodBounds(2024, '02')).toEqual({
      from: '2024-02-01',
      to: '2024-02-29',
    });
    expect(periodBounds(2025, '02')).toEqual({
      from: '2025-02-01',
      to: '2025-02-28',
    });
    expect(periodBounds(2026, '04')).toEqual({
      from: '2026-04-01',
      to: '2026-04-30',
    });
  });
});

describe('derivePeriodSelection', () => {
  it('derives all dates when from and to are null and dated is all', () => {
    const res = derivePeriodSelection(null, null, 'all');
    expect(res.year).toBe('all');
    expect(res.period).toBe('all');
    expect(res.canStepYear).toBe(false);
  });

  it('derives custom for undated records only', () => {
    const res = derivePeriodSelection(null, null, 'unknown');
    expect(res.year).toBe('custom');
    expect(res.period).toBe('custom');
    expect(res.canStepYear).toBe(false);
  });

  it('derives exact season for 2026 Autumn', () => {
    const res = derivePeriodSelection('2026-09-01', '2026-11-30', 'known');
    expect(res.year).toBe('2026');
    expect(res.period).toBe('autumn');
    expect(res.canStepYear).toBe(true);
    expect(res.label).toBe('2026 Autumn');
  });

  it('derives winter cross-year period including leap year February', () => {
    const res2023 = derivePeriodSelection('2023-12-01', '2024-02-29', 'known');
    expect(res2023.year).toBe('2023');
    expect(res2023.period).toBe('winter');
    expect(res2023.canStepYear).toBe(true);

    const res2026 = derivePeriodSelection('2026-12-01', '2027-02-28', 'known');
    expect(res2026.year).toBe('2026');
    expect(res2026.period).toBe('winter');
    expect(res2026.canStepYear).toBe(true);
  });

  it('derives calendar month', () => {
    const res = derivePeriodSelection('2024-02-01', '2024-02-29', 'known');
    expect(res.year).toBe('2024');
    expect(res.period).toBe('02');
    expect(res.canStepYear).toBe(true);
  });

  it('falls back to custom for arbitrary date bounds', () => {
    const res = derivePeriodSelection('2024-02-10', '2024-03-15', 'known');
    expect(res.year).toBe('custom');
    expect(res.period).toBe('custom');
    expect(res.canStepYear).toBe(false);
  });
});

describe('stepYearPeriod', () => {
  it('steps exactly recognized periods forward and backward', () => {
    expect(stepYearPeriod('2025', 'autumn', 1)).toEqual({
      from: '2026-09-01',
      to: '2026-11-30',
    });
    expect(stepYearPeriod('2026', 'autumn', -1)).toEqual({
      from: '2025-09-01',
      to: '2025-11-30',
    });
  });

  it('preserves winter leap year transitions when stepping', () => {
    // Stepping 2022 Winter to 2023 Winter moves end date to 2024-02-29
    expect(stepYearPeriod('2022', 'winter', 1)).toEqual({
      from: '2023-12-01',
      to: '2024-02-29',
    });
    // Stepping 2023 Winter to 2024 Winter moves end date to 2025-02-28
    expect(stepYearPeriod('2023', 'winter', 1)).toEqual({
      from: '2024-12-01',
      to: '2025-02-28',
    });
  });

  it('disables stepping for custom or all periods', () => {
    expect(stepYearPeriod('all', 'all', 1)).toBeNull();
    expect(stepYearPeriod('custom', 'custom', 1)).toBeNull();
  });
});

describe('availableYearsList', () => {
  it('generates a descending list of years including at least 2001 to 2026', () => {
    const years = availableYearsList('2001-01-01', '2026-10-11', 2026);
    expect(years[0]).toBe('2026');
    expect(years).toContain('2024');
    expect(years).toContain('2001');
    expect(years[years.length - 1]).toBe('2001');
  });

  it('extends earlier if fromBound is earlier', () => {
    const years = availableYearsList('1991-08-29', '2026-10-11', 2026);
    expect(years).toContain('1991');
    expect(years[years.length - 1]).toBe('1991');
  });

  it('includes valid recognized active years outside current meta range (e.g. 2027 or earlier Prev)', () => {
    const yearsNext = availableYearsList('2001-01-01', '2026-10-11', 2026, '2027');
    expect(yearsNext[0]).toBe('2027');
    expect(yearsNext).toContain('2026');

    const yearsPrev = availableYearsList('2001-01-01', '2026-10-11', 2026, '1999');
    expect(yearsPrev).toContain('1999');
    expect(yearsPrev[yearsPrev.length - 1]).toBe('1999');
  });
});

describe('rolling recent windows (7/30/60 calendar days including today)', () => {
  it('counts today as day one: from = today - (N - 1), to = today', () => {
    expect(recentWindow(7, '2026-10-14')).toEqual({ from: '2026-10-08', to: '2026-10-14' });
    expect(recentWindow(30, '2026-10-14')).toEqual({ from: '2026-09-15', to: '2026-10-14' });
    expect(recentWindow(60, '2026-10-14')).toEqual({ from: '2026-08-16', to: '2026-10-14' });
  });

  it('uses the America/Chicago date, not UTC or the host zone', () => {
    // 2026-10-15T02:30Z is still 2026-10-14 21:30 CDT in Chicago.
    expect(recentWindow(7, new Date('2026-10-15T02:30:00Z'))).toEqual({
      from: '2026-10-08',
      to: '2026-10-14',
    });
    // 2026-10-15T05:30Z is 2026-10-15 00:30 CDT: the window has rolled.
    expect(recentWindow(7, new Date('2026-10-15T05:30:00Z')).to).toBe('2026-10-15');
  });

  it('is safe across DST transitions (23 and 25 hour days)', () => {
    // US spring forward 2026-03-08, fall back 2026-11-01.
    expect(recentWindow(7, '2026-03-10')).toEqual({ from: '2026-03-04', to: '2026-03-10' });
    expect(recentWindow(7, '2026-11-03')).toEqual({ from: '2026-10-28', to: '2026-11-03' });
    expect(recentWindow(60, '2026-11-02').from).toBe('2026-09-04');
  });

  it('crosses year boundaries and leap days with calendar arithmetic', () => {
    expect(recentWindow(7, '2026-01-03')).toEqual({ from: '2025-12-28', to: '2026-01-03' });
    expect(recentWindow(30, '2024-03-05')).toEqual({ from: '2024-02-05', to: '2024-03-05' });
    expect(recentWindow(7, '2024-03-02')).toEqual({ from: '2024-02-25', to: '2024-03-02' });
    expect(recentWindow(7, '2023-03-02')).toEqual({ from: '2023-02-24', to: '2023-03-02' });
    expect(recentWindow(60, '2024-03-01').from).toBe('2024-01-02');
    expect(shiftIsoDateDays('2024-02-29', 1)).toBe('2024-03-01');
    expect(shiftIsoDateDays('2025-01-01', -1)).toBe('2024-12-31');
  });

  it('covers exactly N distinct calendar days', () => {
    for (const n of [7, 30, 60]) {
      const { from, to } = recentWindow(n, '2026-10-14');
      const span = (Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / 86_400_000;
      expect(span + 1).toBe(n);
    }
  });

  it('round-trips select values and rejects look-alikes', () => {
    expect(recentOptionValue(30)).toBe('recent-30');
    expect(parseRecentOptionValue('recent-7')).toBe(7);
    expect(parseRecentOptionValue('recent-60')).toBe(60);
    expect(parseRecentOptionValue('recent-14')).toBeNull();
    expect(parseRecentOptionValue('summer')).toBeNull();
    expect(parseRecentOptionValue('07')).toBeNull();
  });
});
