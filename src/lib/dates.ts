import type { DatedFilter } from '../types/api';

/** Date-window presets. All values are plain America/Chicago calendar strings. */

export interface DatePreset {
  id: string;
  label: string;
  /** Number of years back from today, or null for "all dates". */
  years: number | null;
  hint: string;
}

export type SeasonCode = 'spring' | 'summer' | 'autumn' | 'winter';
export type MonthCode =
  | '01'
  | '02'
  | '03'
  | '04'
  | '05'
  | '06'
  | '07'
  | '08'
  | '09'
  | '10'
  | '11'
  | '12';
export type PeriodCode = 'all' | 'year' | SeasonCode | MonthCode | 'custom';

export interface SeasonMonthOption {
  value: PeriodCode;
  label: string;
  hint: string;
}

export const SEASON_MONTH_OPTIONS: readonly SeasonMonthOption[] = [
  { value: 'all', label: 'All dates & seasons', hint: 'No date bounds — includes undated records.' },
  { value: 'year', label: 'Full year', hint: 'January 1 through December 31.' },
  { value: 'spring', label: 'Spring (Mar–May)', hint: 'March 1 through May 31.' },
  { value: 'summer', label: 'Summer (Jun–Aug)', hint: 'June 1 through August 31.' },
  { value: 'autumn', label: 'Autumn (Sep–Nov)', hint: 'September 1 through November 30.' },
  { value: 'winter', label: 'Winter (Dec–Feb)', hint: 'December 1 of this year through end of February next year.' },
  { value: '01', label: 'January', hint: 'Jan 1 through Jan 31.' },
  { value: '02', label: 'February', hint: 'Feb 1 through calendar month end (handles leap year).' },
  { value: '03', label: 'March', hint: 'Mar 1 through Mar 31.' },
  { value: '04', label: 'April', hint: 'Apr 1 through Apr 30.' },
  { value: '05', label: 'May', hint: 'May 1 through May 31.' },
  { value: '06', label: 'June', hint: 'Jun 1 through Jun 30.' },
  { value: '07', label: 'July', hint: 'Jul 1 through Jul 31.' },
  { value: '08', label: 'August', hint: 'Aug 1 through Aug 31.' },
  { value: '09', label: 'September', hint: 'Sep 1 through Sep 30.' },
  { value: '10', label: 'October', hint: 'Oct 1 through Oct 31.' },
  { value: '11', label: 'November', hint: 'Nov 1 through Nov 30.' },
  { value: '12', label: 'December', hint: 'Dec 1 through Dec 31.' },
  { value: 'custom', label: 'Custom range', hint: 'Manual date bounds or partial window.' },
];

export const MONTH_NAMES: Record<MonthCode, string> = {
  '01': 'January',
  '02': 'February',
  '03': 'March',
  '04': 'April',
  '05': 'May',
  '06': 'June',
  '07': 'July',
  '08': 'August',
  '09': 'September',
  '10': 'October',
  '11': 'November',
  '12': 'December',
};

export const DATE_PRESETS: DatePreset[] = [
  {
    id: 'all',
    label: 'All dates',
    years: null,
    hint: 'No date bounds — undated records stay included.',
  },
  { id: '3y', label: 'Last 3 years', years: 3, hint: 'Excludes records without an event date.' },
  { id: '5y', label: 'Last 5 years', years: 5, hint: 'Excludes records without an event date.' },
];

const CHICAGO_DATE_PARTS = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/Chicago',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
});

/**
 * Format a Date or YYYY-MM-DD string as an America/Chicago calendar date (YYYY-MM-DD),
 * never with a UTC suffix.
 */
export function toIsoDate(date: Date | string): string {
  if (typeof date === 'string') {
    if (/^\d{4}-\d{2}-\d{2}$/.test(date)) return date;
    const parsed = new Date(date);
    if (!Number.isNaN(parsed.getTime())) return toIsoDate(parsed);
    return date;
  }
  const parts = CHICAGO_DATE_PARTS.formatToParts(date);
  let year = '';
  let month = '';
  let day = '';
  for (const part of parts) {
    if (part.type === 'year') year = part.value;
    else if (part.type === 'month') month = part.value;
    else if (part.type === 'day') day = part.value;
  }
  return `${year.padStart(4, '0')}-${month.padStart(2, '0')}-${day.padStart(2, '0')}`;
}

/** Days in a 1-indexed Gregorian month (handles leap years including century rules). */
export function daysInCalendarMonth(year: number, month: number): number {
  return new Date(Date.UTC(year, month, 0)).getUTCDate();
}

/**
 * Shift a YYYY-MM-DD calendar date by `deltaYears`, clamping Feb 29 to Feb 28 when the
 * target year is not a leap year instead of overflowing into March 1.
 */
export function shiftIsoDateYears(isoDate: string, deltaYears: number): string {
  const [year, month, day] = isoDate.split('-').map(Number);
  const targetYear = year + deltaYears;
  const clampedDay = Math.min(day, daysInCalendarMonth(targetYear, month));
  return `${String(targetYear).padStart(4, '0')}-${String(month).padStart(2, '0')}-${String(clampedDay).padStart(2, '0')}`;
}

export interface DateWindow {
  from: string | null;
  to: string | null;
}

/**
 * Preset window: `from` is today (in America/Chicago) minus N years with Feb 29 clamped
 * to Feb 28; `to` stays open so the newest loaded records are always included.
 */
export function presetWindow(years: number | null, today: Date | string): DateWindow {
  if (years === null) return { from: null, to: null };
  return { from: shiftIsoDateYears(toIsoDate(today), -years), to: null };
}

/** Rolling windows offered for the Find My Car (CPD) copy, counted in calendar days including today. */
export const RECENT_WINDOW_DAYS = [7, 30, 60] as const;
export type RecentDays = (typeof RECENT_WINDOW_DAYS)[number];

export const RECENT_OPTION_PREFIX = 'recent-';

export function recentOptionValue(days: RecentDays): string {
  return `${RECENT_OPTION_PREFIX}${days}`;
}

/** Parse a `recent-N` select value; anything that is not an offered window gives null. */
export function parseRecentOptionValue(value: string): RecentDays | null {
  if (!value.startsWith(RECENT_OPTION_PREFIX)) return null;
  const days = Number(value.slice(RECENT_OPTION_PREFIX.length));
  return (RECENT_WINDOW_DAYS as readonly number[]).includes(days) ? (days as RecentDays) : null;
}

/**
 * Shift a YYYY-MM-DD calendar date by whole days using pure UTC calendar arithmetic. No
 * local-zone or DST arithmetic is involved, so 23/25-hour days, year ends and leap days
 * cannot skew the result.
 */
export function shiftIsoDateDays(isoDate: string, deltaDays: number): string {
  const [year, month, day] = isoDate.split('-').map(Number);
  const shifted = new Date(Date.UTC(year, month - 1, day + deltaDays));
  const y = shifted.getUTCFullYear();
  return `${String(y).padStart(4, '0')}-${String(shifted.getUTCMonth() + 1).padStart(2, '0')}-${String(shifted.getUTCDate()).padStart(2, '0')}`;
}

/**
 * Rolling window of `days` calendar days that includes today in America/Chicago:
 * `from = today - (days - 1)`, `to = today`. It is never anchored to the loaded date range.
 */
export function recentWindow(days: number, today: Date | string): { from: string; to: string } {
  const to = toIsoDate(today);
  return { from: shiftIsoDateDays(to, -(days - 1)), to };
}

export function activeDatePresetId(
  from: string | null,
  to: string | null,
  today: Date | string,
  dated: DatedFilter = 'all',
): string | null {
  const normalizedFrom = from || null;
  const normalizedTo = to || null;
  if (normalizedFrom === null && normalizedTo === null) {
    return dated === 'all' ? 'all' : null;
  }
  if (dated === 'unknown') return null;
  for (const preset of DATE_PRESETS) {
    if (preset.years === null) continue;
    const window = presetWindow(preset.years, today);
    if (window.from === normalizedFrom && window.to === normalizedTo) return preset.id;
  }
  return null;
}

/**
 * Compute inclusive YYYY-MM-DD bounds for a recognized year and period code.
 * Winter of year Y spans Dec 1 of year Y through end of Feb of year Y+1.
 * Autumn 2026 spans 2026-09-01 through 2026-11-30.
 * Months use real calendar ends, including leap February.
 */
export function periodBounds(
  year: number,
  period: PeriodCode,
): { from: string; to: string } | null {
  if (!Number.isInteger(year) || year < 1000 || year > 9999) return null;
  const Y = String(year).padStart(4, '0');

  switch (period) {
    case 'year':
      return { from: `${Y}-01-01`, to: `${Y}-12-31` };
    case 'spring':
      return { from: `${Y}-03-01`, to: `${Y}-05-31` };
    case 'summer':
      return { from: `${Y}-06-01`, to: `${Y}-08-31` };
    case 'autumn':
      return { from: `${Y}-09-01`, to: `${Y}-11-30` };
    case 'winter': {
      const nextYear = year + 1;
      const daysInFeb = daysInCalendarMonth(nextYear, 2);
      return {
        from: `${Y}-12-01`,
        to: `${String(nextYear).padStart(4, '0')}-02-${String(daysInFeb).padStart(2, '0')}`,
      };
    }
    case '01':
    case '02':
    case '03':
    case '04':
    case '05':
    case '06':
    case '07':
    case '08':
    case '09':
    case '10':
    case '11':
    case '12': {
      const m = Number(period);
      const days = daysInCalendarMonth(year, m);
      return {
        from: `${Y}-${period}-01`,
        to: `${Y}-${period}-${String(days).padStart(2, '0')}`,
      };
    }
    default:
      return null;
  }
}

export interface DerivedPeriodState {
  year: string;
  period: PeriodCode;
  canStepYear: boolean;
  label: string;
}

/**
 * Derive the displayed period preset strictly from the actual from/to bounds and datedness,
 * so manual or custom ranges cannot leave a false preset label.
 */
export function derivePeriodSelection(
  from: string | null,
  to: string | null,
  dated: DatedFilter = 'all',
): DerivedPeriodState {
  const normFrom = from || null;
  const normTo = to || null;

  if (dated === 'unknown') {
    return {
      year: 'custom',
      period: 'custom',
      canStepYear: false,
      label: 'No event date only',
    };
  }

  if (normFrom === null && normTo === null) {
    if (dated === 'all') {
      return {
        year: 'all',
        period: 'all',
        canStepYear: false,
        label: 'All dates & seasons',
      };
    }
    return {
      year: 'custom',
      period: 'custom',
      canStepYear: false,
      label: 'Known date only',
    };
  }

  if (normFrom && normTo) {
    // 1. Check winter cross-year period: Y-12-01 through (Y+1)-02-DD
    const winterMatch = /^(\d{4})-12-01$/.exec(normFrom);
    if (winterMatch) {
      const Y = Number(winterMatch[1]);
      const nextY = Y + 1;
      const daysInFeb = daysInCalendarMonth(nextY, 2);
      const expectedWinterEnd = `${String(nextY).padStart(4, '0')}-02-${String(daysInFeb).padStart(2, '0')}`;
      if (normTo === expectedWinterEnd) {
        return {
          year: String(Y),
          period: 'winter',
          canStepYear: true,
          label: `${Y} Winter (${normFrom} – ${normTo})`,
        };
      }
    }

    // 2. Check same-year periods: year, spring, summer, autumn, or calendar month
    const fromYear = normFrom.slice(0, 4);
    const toYear = normTo.slice(0, 4);
    if (fromYear === toYear && /^\d{4}$/.test(fromYear)) {
      const Y = Number(fromYear);
      // Full year
      if (normFrom === `${fromYear}-01-01` && normTo === `${fromYear}-12-31`) {
        return {
          year: fromYear,
          period: 'year',
          canStepYear: true,
          label: `${fromYear} Full year`,
        };
      }
      // Spring
      if (normFrom === `${fromYear}-03-01` && normTo === `${fromYear}-05-31`) {
        return {
          year: fromYear,
          period: 'spring',
          canStepYear: true,
          label: `${fromYear} Spring`,
        };
      }
      // Summer
      if (normFrom === `${fromYear}-06-01` && normTo === `${fromYear}-08-31`) {
        return {
          year: fromYear,
          period: 'summer',
          canStepYear: true,
          label: `${fromYear} Summer`,
        };
      }
      // Autumn
      if (normFrom === `${fromYear}-09-01` && normTo === `${fromYear}-11-30`) {
        return {
          year: fromYear,
          period: 'autumn',
          canStepYear: true,
          label: `${fromYear} Autumn`,
        };
      }
      // Single month
      const fromMonth = normFrom.slice(5, 7);
      const toMonth = normTo.slice(5, 7);
      if (fromMonth === toMonth && /^(0[1-9]|1[0-2])$/.test(fromMonth)) {
        const m = Number(fromMonth);
        const days = daysInCalendarMonth(Y, m);
        if (
          normFrom === `${fromYear}-${fromMonth}-01` &&
          normTo === `${fromYear}-${fromMonth}-${String(days).padStart(2, '0')}`
        ) {
          const mCode = fromMonth as MonthCode;
          return {
            year: fromYear,
            period: mCode,
            canStepYear: true,
            label: `${MONTH_NAMES[mCode] ?? fromMonth} ${fromYear}`,
          };
        }
      }
    }
  }

  return {
    year: 'custom',
    period: 'custom',
    canStepYear: false,
    label: `${normFrom ?? '...'} to ${normTo ?? '...'}`,
  };
}

/**
 * Step an exactly recognized period forward or backward by `deltaYears`.
 * Preserves the period type (e.g. Autumn, Winter, March) and clamps leap year February appropriately.
 * Returns null if the period is ambiguous or custom.
 */
export function stepYearPeriod(
  yearStr: string,
  period: PeriodCode,
  deltaYears: number,
): { from: string; to: string } | null {
  if (yearStr === 'all' || yearStr === 'custom' || period === 'all' || period === 'custom') {
    return null;
  }
  const year = Number(yearStr);
  if (!Number.isInteger(year)) return null;
  return periodBounds(year + deltaYears, period);
}

/**
 * Generate a sorted descending list of available year strings for the Year dropdown,
 * spanning from the earliest relevant year up to the current Chicago calendar year,
 * and including any recognized active year outside the current metadata range
 * (for example after stepping to 2027 or earlier years) without promising loaded coverage.
 */
export function availableYearsList(
  fromBound?: string | null,
  toBound?: string | null,
  referenceYear = 2026,
  activeYear?: string | number | null,
): string[] {
  let maxYear = Math.max(2026, referenceYear);
  let minYear = 2001;

  if (toBound && /^\d{4}/.test(toBound)) {
    maxYear = Math.max(maxYear, Number(toBound.slice(0, 4)));
  }
  if (fromBound && /^\d{4}/.test(fromBound)) {
    minYear = Math.min(minYear, Number(fromBound.slice(0, 4)));
  }
  if (activeYear !== undefined && activeYear !== null) {
    const parsedActive =
      typeof activeYear === 'number'
        ? activeYear
        : /^\d{4}$/.test(String(activeYear))
          ? Number(activeYear)
          : Number.NaN;
    if (Number.isInteger(parsedActive) && parsedActive >= 1000 && parsedActive <= 9999) {
      maxYear = Math.max(maxYear, parsedActive);
      minYear = Math.min(minYear, parsedActive);
    }
  }

  const years: string[] = [];
  for (let y = maxYear; y >= minYear; y -= 1) {
    years.push(String(y));
  }
  return years;
}
