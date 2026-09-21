const NUMBER = new Intl.NumberFormat('en-US');
const COMPACT = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 });

const MONTH_NAMES = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
];

export function formatCount(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  return NUMBER.format(value);
}

export function formatCompact(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  return Math.abs(value) < 10000 ? NUMBER.format(value) : COMPACT.format(value);
}

/**
 * Event dates are Chicago-local calendar strings. They are formatted by splitting the
 * string, never by `new Date(...)`, so the browser's timezone can never shift a date
 * by a day. Unknown stays unknown: nulls never inherit an import timestamp.
 */
export function formatEventDate(occurredAt: string | null | undefined): string {
  const parsed = parseLocalStamp(occurredAt);
  if (!parsed) return 'Date unknown';
  const { year, month, day } = parsed;
  const name = MONTH_NAMES[month - 1] ?? String(month);
  return `${name} ${day}, ${year}`;
}

export function formatEventDateTime(occurredAt: string | null | undefined): string {
  const parsed = parseLocalStamp(occurredAt);
  if (!parsed) return 'Date unknown';
  const date = formatEventDate(occurredAt);
  if (parsed.time === null) return date;
  return `${date}, ${parsed.time}`;
}

export function parseLocalStamp(
  value: string | null | undefined,
): { year: number; month: number; day: number; time: string | null } | null {
  if (!value) return null;
  const match = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?/.exec(value);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  if (month < 1 || month > 12 || day < 1 || day > 31) return null;
  const time = match[4] !== undefined && match[5] !== undefined ? `${match[4]}:${match[5]}` : null;
  return { year, month, day, time };
}

/** "2026-01" -> "Jan 2026". Returns the raw bucket key if it is not a month. */
export function formatMonthLabel(month: string): string {
  const match = /^(\d{4})-(\d{2})$/.exec(month);
  if (!match) return month;
  const name = MONTH_NAMES[Number(match[2]) - 1];
  return name ? `${name} ${match[1]}` : month;
}

/**
 * "2026-01" -> "Jan". Only safe on an axis whose visible ticks all sit in one year;
 * sparse multi-year ticks must keep the year (see `monthTickPlan` in lib/chart.ts).
 */
export function formatMonthShort(month: string): string {
  const match = /^(\d{4})-(\d{2})$/.exec(month);
  if (!match) return month;
  return MONTH_NAMES[Number(match[2]) - 1] ?? month;
}

/**
 * Import/observation timestamps are real UTC instants and are always labelled as
 * such, so they can never be mistaken for an event date.
 */
export function formatUtcTimestamp(value: string | null | undefined): string {
  if (!value) return 'never';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'unknown';
  const formatted = new Intl.DateTimeFormat('en-US', {
    timeZone: 'UTC',
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(date);
  return `${formatted} UTC`;
}

export function formatDateRange(from: string | null, to: string | null): string {
  if (!from && !to) return 'no dated records loaded';
  if (from && to) return `${formatEventDate(from)} – ${formatEventDate(to)}`;
  if (from) return `from ${formatEventDate(from)}`;
  return `through ${formatEventDate(to)}`;
}

export function pluralize(count: number, singular: string, plural?: string): string {
  return count === 1 ? singular : (plural ?? `${singular}s`);
}

/** Deduplicate warning strings from several endpoints while keeping their order. */
export function mergeWarnings(...lists: (string[] | null | undefined)[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const list of lists) {
    for (const warning of list ?? []) {
      const text = warning.trim();
      if (!text || seen.has(text)) continue;
      seen.add(text);
      out.push(text);
    }
  }
  return out;
}
