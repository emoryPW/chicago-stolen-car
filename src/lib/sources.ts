import type {
  MetaSource,
  SourceCount,
  SourceFilterSelection,
  SourceStatus,
} from '../types/api';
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

function sourceIncludedInSelection(
  sourceId: string,
  selection: SourceFilterSelection | readonly string[] | string | null | undefined,
): boolean {
  if (selection === null || selection === undefined) return true;
  if (typeof selection === 'string') return selection === sourceId;
  if (Array.isArray(selection)) return selection.includes(sourceId);
  const obj = selection as SourceFilterSelection;
  if (obj.sources !== undefined && obj.sources !== null) return obj.sources.includes(sourceId);
  if (obj.source) return obj.source === sourceId;
  return true;
}

export function sumUndated(
  sources: readonly MetaSource[],
  selection?: SourceFilterSelection | readonly string[] | string | null,
): number {
  return sources.reduce(
    (total, source) =>
      sourceIncludedInSelection(source.id, selection) ? total + (source.undated || 0) : total,
    0,
  );
}

/** Display names for source ids; events carry the id only. */
export function sourceNameMap(sources: readonly MetaSource[]): Record<string, string> {
  const names: Record<string, string> = {};
  for (const source of sources) names[source.id] = source.name;
  return names;
}

export function sourceName(id: string, names: Record<string, string>): string {
  return names[id] ?? id;
}

export function sumStale(sources: readonly MetaSource[]): number {
  return sources.reduce((total, source) => total + (source.staleCount || 0), 0);
}

export interface SourceCatalogEntry {
  source: MetaSource;
  /**
   * Marginal facet count from `/api/summary.bySource` (applies every filter except source
   * selection), or null when no summary is loaded.
   */
  selectedCount: number | null;
}

export function mergeSourceCatalog(
  metaSources: readonly MetaSource[] | null | undefined,
  summaryBySource: readonly SourceCount[] | null | undefined,
): SourceCatalogEntry[] {
  const summaryLoaded = Array.isArray(summaryBySource);
  const byId = new Map<string, number>();
  for (const row of summaryBySource ?? []) byId.set(row.id, row.count);
  return (metaSources ?? []).map((source) => ({
    source,
    selectedCount: byId.has(source.id) ? (byId.get(source.id) as number) : summaryLoaded ? 0 : null,
  }));
}

export function shortSourceLabel(source: { id: string; name: string }): string {
  if (source.id === 'chicago-crimes') return 'Crime reports';
  if (source.id === 'cpd-find-my-car') return 'Find My Car';
  return source.name;
}

export interface SourceCoverageItem {
  id: string;
  name: string;
  shortName: string;
  shortDate: string;
  status: SourceStatus;
  statusLabel: string;
  statusTone: StatusPresentation['tone'];
  /** Compact inline summary for the visible whole-database strip. */
  shortTag: string;
  /** Source-specific loaded date span and undated count from metadata. */
  loadedThrough: string;
  /** Coverage run status, last completed run timestamp/scope, and backfill state. */
  completion: string;
  /** Whole-database mapped/unmapped paired with raw stored count, plus analytics contribution. */
  unmapped: string;
  /** Observation expiry (TTL + stale count) or no-TTL caveat. */
  observationExpiry: string;
}

/**
 * Derive source-specific whole-database coverage facts from a `/api/meta` source entry.
 *
 * Raw metadata mapping counts (`source.mapped`, `source.unmapped`) are paired with
 * `source.count` (stored raw records), while `source.analyticsCount` is reported
 * separately as the post-suppression analytics contribution.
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

  const analyticsClause =
    source.analyticsCount !== source.count
      ? `; ${formatCount(source.analyticsCount)} in analytics after suppression`
      : `; ${formatCount(source.analyticsCount)} in analytics`;
  const unmapped = `${formatCount(source.unmapped)} unmapped of ${formatCount(
    source.count,
  )} stored records (${formatCount(source.mapped)} mapped${analyticsClause})`;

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
    shortName: shortSourceLabel(source),
    shortDate,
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
