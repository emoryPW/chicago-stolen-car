import type { DatabaseSync } from 'node:sqlite';
import { activeCache, all, get, getFresh, num, str, type Row } from './db';
import type { Config } from './config';
import {
  CPD_SOURCE_ID,
  CRIME_SOURCE_ID,
  KNOWN_TYPES,
  WARNINGS,
  cpdBackfillWarning,
  crimeLagWarning,
  describeType,
  importingCoverageWarning,
  partialCoverageWarning,
  publicRunReason,
  rereadDatesWarning,
  staleObservationWarning,
  unreadablePagesWarning,
  type BackfillStage,
} from './catalog';
import {
  buildWhere,
  byType,
  counting,
  dateBounds,
  totals,
  type SerializeContext,
} from './query';
import { isValidDate, selectedSourceIds, type Filters, type View } from './validate';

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

/** 'broad' searched every record type, as the historical traversal and every crimes run do. */
export type RunScope = 'broad' | 'typed';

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
  /** The run's scope; an unparseable signature reads as broad, as everywhere else. */
  scope: RunScope;
  /** The one record type a typed run searched, when it is a safe short code; otherwise null. */
  recordType: string | null;
  /** The run's own order, in `backfill.order`'s vocabulary; null when its signature has none. */
  order: BackfillOrder | null;
}

/** What a run's private signature says about the population it read, already parsed. */
interface RunShape {
  scope: string;
  sortdir: string | null;
}

/** One reading of a normalized sort direction, shared by every run's projection and `backfill`. */
function orderOf(sortdir: string | null): BackfillOrder | null {
  return sortdir === 'ASC' ? 'oldest_first' : sortdir === 'DESC' ? 'newest_first' : null;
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
 * Scope and order travel as a two-value scope, an allowlisted code and an order word; the
 * signature itself never does.
 */
function publicRun(row: Row, config: Config, now: Date, shape: RunShape): PublicRun {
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
    scope: shape.scope === '' ? 'broad' : 'typed',
    recordType: shape.scope !== '' && COVERED_TYPE_PATTERN.test(shape.scope) ? shape.scope : null,
    order: orderOf(shape.sortdir),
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
  /** Whether the blank ascending traversal has passed the source's dated records; null otherwise. */
  stage: BackfillStage | null;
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
 * The text with each bare `NaN`, `Infinity` and `-Infinity` token outside a string literal read
 * as `null`: the three tokens Python's json.loads accepts as numbers and JSON.parse refuses.
 * Null when there is nothing to rewrite, so a caller never parses the same text twice. One
 * linear pass with no recursion; the string state is tracked, so a token inside a string, or a
 * quote escaped inside one, is never mistaken for the real thing. Only these tokens are touched:
 * any other malformation is left for the parse to refuse, as the collector's parser would.
 * Exported only so a test can pin the rewrite itself: what it leaves alone in a string is not
 * visible in any response.
 */
export function withNonFiniteAsNull(text: string): string | null {
  if (!text.includes('NaN') && !text.includes('Infinity')) return null;
  let out = '';
  let copied = 0;
  let index = 0;
  while (index < text.length) {
    const code = text.charCodeAt(index);
    if (code === 0x22) {
      // A string literal runs to its first unescaped quote; an escape consumes the next character.
      index += 1;
      while (index < text.length) {
        const inner = text.charCodeAt(index);
        if (inner === 0x22) break;
        index += inner === 0x5c ? 2 : 1;
      }
      index += 1;
      continue;
    }
    let length = 0;
    if (code === 0x4e && text.startsWith('NaN', index)) length = 3;
    else if (code === 0x49 && text.startsWith('Infinity', index)) length = 8;
    else if (code === 0x2d && text.startsWith('-Infinity', index)) length = 9;
    if (length === 0) {
      index += 1;
      continue;
    }
    out += text.slice(copied, index) + 'null';
    index += length;
    copied = index;
  }
  return copied === 0 ? null : out + text.slice(copied);
}

/**
 * jsonObject, and for a document strict JSON refuses, the same read with its non-finite tokens as
 * null (see withNonFiniteAsNull). The collector parses both private documents with json.loads,
 * which takes those tokens, so a document it reads is one this must be able to read too; the rest
 * of this file keeps to strict JSON. Guarded like jsonObject: nothing here can throw.
 */
function collectorJsonObject(text: string | null): Record<string, unknown> | null {
  const strict = jsonObject(text);
  if (strict !== null || !text) return strict;
  try {
    const tolerant = withNonFiniteAsNull(text);
    return tolerant === null ? null : jsonObject(tolerant);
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

/**
 * Where a blank ascending traversal stands against the source's own boundary between its
 * dated records and the undated ones it lists after them, read off the last committed page.
 * `undated` is the predicate the traverse driver pauses on (`dated_boundary_reached` in
 * ingestion/traverse.py): a page that held rows and not one tow date among them, which in an
 * ascending tow-date listing can only lie past every dated record. Only the verdict leaves this
 * function; the counts are cursor values like any other. A cursor written before the counts
 * existed, or holding anything but whole numbers that fit together, answers null, as it does
 * for the driver. Change both together.
 */
function datedStage(cursor: Record<string, unknown> | null): BackfillStage | null {
  const rows = cursor?.last_page_rows;
  const dated = cursor?.last_page_dated_rows;
  if (typeof rows !== 'number' || !Number.isInteger(rows) || rows < 1) return null;
  if (typeof dated !== 'number' || !Number.isInteger(dated) || dated < 0 || dated > rows) return null;
  return dated === 0 ? 'undated' : 'dated';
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
    run: publicRun(row, config, now, { scope, sortdir }),
    scope,
    sortdir,
    frontierDate,
    // Only the blank ascending traversal has a dated end to pass: a typed pass over an undated
    // type would read as past it from its first page.
    stage: scope === '' && sortdir === 'ASC' ? datedStage(cursor) : null,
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
 * it. Its per-date verdicts travel only as the aggregate in `rereadDates`: dates, never a run.
 */
function isRecheck(signature: Record<string, unknown> | null): boolean {
  return signature?.mode === 'recheck';
}

/**
 * The cursor keys only the incremental head refresh writes: the `_CURSOR_KEYS` of
 * ingestion/cpd_incremental.py (the baseline, the algorithm frame, the saved walk state and the
 * reset marker). Their presence is read, never their values, and no value is ever published.
 */
const INCREMENTAL_CURSOR_KEYS = [
  'baseline_max_id',
  'algorithm',
  'head_anchor',
  'deep_anchor',
  'deep_next_page',
  'deep_batch_size',
  'deep_batch_done',
  'deep_batch_has_old',
  'deep_dated',
  'walk_reset',
];

/** The `sort` / `sortdir` value the incremental refresh stores because it sends neither parameter. */
const SOURCE_DEFAULT = 'SOURCE_DEFAULT';

function hasKey(object: Record<string, unknown>, key: string): boolean {
  return Object.prototype.hasOwnProperty.call(object, key);
}

/**
 * The incremental head refresh (`ingestion refresh --cpd-mode incremental`) reads the front of
 * the source's own default-ordered listing and stops at overlap with what was already held. It
 * is private maintenance exactly like a recheck: it reads a slice, not the source, so a finished
 * one must never become the coverage run, the latest run, a covered type, a standing loss or
 * `lastCompletedAt`, nor replace the historical backfill's status, order or frontier.
 *
 * It is recognised on the same evidence as the collector's `_has_incremental_evidence`, not on
 * the mode marker alone, because the marker is exactly what a damaged record loses first and the
 * collector refuses such a run as an incompatible incremental one. Any one of these is enough:
 * `mode: "incremental"`; `sort` or `sortdir` equal to the SOURCE_DEFAULT sentinel; an `algorithm`
 * key in the signature; or a key in the cursor that only this refresh writes. An intact
 * historical traversal, a crimes run or a recheck carries none of them. The two JSON documents
 * are read as defensively as everywhere else (an unreadable one contributes no evidence, and the
 * other is still consulted), and only a yes or no leaves this function. They are read the way the
 * collector reads them: a bare NaN, Infinity or -Infinity, which json.loads accepts and strict JSON
 * does not, is no reason to see no evidence (`collectorJsonObject`). That reading serves this
 * decision alone; everything a run publishes is still read from strict JSON.
 */
function isIncremental(signature: Record<string, unknown> | null, cursorText: string | null): boolean {
  if (signature) {
    if (signature.mode === 'incremental') return true;
    if (signature.sort === SOURCE_DEFAULT || signature.sortdir === SOURCE_DEFAULT) return true;
    if (hasKey(signature, 'algorithm')) return true;
  }
  const cursor = collectorJsonObject(cursorText);
  return cursor !== null && INCREMENTAL_CURSOR_KEYS.some((key) => hasKey(cursor, key));
}

/** Private maintenance runs that are left out of the coverage ledger entirely. */
function isPrivateMaintenanceRun(row: Row): boolean {
  const signatureText = str(row.query_signature);
  const signature = jsonObject(signatureText);
  // Recheck recognition stays on strict JSON, here and in rereadDates: a recheck is known by its
  // marker alone, and the two places that read it must keep agreeing.
  if (isRecheck(signature)) return true;
  return isIncremental(signature ?? collectorJsonObject(signatureText), str(row.cursor));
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
    .filter((row) => !isPrivateMaintenanceRun(row))
    .map((row) => ledgerEntry(row, config, now));
}

/**
 * The newest finish among the runs that collected the source. Read off the ledger rather than
 * from a `MAX(finished_at)` over `import_runs`, so that a recheck run is excluded here for the
 * same reason it is excluded everywhere else, and so that only one query decides what a run is.
 * The entry, not only its time, so `lastCompletedAt` can be published beside the run it names: a
 * TOW-only pass finishing last otherwise read as the whole source's last completion (coverage
 * audit, 2026-09-29). On a tie the newer-started run is kept (entries arrive newest first).
 */
function lastCompletedEntry(entries: LedgerEntry[]): LedgerEntry | null {
  let newest: LedgerEntry | null = null;
  for (const entry of entries) {
    const finished = entry.run.finishedAt;
    if (entry.run.status !== 'complete' || finished === null) continue;
    if (newest === null || finished > (newest.run.finishedAt as string)) newest = entry;
  }
  return newest;
}

/** The dates targeted re-reads attempted, and those of them no re-read has verified. */
interface RereadDates {
  attempted: number;
  open: string[];
}

/**
 * What the targeted re-reads found, in aggregate: the one thing about them that is published.
 * A re-read is never a run of the source (see isRecheck), but its per-date verdicts are the only
 * record of which tow dates a listing rebuild may have cost, so a date it tried and could not
 * verify is a possible hole like an unreadable page, and was undisclosed until the coverage
 * audit of 2026-09-29. The rule mirrors the collector's own (`verified_dates` in
 * ingestion/recheck.py): a date any re-read verified is settled, and every other date one
 * recorded stays open, whatever it recorded. It additionally ignores keys that are not strictly
 * valid calendar dates and records that are not objects, as every private record is read
 * defensively, so the published list can be a subset of what `recheck --auto` would re-read.
 *
 * Cost: one pass over this source's runs, parsing only recheck cursors, once per
 * buildWarnings call (never per source row). It is bounded by the number of re-read dates,
 * which are calendar days.
 */
function rereadDates(db: DatabaseSync, sourceId: string): RereadDates {
  const attempted = new Set<string>();
  const verified = new Set<string>();
  // A cheap superset filter (isRecheck below is the real test), so the common case parses nothing.
  const rows = all(
    db,
    "SELECT query_signature, cursor FROM import_runs WHERE source_id = ? AND query_signature LIKE '%recheck%'",
    [sourceId],
  );
  for (const row of rows) {
    if (!isRecheck(jsonObject(str(row.query_signature)))) continue;
    const dates = jsonObject(str(row.cursor))?.dates;
    if (dates === null || typeof dates !== 'object' || Array.isArray(dates)) continue;
    for (const [date, record] of Object.entries(dates as Record<string, unknown>)) {
      if (!isValidDate(date)) continue;
      if (record === null || typeof record !== 'object' || Array.isArray(record)) continue;
      attempted.add(date);
      if ((record as Record<string, unknown>).status === 'verified') verified.add(date);
    }
  }
  return {
    attempted: attempted.size,
    open: Array.from(attempted).filter((date) => !verified.has(date)).sort(),
  };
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
  /**
   * Where the coverage run stands against the source's split between dated and undated records:
   * `dated` while its last committed page still held a dated row, `undated` once one held rows
   * and none dated. Null unless the coverage run is the blank ascending traversal and its cursor
   * can answer.
   */
  stage: BackfillStage | null;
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
  const order = orderOf(coverage?.sortdir ?? null);
  const unfinished = coverage !== null && UNFINISHED_STATUSES.has(coverage.run.status);

  return {
    // A descending sample collects the recent end first and makes no claim about the old
    // end, so it is not an in-progress backfill in this sense; nor is a finished one.
    inProgress: order === 'oldest_first' && unfinished,
    order,
    frontierDate: order === null ? null : (coverage?.frontierDate ?? null),
    stage: coverage?.stage ?? null,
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
  /** The run `status` and `backfill` describe: see coverageEntry. */
  coverageRun: PublicRun | null;
  /** The run whose finish `lastCompletedAt` reports, so that time can carry its scope. */
  lastCompletedRun: PublicRun | null;
  backfill: SourceBackfill;
}

function sourceFilters(sourceId: string): Filters {
  return {
    types: null,
    from: null,
    to: null,
    q: null,
    source: sourceId,
    sources: [sourceId],
    locations: null,
    dated: 'all',
    view: 'analytics',
  };
}

/**
 * The failures the traverse driver retries as transient: both reach it as exit 5
 * (ingestion/cli.py), where a schema change is 3 and an access refusal 4.
 */
const TRANSIENT_FAILURE_REASONS: ReadonlySet<string> = new Set(['source_fault', 'request_failed']);

/**
 * A coverage run that failed on a transient fault after it had passed the source's last dated
 * record. Past that point the traversal has read past every dated record it will reach, so
 * whether the driver paused there, as it does by default, or carried on through the undated
 * remainder, the fault leaves the coverage a clean stop leaves: the undated remainder is not
 * collected, which is what `partial` says. Reported as `failed`, it put a critical "Coverage run
 * failed" badge on the blank traversal for faulting in a rebuild band on the page after the one
 * where it passed the end, on 2026-09-27 (coverage audit, 2026-09-29). `coverageRun` still
 * publishes the run's own `failed` and its reason. Everything else stays `failed`: a schema
 * change at any stage, any failure before the dated records were passed or at a position the
 * cursor cannot tell, and a reason that is not a published code.
 *
 * The downgrade has no time bound, so it can hide a long-stalled tail (a resume with
 * --continue-undated that keeps faulting reads the same). The staleness signal is
 * `coverageRun.finishedAt`, and sourceMeta states it in the coverage note.
 */
function faultedPastDatedRecords(coverage: LedgerEntry): boolean {
  const reason = coverage.run.reason;
  return (
    coverage.run.status === 'failed' &&
    coverage.stage === 'undated' &&
    reason !== null &&
    TRANSIENT_FAILURE_REASONS.has(reason)
  );
}

function statusFor(coverage: LedgerEntry | null, rawCount: number): SourceStatus {
  const run = coverage?.run ?? null;
  if (!run) return rawCount > 0 ? 'partial' : 'not_imported';
  switch (run.status) {
    case 'running':
      return 'importing';
    case 'complete':
      return 'ready';
    case 'failed':
      return coverage !== null && faultedPastDatedRecords(coverage) ? 'partial' : 'failed';
    case 'unavailable':
      return 'unavailable';
    default:
      return 'partial';
  }
}

/**
 * The source's coverage note. When a failed coverage run reads as `partial` (see
 * faultedPastDatedRecords) the note says when and how that run last ended, so the softer badge
 * cannot hide how long ago the collector stopped. Dates and published codes only.
 */
function coverageNote(coverage: string, entry: LedgerEntry | null): string {
  if (entry === null || !faultedPastDatedRecords(entry)) return coverage;
  const ended = entry.run.finishedAt === null ? 'at an unrecorded time' : entry.run.finishedAt.slice(0, 10);
  return `${coverage} The coverage run last ended ${ended}, ${entry.run.status}/${entry.run.reason}.`;
}

const STALE_COUNT_SQL = 'SELECT COUNT(*) AS c FROM events WHERE source_id = ? AND last_seen_at < ?';
const STALE_BETWEEN_SQL =
  'SELECT COUNT(*) AS c FROM events WHERE source_id = ? AND last_seen_at >= ? AND last_seen_at < ?';

/**
 * Rows of `sourceId` whose last observation is older than `cutoff`. The cutoff moves every
 * second, so it is never memoized as a statement. Within one data key the count is carried
 * from the previous cutoff and corrected by the rows between the two cutoffs (an index range
 * on idx_events_last_seen), which is exactly the full count: #(x < b) = #(x < a) + #(a <= x < b).
 */
function staleCountAt(db: DatabaseSync, sourceId: string, cutoff: string): number {
  const full = () => num(getFresh(db, STALE_COUNT_SQL, [sourceId, cutoff])?.c);
  const cache = activeCache(db);
  if (!cache) return full();
  const memo = cache.slot(`staleCount\u0000${sourceId}`, () => ({ cutoff: null as string | null, count: 0 }));
  if (memo.cutoff === null) {
    memo.count = full();
  } else if (memo.cutoff !== cutoff) {
    const forward = cutoff > memo.cutoff;
    const [lo, hi] = forward ? [memo.cutoff, cutoff] : [cutoff, memo.cutoff];
    const between = num(getFresh(db, STALE_BETWEEN_SQL, [sourceId, lo, hi])?.c);
    memo.count += forward ? between : -between;
  }
  memo.cutoff = cutoff;
  return memo.count;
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
    staleCount = staleCountAt(db, source.id, cutoff);
  }

  const entries = runLedger(db, source.id, config, now);
  const run = entries[0]?.run ?? null;
  const coverage = coverageEntry(entries);
  const completed = lastCompletedEntry(entries);

  return {
    id: source.id,
    name: source.name,
    url: source.url,
    // Status follows the coverage run, not the latest run: see coverageEntry.
    status: statusFor(coverage, rawTotals.total),
    count: rawTotals.total,
    analyticsCount,
    lastUpdated: utc(lastUpdated),
    // Already in UTC form: the ledger applies `utc` to every timestamp it publishes.
    lastCompletedAt: completed?.run.finishedAt ?? null,
    loadedDateRange: dateBounds(db, raw),
    undated: rawTotals.undated,
    mapped: rawTotals.mapped,
    unmapped: rawTotals.unmapped,
    coverage: coverageNote(source.coverage, coverage),
    freshnessTtlSeconds: source.freshnessTtlSeconds,
    staleCount,
    latestRun: run,
    coverageRun: coverage?.run ?? null,
    lastCompletedRun: completed?.run ?? null,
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

  const allSources = listSources(db, config);
  const selectedIds = new Set(selectedSourceIds(filters, allSources.map((source) => source.id)));
  const sources = allSources.filter((source) => selectedIds.has(source.id));
  for (const source of sources) {
    const meta = sourceMeta(db, source, config, now);
    if (meta.count === 0 && meta.status === 'not_imported') continue;
    if (source.id === CRIME_SOURCE_ID) {
      warnings.push(
        crimeLagWarning(
          meta.loadedDateRange.to,
          meta.lastCompletedAt === null ? null : meta.lastCompletedAt.slice(0, 10),
          meta.freshnessTtlSeconds,
        ),
      );
    }
    if (source.id === CPD_SOURCE_ID) {
      warnings.push(WARNINGS.cpdOffsetPagination, WARNINGS.cpdStatusUnknown);
      if (meta.undated > 0) warnings.push(WARNINGS.cpdUndated);
      // Keyed on the backfill itself, not on `importing`: a chunk that ended failed, or a
      // heartbeat that went stale between chunks, does not mean the later records arrived.
      if (meta.backfill.inProgress) {
        warnings.push(
          cpdBackfillWarning(
            meta.backfill.frontierDate,
            meta.backfill.coveredTypes,
            meta.backfill.stage,
            meta.loadedDateRange.to,
          ),
        );
      }
      // Pages the source answered with HTTP 500 and the collector could not read. This is a
      // hole in the data, so it is disclosed whatever the run's status — including after the
      // traversal completes, when nothing else on the page would still say so. It stays out
      // of `SourceMeta`: the public shape gains no field, only this sentence.
      const unreadable = unreadablePagesAcrossScopes(runLedger(db, source.id, config, now));
      if (unreadable.count > 0) {
        warnings.push(unreadablePagesWarning(unreadable.count, unreadable.nearDates));
      }
      // Tow dates a targeted re-read tried and has not verified: like the unreadable pages, a
      // possible hole whatever the run status, and aggregate only.
      const reread = rereadDates(db, source.id);
      if (reread.open.length > 0) warnings.push(rereadDatesWarning(reread.attempted, reread.open));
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
  const unfiltered: Filters = {
    types: null,
    from: null,
    to: null,
    q: null,
    source: null,
    sources: null,
    locations: null,
    dated: 'all',
    view: 'analytics',
    bbox: null,
    weekdays: null,
  };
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
