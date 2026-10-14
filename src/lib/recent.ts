import type { MapMode, MetaSource } from '../types/api';
import { CPD_SOURCE_ID } from './filters';
import { formatCount, formatUtcTimestamp } from './format';
import { statusPresentation } from './sources';

/** How often an active rolling window re-reads the local API while the tab is visible. */
export const RECENT_REFRESH_INTERVAL_MS = 5 * 60 * 1000;

/**
 * Selecting a rolling window keeps a heatmap-style view: grid heatmap and official zones
 * stay as they are; point and bubble views switch to the grid heatmap.
 */
export function modeForRecentWindow(mode: MapMode): MapMode {
  return mode === 'heatmap' || mode === 'districts' ? mode : 'heatmap';
}

/** Whole calendar days from `from` to `to` (YYYY-MM-DD, UTC calendar arithmetic). */
export function calendarDaysBetween(from: string, to: string): number {
  const [fy, fm, fd] = from.split('-').map(Number);
  const [ty, tm, td] = to.split('-').map(Number);
  return Math.round((Date.UTC(ty, tm - 1, td) - Date.UTC(fy, fm - 1, fd)) / 86_400_000);
}

export interface PollDecisionInput {
  active: boolean;
  visible: boolean;
  anyInFlight: boolean;
  now: number;
  lastPollAt: number;
  intervalMs?: number;
}

/**
 * A recent-window re-read happens only when the window is active, the tab is visible,
 * nothing selected is still loading (re-reads never overlap), and the interval has elapsed.
 */
export function shouldPollRecent({
  active,
  visible,
  anyInFlight,
  now,
  lastPollAt,
  intervalMs = RECENT_REFRESH_INTERVAL_MS,
}: PollDecisionInput): boolean {
  if (!active || !visible || anyInFlight) return false;
  return now - lastPollAt >= intervalMs;
}

export interface RecentCoverageInput {
  from: string;
  to: string;
  source: MetaSource | null | undefined;
  metaLoading: boolean;
  metaError: string | null;
  /** Selected-scope total, or null while it is loading/stale so a pending count is never shown as 0. */
  selectedTotal: number | null;
}

export interface RecentCoverage {
  /** Rows the local copy holds for the selected window, or null while unknown. */
  countText: string | null;
  retained: string;
  lastWrite: string | null;
  caveats: string[];
  /** True when an empty or short result cannot be read as "no events happened". */
  absenceCaution: boolean;
  /** Days between the latest retained date and the window end, when the copy is behind. */
  behindDays: number | null;
  /** Latest dated Find My Car record held (YYYY-MM-DD), or null. */
  retainedThrough: string | null;
}

export const ABSENCE_CAUTION =
  'No held rows is not evidence of no events: rows missing from this local copy are not proof that no vehicles were towed or reported.';

/** Plain-language, honest account of what the local CPD copy holds for a rolling window. */
export function describeRecentCoverage(input: RecentCoverageInput): RecentCoverage {
  const { from, to, source, metaLoading, metaError, selectedTotal } = input;
  const countText =
    selectedTotal === null
      ? null
      : `${formatCount(selectedTotal)} held Find My Car ${
          selectedTotal === 1 ? 'record matches' : 'records match'
        } the current filters in this window`;

  const caveats: string[] = [];
  let retained: string;
  let lastWrite: string | null = null;
  let behindDays: number | null = null;
  let dataUnknown = false;
  let retainedThrough: string | null = null;

  if (!source) {
    dataUnknown = true;
    retained = metaError
      ? 'Find My Car coverage is unavailable right now, so what this copy holds is unknown.'
      : metaLoading
        ? 'Checking which Find My Car dates are held locally…'
        : 'No Find My Car source is registered in this local database.';
  } else {
    const loadedTo = source.loadedDateRange.to;
    retainedThrough = loadedTo ?? null;
    if (!loadedTo) {
      behindDays = null;
      dataUnknown = true;
      retained = 'No dated Find My Car records are held in this local copy.';
    } else if (loadedTo < from) {
      behindDays = calendarDaysBetween(loadedTo, to);
      retained = `The latest Find My Car date held is ${loadedTo}, ${formatCount(
        behindDays,
      )} ${behindDays === 1 ? 'day' : 'days'} before this window ends. None of this window has been collected yet.`;
    } else if (loadedTo < to) {
      behindDays = calendarDaysBetween(loadedTo, to);
      retained = `Held through ${loadedTo}; the last ${formatCount(behindDays)} ${
        behindDays === 1 ? 'day' : 'days'
      } of this window are not collected yet.`;
    } else {
      retained = `Held through ${loadedTo}. That is the latest tow date held, not proof that every day in this window was read.`;
    }

    lastWrite = source.lastUpdated
      ? `Last local data write ${formatUtcTimestamp(source.lastUpdated)}`
      : 'No local data write is recorded for Find My Car';

    if (source.status !== 'ready') {
      const presentation = statusPresentation(source.status);
      caveats.push(
        `Partial coverage (collection status: ${presentation.label.toLowerCase()}): counts are lower bounds and some days may be missing.`,
      );
    }
  }

  const absenceCaution = dataUnknown || behindDays !== null || selectedTotal === 0;
  return { countText, retained, lastWrite, caveats, absenceCaution, behindDays, retainedThrough };
}

export function findCpdSource(sources: readonly MetaSource[] | undefined): MetaSource | null {
  return sources?.find((source) => source.id === CPD_SOURCE_ID) ?? null;
}
