/** Date-window presets. All values are plain Chicago-local calendar strings. */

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

/** Local calendar date as YYYY-MM-DD (no UTC conversion, no timezone suffix). */
export function toIsoDate(date: Date): string {
  const year = String(date.getFullYear()).padStart(4, '0');
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

export interface DateWindow {
  from: string | null;
  to: string | null;
}

/**
 * Preset window: `from` is today minus N years, `to` stays open so the newest loaded
 * records are always included (the official crime feed also lags about seven days).
 */
export function presetWindow(years: number | null, today: Date): DateWindow {
  if (years === null) return { from: null, to: null };
  const start = new Date(today.getTime());
  start.setFullYear(start.getFullYear() - years);
  return { from: toIsoDate(start), to: null };
}

export function activeDatePresetId(
  from: string | null,
  to: string | null,
  today: Date,
): string | null {
  for (const preset of DATE_PRESETS) {
    const window = presetWindow(preset.years, today);
    if (window.from === (from || null) && window.to === (to || null)) return preset.id;
  }
  return null;
}
