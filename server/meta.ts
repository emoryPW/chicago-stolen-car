import type { DatabaseSync } from 'node:sqlite';
import { all, get, num, str } from './db';
import type { Config } from './config';
import {
  CPD_SOURCE_ID,
  CRIME_SOURCE_ID,
  KNOWN_TYPES,
  WARNINGS,
  describeType,
  importingCoverageWarning,
  partialCoverageWarning,
  publicRunReason,
  staleObservationWarning,
} from './catalog';
import {
  buildWhere,
  byType,
  counting,
  dateBounds,
  totals,
  type SerializeContext,
} from './query';
import type { Filters, View } from './validate';

export interface SourceRow {
  id: string;
  name: string;
  url: string | null;
  coverage: string;
  freshnessTtlSeconds: number | null;
}

export function listSources(db: DatabaseSync, config: Config): SourceRow[] {
  return all(
    db,
    'SELECT id, name, url, coverage, freshness_ttl_seconds AS ttl FROM sources ORDER BY id',
  ).map((row) => {
    const id = String(row.id);
    let ttl = row.ttl === null || row.ttl === undefined ? null : num(row.ttl);
    // Documented environment override, evaluated at read time.
    if (id === CPD_SOURCE_ID && config.cpdFreshnessTtlSeconds !== null) {
      ttl = config.cpdFreshnessTtlSeconds;
    }
    return {
      id,
      name: String(row.name),
      url: str(row.url),
      coverage: String(row.coverage ?? ''),
      freshnessTtlSeconds: ttl,
    };
  });
}

export function serializeContext(sources: SourceRow[], now: Date = new Date()): SerializeContext {
  return {
    ttlBySource: new Map(sources.map((source) => [source.id, source.freshnessTtlSeconds])),
    nowMs: now.getTime(),
  };
}

export type RunStatus = 'running' | 'partial' | 'complete' | 'failed' | 'unavailable';

export interface PublicRun {
  id: string;
  status: RunStatus;
  startedAt: string | null;
  finishedAt: string | null;
  requestedDateRange: { from: string | null; to: string | null };
  pageBudget: number | null;
  pagesCommitted: number;
  rowsSeen: number;
  reason: string | null;
}

function utc(value: string | null): string | null {
  if (!value) return null;
  return value.endsWith('Z') ? value : `${value}Z`;
}

/**
 * Sanitized projection of the run ledger: no query URLs, cursors or private filters.
 * `reason` passes through a short-code allowlist, so stored free text can never surface.
 * A `running` run whose heartbeat has gone quiet is reported as an interrupted partial run
 * rather than leaving a source permanently "importing".
 */
export function latestRun(db: DatabaseSync, sourceId: string, config: Config, now: Date): PublicRun | null {
  const row = get(
    db,
    `SELECT id, status, started_at, heartbeat_at, finished_at, requested_from, requested_to,
            page_budget, pages_committed, rows_seen, reason
       FROM import_runs
      WHERE source_id = ?
      ORDER BY started_at DESC, rowid DESC
      LIMIT 1`,
    [sourceId],
  );
  if (!row) return null;

  let status = String(row.status) as RunStatus;
  let reason = publicRunReason(str(row.reason));
  if (status === 'running') {
    const beat = Date.parse(utc(str(row.heartbeat_at)) ?? '');
    if (!Number.isFinite(beat) || now.getTime() - beat > config.runStaleSeconds * 1000) {
      status = 'partial';
      reason = 'interrupted';
    }
  }

  return {
    id: String(row.id),
    status,
    startedAt: utc(str(row.started_at)),
    finishedAt: utc(str(row.finished_at)),
    requestedDateRange: { from: str(row.requested_from), to: str(row.requested_to) },
    pageBudget: row.page_budget === null || row.page_budget === undefined ? null : num(row.page_budget),
    pagesCommitted: num(row.pages_committed),
    rowsSeen: num(row.rows_seen),
    reason,
  };
}

export type SourceStatus = 'not_imported' | 'importing' | 'partial' | 'ready' | 'failed' | 'unavailable';

export interface SourceMeta {
  id: string;
  name: string;
  url: string | null;
  status: SourceStatus;
  count: number;
  analyticsCount: number;
  lastUpdated: string | null;
  lastCompletedAt: string | null;
  loadedDateRange: { from: string | null; to: string | null };
  undated: number;
  mapped: number;
  unmapped: number;
  coverage: string;
  freshnessTtlSeconds: number | null;
  staleCount: number;
  latestRun: PublicRun | null;
}

function sourceFilters(sourceId: string): Filters {
  return { types: null, from: null, to: null, q: null, source: sourceId, view: 'analytics' };
}

function statusFor(run: PublicRun | null, rawCount: number): SourceStatus {
  if (!run) return rawCount > 0 ? 'partial' : 'not_imported';
  switch (run.status) {
    case 'running':
      return 'importing';
    case 'complete':
      return 'ready';
    case 'failed':
      return 'failed';
    case 'unavailable':
      return 'unavailable';
    default:
      return 'partial';
  }
}

export function sourceMeta(db: DatabaseSync, source: SourceRow, config: Config, now: Date): SourceMeta {
  const filters = sourceFilters(source.id);
  const raw = buildWhere(filters, 'records');
  const analytics = buildWhere(filters, 'analytics');
  const rawTotals = totals(db, raw);
  const analyticsCount = totals(db, analytics).total;

  const lastUpdated = str(
    get(db, 'SELECT MAX(last_seen_at) AS v FROM events WHERE source_id = ?', [source.id])?.v,
  );
  const lastCompletedAt = str(
    get(
      db,
      "SELECT MAX(finished_at) AS v FROM import_runs WHERE source_id = ? AND status = 'complete'",
      [source.id],
    )?.v,
  );

  let staleCount = 0;
  if (source.freshnessTtlSeconds !== null) {
    const cutoff = new Date(now.getTime() - source.freshnessTtlSeconds * 1000)
      .toISOString()
      .replace(/\.\d{3}Z$/, 'Z');
    staleCount = num(
      get(db, 'SELECT COUNT(*) AS c FROM events WHERE source_id = ? AND last_seen_at < ?', [
        source.id,
        cutoff,
      ])?.c,
    );
  }

  const run = latestRun(db, source.id, config, now);

  return {
    id: source.id,
    name: source.name,
    url: source.url,
    status: statusFor(run, rawTotals.total),
    count: rawTotals.total,
    analyticsCount,
    lastUpdated: utc(lastUpdated),
    lastCompletedAt: utc(lastCompletedAt),
    loadedDateRange: dateBounds(db, raw),
    undated: rawTotals.undated,
    mapped: rawTotals.mapped,
    unmapped: rawTotals.unmapped,
    coverage: source.coverage,
    freshnessTtlSeconds: source.freshnessTtlSeconds,
    staleCount,
    latestRun: run,
  };
}

/**
 * Warnings are attached to every response, including empty ones, so an empty result is never
 * mistaken for verified absence.
 */
export function buildWarnings(
  db: DatabaseSync,
  filters: Filters,
  view: View,
  config: Config,
  now: Date,
): string[] {
  const warnings: string[] = [WARNINGS.recordsNotIncidents, WARNINGS.residualOverlap];
  if (view === 'records') warnings.push(WARNINGS.recordsViewRetainsMatches);
  warnings.push(WARNINGS.approximateGeography);

  const sources = listSources(db, config).filter(
    (source) => filters.source === null || source.id === filters.source,
  );
  for (const source of sources) {
    const meta = sourceMeta(db, source, config, now);
    if (meta.count === 0 && meta.status === 'not_imported') continue;
    if (source.id === CRIME_SOURCE_ID) warnings.push(WARNINGS.crimeLag);
    if (source.id === CPD_SOURCE_ID) {
      warnings.push(WARNINGS.cpdOffsetPagination, WARNINGS.cpdStatusUnknown);
      if (meta.undated > 0) warnings.push(WARNINGS.cpdUndated);
      if (meta.status === 'importing') warnings.push(WARNINGS.cpdBackfillInProgress);
      if (meta.staleCount > 0) warnings.push(staleObservationWarning(source.name, meta.staleCount));
    }
    if (meta.status === 'partial' || meta.status === 'failed' || meta.status === 'unavailable') {
      warnings.push(partialCoverageWarning(source.name));
    }
    // A run still in flight is not partial coverage — it is coverage that is still moving, and
    // counts read mid-traversal are not proportionate to the finished archive.
    if (meta.status === 'importing') {
      warnings.push(importingCoverageWarning(source.name));
    }
  }
  return Array.from(new Set(warnings));
}

export interface MetaResponse {
  total: number;
  dateRange: { from: string | null; to: string | null };
  lastUpdated: string | null;
  counting: ReturnType<typeof counting>;
  types: Array<{ code: string; label: string; description: string; confidence: string; count: number }>;
  sources: SourceMeta[];
  warnings: string[];
}

export function buildMeta(db: DatabaseSync, config: Config, now: Date = new Date()): MetaResponse {
  const unfiltered: Filters = { types: null, from: null, to: null, q: null, source: null, view: 'analytics' };
  const where = buildWhere(unfiltered, 'analytics');
  const overall = totals(db, where);

  const counts = new Map(byType(db, where, null).map((entry) => [entry.code, entry.count]));
  const codes = new Set<string>([...KNOWN_TYPES.map((type) => type.code), ...counts.keys()]);
  const types = Array.from(codes)
    .sort()
    .map((code) => ({ ...describeType(code), count: counts.get(code) ?? 0 }));

  const sources = listSources(db, config).map((source) => sourceMeta(db, source, config, now));
  const lastUpdated = sources
    .map((source) => source.lastUpdated)
    .filter((value): value is string => value !== null)
    .sort()
    .pop() ?? null;

  return {
    total: overall.total,
    dateRange: dateBounds(db, where),
    lastUpdated,
    counting: counting(db, unfiltered, 'analytics'),
    types,
    sources,
    warnings: buildWarnings(db, unfiltered, 'analytics', config, now),
  };
}
