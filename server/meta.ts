import type { DatabaseSync } from 'node:sqlite';
import { all, get, num, str, type Row } from './db';
import type { Config } from './config';
import {
  CPD_SOURCE_ID,
  CRIME_SOURCE_ID,
  KNOWN_TYPES,
  WARNINGS,
  cpdBackfillWarning,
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
import { isValidDate, type Filters, type View } from './validate';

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
 * Sanitized projection of one ledger row: no query URLs, cursors or private filters.
 * `reason` passes through a short-code allowlist, so stored free text can never surface.
 * A `running` run whose heartbeat has gone quiet is reported as an interrupted partial run
 * rather than leaving a source permanently "importing".
 */
function publicRun(row: Row, config: Config, now: Date): PublicRun {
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

/**
 * One ledger row: the sanitized projection that may travel, plus the two classifying values
 * read out of the private replay material. The replay material itself stops here — nothing
 * below this line ever puts a signature or a raw cursor into a response.
 */
interface LedgerEntry {
  run: PublicRun;
  /** `record_type` from the stored signature. '' is the broad traversal, and every crimes run. */
  scope: string;
  /** 'ASC' | 'DESC' as the collector normalizes them; null when the signature carries no order. */
  sortdir: string | null;
  frontierDate: string | null;
}

/**
 * Private JSON is read defensively: an unreadable signature or cursor must never take
 * /api/meta down. An unparseable signature reads as the broad scope, an unparseable cursor
 * as no frontier — both are the conservative answer, since they understate coverage.
 */
function jsonObject(text: string | null): Record<string, unknown> | null {
  if (!text) return null;
  try {
    const parsed: unknown = JSON.parse(text);
    if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) return null;
    return parsed as Record<string, unknown>;
  } catch {
    return null;
  }
}

function ledgerEntry(row: Row, config: Config, now: Date): LedgerEntry {
  const signature = jsonObject(str(row.query_signature));
  const scope = typeof signature?.record_type === 'string' ? signature.record_type : '';
  const rawDir = signature?.sortdir;
  const sortdir = typeof rawDir === 'string' ? rawDir.trim().toUpperCase() : null;

  // Only a strictly valid calendar date is published: a cursor holding '2026-02-30', a
  // number or a date with trailing text is treated as no frontier at all.
  const frontier = jsonObject(str(row.cursor))?.frontier_date;
  const frontierDate =
    typeof frontier === 'string' && isValidDate(frontier) ? frontier : null;

  return { run: publicRun(row, config, now), scope, sortdir, frontierDate };
}

/** Every run of a source, newest first, so the first entry of a scope is that scope's latest. */
function runLedger(db: DatabaseSync, sourceId: string, config: Config, now: Date): LedgerEntry[] {
  return all(
    db,
    `SELECT id, status, started_at, heartbeat_at, finished_at, requested_from, requested_to,
            page_budget, pages_committed, rows_seen, reason, query_signature, cursor
       FROM import_runs
      WHERE source_id = ?
      ORDER BY started_at DESC, rowid DESC`,
    [sourceId],
  ).map((row) => ledgerEntry(row, config, now));
}

export function latestRun(db: DatabaseSync, sourceId: string, config: Config, now: Date): PublicRun | null {
  return runLedger(db, sourceId, config, now)[0]?.run ?? null;
}

export type SourceStatus = 'not_imported' | 'importing' | 'partial' | 'ready' | 'failed' | 'unavailable';

export type BackfillOrder = 'oldest_first' | 'newest_first';

export interface SourceBackfill {
  /** True only while an unfinished oldest-first pass leaves later records uncollected. */
  inProgress: boolean;
  order: BackfillOrder | null;
  /** Oldest-first: the newest date the traversal has committed. Newest-first: the oldest. */
  frontierDate: string | null;
  /** Record types a separate scoped traversal has covered over every date, not every row. */
  coveredTypes: string[];
}

/** Scope codes are published, so they pass a short-code allowlist like every other code. */
const COVERED_TYPE_PATTERN = /^[A-Z]{2,12}$/;

/** After the stale-heartbeat conversion, these are the statuses that leave work undone. */
const UNFINISHED_STATUSES: ReadonlySet<RunStatus> = new Set<RunStatus>([
  'running',
  'partial',
  'failed',
]);

/**
 * The COVERAGE RUN is the source's latest broad-scope run — the traversal with no
 * `record_type` in its signature, which is the one whose progress describes the source as a
 * whole. A type-scoped pass covers a narrower population, so it must never be the run that
 * decides the source's status: a finished TOW-only traversal would otherwise flip Find My Car
 * to `ready` while the blank historical backfill is still years behind. Sources that have only
 * ever run scoped passes fall back to their latest run, which is better than no status at all.
 */
function coverageEntry(entries: LedgerEntry[]): LedgerEntry | null {
  return entries.find((entry) => entry.scope === '') ?? entries[0] ?? null;
}

/** Latest run per scope, newest first, so a later partial retry retracts an earlier claim. */
function coveredTypes(entries: LedgerEntry[]): string[] {
  const covered: string[] = [];
  const seen = new Set<string>();
  for (const entry of entries) {
    if (entry.scope === '' || seen.has(entry.scope)) continue;
    seen.add(entry.scope);
    if (!COVERED_TYPE_PATTERN.test(entry.scope)) continue;
    if (entry.run.status === 'complete' && entry.run.reason === 'traversal_complete') {
      covered.push(entry.scope);
    }
  }
  return covered.sort();
}

function backfillFor(entries: LedgerEntry[]): SourceBackfill {
  const coverage = coverageEntry(entries);
  const order: BackfillOrder | null =
    coverage?.sortdir === 'ASC' ? 'oldest_first' : coverage?.sortdir === 'DESC' ? 'newest_first' : null;
  const unfinished = coverage !== null && UNFINISHED_STATUSES.has(coverage.run.status);

  return {
    // A descending sample collects the recent end first and makes no claim about the old
    // end, so it is not an in-progress backfill in this sense; nor is a finished one.
    inProgress: order === 'oldest_first' && unfinished,
    order,
    frontierDate: order === null ? null : (coverage?.frontierDate ?? null),
    coveredTypes: coveredTypes(entries),
  };
}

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
  /** Latest run of any scope, which is not necessarily the run `status` is derived from. */
  latestRun: PublicRun | null;
  backfill: SourceBackfill;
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

  const entries = runLedger(db, source.id, config, now);
  const run = entries[0]?.run ?? null;
  const coverage = coverageEntry(entries);

  return {
    id: source.id,
    name: source.name,
    url: source.url,
    // Status follows the coverage run, not the latest run: see coverageEntry.
    status: statusFor(coverage?.run ?? null, rawTotals.total),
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
    backfill: backfillFor(entries),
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
      // Keyed on the backfill itself, not on `importing`: a chunk that ended failed, or a
      // heartbeat that went stale between chunks, does not mean the later records arrived.
      if (meta.backfill.inProgress) {
        warnings.push(cpdBackfillWarning(meta.backfill.frontierDate, meta.backfill.coveredTypes));
      }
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
