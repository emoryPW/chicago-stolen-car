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
  unreadablePagesWarning,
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
  /** How many pages this run could not read, and the dates they sat near. Never their numbers. */
  unreadable: UnreadablePages;
}

/**
 * The aggregate read of the private unreadable-page record. The page numbers in that record
 * stop at the parse: only the count and the frontier dates recorded beside them travel any
 * further, because a page number is a cursor value and cursor values are not published.
 */
interface UnreadablePages {
  count: number;
  nearDates: string[];
}

const NO_UNREADABLE_PAGES: UnreadablePages = { count: 0, nearDates: [] };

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

/**
 * The two private records of a page the source would not render, read together because they
 * are the same loss to a reader.
 *
 * `skipped_pages` is a list of `{page, after_date, at}` the collector appends to when it
 * abandons a forward page. `replay_unreadable` counts the times the page the collector
 * re-fetched at a resume answered 500 on every attempt and the run went on past it. That
 * second one is a loss too, and review nearly let it pass as free: a page that answers 500
 * can never have been the page that was committed, so an unreadable replay means the record
 * the source cannot render has shifted onto it since — that record, and whatever moved with
 * it, was never read (2026-09-24).
 *
 * Both are read as defensively as the frontier date: anything that is not a list of objects
 * carrying a real page number, or a positive whole count, contributes nothing, and an
 * `after_date` that is not a strictly valid calendar date is dropped while the skip itself
 * still counts — a page is missing whether or not its date is legible. Understating a loss
 * would be the wrong failure here, but inventing one is worse.
 */
function unreadablePages(cursor: Record<string, unknown> | null): UnreadablePages {
  let count = 0;
  const dates = new Set<string>();

  const raw = cursor?.skipped_pages;
  if (Array.isArray(raw)) {
    for (const item of raw) {
      if (item === null || typeof item !== 'object' || Array.isArray(item)) continue;
      const entry = item as Record<string, unknown>;
      if (typeof entry.page !== 'number' || !Number.isInteger(entry.page) || entry.page < 1) continue;
      count += 1;
      const after = entry.after_date;
      if (typeof after === 'string' && isValidDate(after)) dates.add(after);
    }
  }

  // An unreadable replay records no date of its own; it still cost up to a page of records.
  const replays = cursor?.replay_unreadable;
  if (typeof replays === 'number' && Number.isInteger(replays) && replays > 0) count += replays;

  if (count === 0) return NO_UNREADABLE_PAGES;
  return { count, nearDates: Array.from(dates).sort() };
}

function ledgerEntry(row: Row, config: Config, now: Date): LedgerEntry {
  const signature = jsonObject(str(row.query_signature));
  const scope = typeof signature?.record_type === 'string' ? signature.record_type : '';
  const rawDir = signature?.sortdir;
  const sortdir = typeof rawDir === 'string' ? rawDir.trim().toUpperCase() : null;

  const cursor = jsonObject(str(row.cursor));
  // Only a strictly valid calendar date is published: a cursor holding '2026-02-30', a
  // number or a date with trailing text is treated as no frontier at all.
  const frontier = cursor?.frontier_date;
  const frontierDate =
    typeof frontier === 'string' && isValidDate(frontier) ? frontier : null;

  return {
    run: publicRun(row, config, now),
    scope,
    sortdir,
    frontierDate,
    unreadable: unreadablePages(cursor),
  };
}

/**
 * A targeted recheck (`ingestion recheck`) re-reads a handful of dates the blank traversal
 * lost to the source's 30-minute listing rebuild. Its signature is deliberately the blank
 * ascending one plus `mode: "recheck"`, because it reads the very same listing — which means
 * that without this predicate it would read as a broad-scope run and, being the newest,
 * become the coverage run. Six rechecked dates would then decide the source's status, its
 * backfill order and its frontier date, and a complete recheck would report the years-long
 * historical traversal as finished. A recheck covers dates, not the source, so it is left out
 * of the ledger entirely: never the coverage run, never `latestRun`, never a covered type,
 * never a standing loss, never `lastCompletedAt`.
 *
 * Read as defensively as everything else here: an unparseable signature is not a recheck, so
 * it goes on reading as the broad scope, which understates coverage rather than overstating
 * it.
 */
function isRecheck(signature: Record<string, unknown> | null): boolean {
  return signature?.mode === 'recheck';
}

/** Every collection run of a source, newest first: the first entry of a scope is its latest. */
function runLedger(db: DatabaseSync, sourceId: string, config: Config, now: Date): LedgerEntry[] {
  return all(
    db,
    `SELECT id, status, started_at, heartbeat_at, finished_at, requested_from, requested_to,
            page_budget, pages_committed, rows_seen, reason, query_signature, cursor
       FROM import_runs
      WHERE source_id = ?
      ORDER BY started_at DESC, rowid DESC`,
    [sourceId],
  )
    // Filtered in JS, not in SQL: json_extract raises on a malformed document, and a stored
    // signature that will not parse must never take /api/meta down.
    .filter((row) => !isRecheck(jsonObject(str(row.query_signature))))
    .map((row) => ledgerEntry(row, config, now));
}

/**
 * The newest finish among the runs that collected the source. Read off the ledger rather than
 * from a `MAX(finished_at)` over `import_runs`, so that a recheck run is excluded here for the
 * same reason it is excluded everywhere else, and so that only one query decides what a run is.
 */
function lastCompleted(entries: LedgerEntry[]): string | null {
  return (
    entries
      .filter((entry) => entry.run.status === 'complete')
      .map((entry) => entry.run.finishedAt)
      .filter((value): value is string => value !== null)
      .sort()
      .pop() ?? null
  );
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

/**
 * One entry per scope: the latest run of each, since `entries` arrives newest first. This is
 * what a *claim* about a scope rests on — a later partial retry retracts an earlier
 * completion claim, because the latest attempt is the one that describes the scope now.
 *
 * It is not what a *loss* rests on; see `standingTraversals`.
 */
function latestPerScope(entries: LedgerEntry[]): LedgerEntry[] {
  const seen = new Set<string>();
  return entries.filter((entry) => {
    if (seen.has(entry.scope)) return false;
    seen.add(entry.scope);
    return true;
  });
}

/** Latest run per scope, newest first, so a later partial retry retracts an earlier claim. */
function coveredTypes(entries: LedgerEntry[]): string[] {
  return latestPerScope(entries)
    .filter(
      (entry) =>
        entry.scope !== '' &&
        COVERED_TYPE_PATTERN.test(entry.scope) &&
        entry.run.status === 'complete' &&
        entry.run.reason === 'traversal_complete',
    )
    .map((entry) => entry.scope)
    .sort();
}

/**
 * The runs whose losses still stand, per scope: the scope's latest run, and the last run of
 * it that finished a traversal.
 *
 * The latest run alone is not enough, which review caught before this shipped (2026-09-24). A
 * finished pass that skipped a page leaves a hole that is still in the database afterwards,
 * and a later one-page sample of the same scope — `--refresh --max-pages 1`, the run an
 * operator makes to check a filter, as on 2026-09-20 — neither fills that hole nor knows
 * about it. Taking only the latest run let such a sample erase the disclosure while the
 * records were still missing. A scope genuinely traversed again clears it as it should: that
 * later pass is both the latest run and the latest finished one, so only its own skips count.
 */
function standingTraversals(entries: LedgerEntry[]): LedgerEntry[] {
  const standing = new Set<LedgerEntry>(latestPerScope(entries));
  const finished = new Set<string>();
  for (const entry of entries) {
    if (finished.has(entry.scope)) continue;
    if (entry.run.status !== 'complete' || entry.run.reason !== 'traversal_complete') continue;
    finished.add(entry.scope);
    standing.add(entry);
  }
  return Array.from(standing);
}

/**
 * Every page the source refused to render across the traversals that still stand, summed over
 * scopes: the broad backfill and a type-scoped pass are separate collections, and a page
 * missing from either is missing from what the site holds. Aggregate only — a count and the
 * dates the losses sat near, never which pages or which run.
 */
function unreadablePagesAcrossScopes(entries: LedgerEntry[]): UnreadablePages {
  let count = 0;
  const dates = new Set<string>();
  for (const entry of standingTraversals(entries)) {
    count += entry.unreadable.count;
    for (const date of entry.unreadable.nearDates) dates.add(date);
  }
  if (count === 0) return NO_UNREADABLE_PAGES;
  return { count, nearDates: Array.from(dates).sort() };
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
    // Already in UTC form: the ledger applies `utc` to every timestamp it publishes.
    lastCompletedAt: lastCompleted(entries),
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
      // Pages the source answered with HTTP 500 and the collector could not read. This is a
      // hole in the data, so it is disclosed whatever the run's status — including after the
      // traversal completes, when nothing else on the page would still say so. It stays out
      // of `SourceMeta`: the public shape gains no field, only this sentence.
      const unreadable = unreadablePagesAcrossScopes(runLedger(db, source.id, config, now));
      if (unreadable.count > 0) {
        warnings.push(unreadablePagesWarning(unreadable.count, unreadable.nearDates));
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
