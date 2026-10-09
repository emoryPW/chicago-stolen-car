import type { DatedFilter } from '../types/api';

/** Date-window presets. All values are plain America/Chicago calendar strings. */

export interface DatePreset {
  id: string;
  label: string;
  /** Number of years back from today, or null for "all dates". */
  years: number | null;
  hint: string;
}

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
