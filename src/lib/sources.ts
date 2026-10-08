import type { MetaSource, SourceStatus } from '../types/api';
import { backfillDetail, backfillRunNote, runScopeLabel } from './backfill';
import { formatCount, formatDateRange, formatEventDate, formatUtcTimestamp } from './format';

export interface StatusPresentation {
  label: string;
  tone: 'neutral' | 'good' | 'warning' | 'critical';
  meaning: string;
}

/**
 * `ready` means the coverage run finished its last requested bounded scope — never "complete
 * history" and never "current vehicle status" (docs/API.md § meta).
 *
 * These describe the *coverage* run (the latest source-wide run), which is what `status` is
 * derived from, not `latestRun` (the latest run of any scope). A record-type-only pass can be
 * newer than the coverage run, so the older "last run" wording put "Last run failed" on the
 * badge beside a "Latest attempt: running" line on the same card — one card contradicting itself
 * during exactly the TOW-only pass this milestone exists to allow. The card now shows the
 * coverage run as the badge's run and a different, newer run only under its own label.
 */
export const STATUS_PRESENTATION: Record<SourceStatus, StatusPresentation> = {
  not_imported: {
    label: 'Not imported',
    tone: 'neutral',
    meaning: 'No records from this source have been loaded yet.',
  },
  importing: {
    label: 'Importing',
    tone: 'warning',
    meaning: 'A bounded import run is in progress; counts will keep changing.',
  },
  partial: {
    label: 'Partial',
    tone: 'warning',
    meaning: 'Only part of the requested scope was committed. Coverage has gaps.',
  },
  ready: {
    label: 'Coverage run complete',
    tone: 'good',
    meaning:
      'The source-wide coverage run finished its requested bounded scope. This is not proof of complete historical coverage.',
  },
  failed: {
    label: 'Coverage run failed',
    tone: 'critical',
    meaning:
      'The source-wide coverage run failed; a newer record-type-only run may be reported separately. Earlier committed records are retained.',
  },
  unavailable: {
    label: 'Unavailable',
    tone: 'critical',
    meaning:
      'The source could not be reached or refused access during the source-wide coverage run.',
  },
};

export function statusPresentation(status: string): StatusPresentation {
  return (
    STATUS_PRESENTATION[status as SourceStatus] ?? {
      label: status,
      tone: 'neutral',
      meaning: 'Status reported by the API.',
    }
  );
}

/** Sources that cannot be presented as complete coverage. */
export function incompleteSources(sources: MetaSource[]): MetaSource[] {
  return sources.filter((source) => source.status !== 'ready');
}

/**
 * The always-visible coverage sentence.
 *
 * A run still in flight is deliberately kept separate from a partial one. "Partial" means a
 * run stopped short of its scope, so applying that word to a live traversal reads as a
 * finished, gappy import rather than a total that is still climbing — and a reader comparing
 * type counts mid-traversal then has no way to know the smaller ones are simply not loaded yet.
 *
 * The backfill clause is computed from meta's own `backfill` block rather than from the
 * status buckets above, so it survives a chunk that ended failed and a stale heartbeat. Those
 * are the moments the sentence matters most: the status flips, the counts do not, and without
 * it the page silently stops explaining why the tow types are so far apart.
 */
export function coverageDetail(sources: MetaSource[]): string {
  const incomplete = incompleteSources(sources);
  const parts: string[] = [];

  if (incomplete.length === 0) {
    parts.push(
      'Each source finished its last requested scope; that is not proof of complete history.',
    );
  } else {
    const importing = incomplete.filter((source) => source.status === 'importing');
    const rest = incomplete.filter((source) => source.status !== 'importing');

    if (importing.length > 0) {
      parts.push(
        `Still importing: ${importing
          .map((source) => source.name)
          .join('; ')} — these totals are still rising and per-type counts are provisional.`,
      );
    }
    if (rest.length > 0) {
      parts.push(
        `Partial import: ${rest
          .map(
            (source) => `${source.name} — ${statusPresentation(source.status).label.toLowerCase()}`,
          )
          .join('; ')}.`,
      );
    }
  }

  const backfill = backfillDetail(sources);
  if (backfill) parts.push(backfill);
  return parts.join(' ');
}

export function sumUndated(sources: MetaSource[]): number {
  return sources.reduce((total, source) => total + (source.undated || 0), 0);
}

/** Display names for source ids; events carry the id only. */
export function sourceNameMap(sources: MetaSource[]): Record<string, string> {
  const names: Record<string, string> = {};
  for (const source of sources) names[source.id] = source.name;
  return names;
}

export function sourceName(id: string, names: Record<string, string>): string {
  return names[id] ?? id;
}

export function sumStale(sources: MetaSource[]): number {
  return sources.reduce((total, source) => total + (source.staleCount || 0), 0);
}

export interface SourceCoverageItem {
  id: string;
  name: string;
  status: SourceStatus;
  statusLabel: string;
  statusTone: StatusPresentation['tone'];
  /** Compact inline summary for the visible whole-database strip. */
  shortTag: string;
  /** Source-specific loaded date span and undated count from metadata. */
  loadedThrough: string;
  /** Coverage run status, last completed run timestamp/scope, and backfill state. */
  completion: string;
  /** Whole-database mapped/unmapped and stored counts for this source. */
  unmapped: string;
  /** Observation expiry (TTL + stale count) or no-TTL caveat. */
  observationExpiry: string;
}

/**
 * Derive source-specific whole-database coverage facts from a `/api/meta` source entry.
 *
 * Counts and dates here describe the entire stored source in the database, never the
 * active filter selection. Crime rows have no operational freshness TTL, so `staleCount`
 * being zero says nothing about whether recent weeks are loaded; Find My Car observations
 * record collector sightings and never establish whether a vehicle is currently missing or
 * held.
 */
export function describeSourceCoverage(source: MetaSource): SourceCoverageItem {
  const pres = statusPresentation(source.status);
  const { from, to } = source.loadedDateRange ?? { from: null, to: null };
  const undatedCount = source.undated || 0;
  const undatedClause =
    undatedCount > 0 ? `, ${formatCount(undatedCount)} without an event date` : '';

  let loadedThrough: string;
  let shortDate: string;
  if (to) {
    loadedThrough = `Loaded through ${formatEventDate(to)} (${formatDateRange(from, to)}${undatedClause})`;
    shortDate = `through ${formatEventDate(to)}`;
  } else if (from) {
    loadedThrough = `Loaded ${formatDateRange(from, null)}${undatedClause}`;
    shortDate = formatDateRange(from, null);
  } else {
    loadedThrough = `No dated records loaded${undatedClause}`;
    shortDate = 'no dated records';
  }

  const completedScope = runScopeLabel(source.lastCompletedRun);
  const completedClause = source.lastCompletedAt
    ? `last completed run ${formatUtcTimestamp(source.lastCompletedAt)}${
        completedScope ? ` (${completedScope})` : ''
      }`
    : 'no completed run recorded';
  const backfillNote = backfillRunNote(source);
  const completion = `${pres.label} · ${completedClause}${backfillNote ? ` · ${backfillNote}` : ''}`;

  const rawDiff =
    source.count !== source.analyticsCount
      ? `, ${formatCount(source.count)} stored raw`
      : '';
  const unmapped = `${formatCount(source.unmapped)} unmapped of ${formatCount(
    source.analyticsCount,
  )} in analytics (${formatCount(source.mapped)} mapped${rawDiff})`;

  const ttlSeconds = source.freshnessTtlSeconds;
  const staleCount = source.staleCount || 0;
  const observationExpiry =
    ttlSeconds !== null && ttlSeconds !== undefined && ttlSeconds > 0
      ? `${formatCount(staleCount)} expired observations (TTL ${Math.round(
          ttlSeconds / 3600,
        )} h); a Find My Car observation records when the collector saw the row and never establishes current missing or held status`
      : `No freshness TTL (${formatCount(
          staleCount,
        )} stale; a crime stale count of zero does not mean current coverage)`;

  const shortTag = `${source.name}: ${pres.label.toLowerCase()}, ${shortDate}, ${formatCount(
    source.unmapped,
  )} unmapped`;

  return {
    id: source.id,
    name: source.name,
    status: source.status,
    statusLabel: pres.label,
    statusTone: pres.tone,
    shortTag,
    loadedThrough,
    completion,
    unmapped,
    observationExpiry,
  };
}

export function summarizeSourcesCoverage(
  sources: readonly MetaSource[],
): SourceCoverageItem[] {
  return sources.map(describeSourceCoverage);
}
