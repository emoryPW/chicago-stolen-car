import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import {
  CPD_SOURCE,
  CRIME_SOURCE,
  createTestDb,
  getJson,
  insertEvent,
  insertRun,
  startServer,
  testConfig,
  type RunningServer,
} from './helpers';
import { withNonFiniteAsNull } from '../../server/meta';

/**
 * A targeted recheck must never be reported as a collection of the source.
 *
 * `ingestion recheck` re-reads the few dates the blank oldest-first traversal lost to the
 * source's 30-minute listing rebuild. It reads the same listing, so its run row carries the
 * same blank ascending signature, marked `mode: "recheck"` — and it is written while the
 * years-long historical traversal is still years behind, which is exactly the situation in
 * which mistaking one for the other would publish a false claim: a six-date recheck deciding
 * the source's status, its frontier, or reporting the archive as ready.
 *
 * Every fixture is synthetic: invented run ids, invented cursors, invented streets. The
 * shapes mirror the real ledger because that is what the rules have to tell apart.
 */

const NOW = () => new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');

/** The blank historical traversal: no record_type, ascending by tow date. */
function broadSignature(sortdir: 'ASC' | 'DESC' = 'ASC'): Record<string, unknown> {
  return {
    source: CPD_SOURCE,
    endpoint: 'https://example.invalid/synthetic/Results',
    record_type: '',
    sort: 'TOW_DATE',
    sortdir,
    page_size: 20,
  };
}

function scopedSignature(recordType: string, sortdir: 'ASC' | 'DESC' = 'DESC'): Record<string, unknown> {
  return { ...broadSignature(sortdir), record_type: recordType };
}

/** What the recheck writes: the blank ascending signature, plus the mode that sets it apart. */
function recheckSignature(): Record<string, unknown> {
  return { ...broadSignature('ASC'), mode: 'recheck' };
}

function liveCursor(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    committed_page: 3472,
    frontier_date: '2024-12-01',
    last_page_rows: 20,
    repeats: 14,
    already_held: 6,
    ...overrides,
  };
}

/** The recheck's own cursor: per-date results, in the private shape the tool records. */
function recheckCursor(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    dates: {
      '2023-05-13': {
        status: 'verified',
        attempts: 1,
        first_page: 1181,
        pages: 5,
        served: 94,
        distinct: 94,
        new: 17,
        already_held: 77,
        repeats: 0,
        held_before: 77,
        held_after: 94,
      },
    },
    totals: {
      dates: 1,
      new: 17,
      pages: 5,
      verified: 1,
      unverified: 0,
      unlocated: 0,
      too_large: 0,
      unreadable: 0,
      failed: 0,
    },
    ...overrides,
  };
}

let handle: ReturnType<typeof createTestDb>;
let server: RunningServer | null = null;

beforeEach(() => {
  handle = createTestDb();
  insertEvent(handle.db, {
    sourceId: CPD_SOURCE,
    rowKey: 'SYNTH-CPD-RECHECK-1',
    recordType: 'TOW',
    occurredAt: '2023-05-13',
    block: '012XX N IMAGINARY ST',
  });
});

afterEach(async () => {
  if (server) await server.close();
  server = null;
  handle.cleanup();
});

async function cpdMeta(): Promise<{ source: any; warnings: string; text: string }> {
  server = await startServer(handle.db, testConfig(handle.file));
  const { body, text } = await getJson(server, '/api/meta');
  return {
    source: body.sources.find((entry: any) => entry.id === CPD_SOURCE),
    warnings: body.warnings.join(' | '),
    text,
  };
}

/** The live blank traversal: running, years behind, and the coverage run throughout. */
function broadRun(run: {
  id: string;
  status?: string;
  reason?: string | null;
  startedAt?: string;
  heartbeatAt?: string;
  finishedAt?: string | null;
  cursor?: Record<string, unknown> | string | null;
}): void {
  insertRun(handle.db, {
    id: run.id,
    sourceId: CPD_SOURCE,
    status: run.status ?? 'running',
    startedAt: run.startedAt ?? NOW(),
    // A traversal that started weeks ago and is still beating: the live shape, and the one
    // whose status a recheck would otherwise overwrite.
    heartbeatAt: run.heartbeatAt ?? NOW(),
    finishedAt: run.finishedAt ?? null,
    reason: run.reason ?? null,
    pagesCommitted: 3472,
    rowsSeen: 69440,
    querySignature: broadSignature('ASC'),
    cursor: run.cursor === undefined ? liveCursor() : run.cursor,
  });
}

function recheckRun(run: {
  id: string;
  status?: string;
  reason?: string | null;
  startedAt?: string;
  finishedAt?: string | null;
  signature?: Record<string, unknown> | string;
  cursor?: Record<string, unknown> | string | null;
}): void {
  insertRun(handle.db, {
    id: run.id,
    sourceId: CPD_SOURCE,
    status: run.status ?? 'complete',
    startedAt: run.startedAt ?? '2026-09-25T12:00:00Z',
    heartbeatAt: run.startedAt ?? '2026-09-25T12:00:00Z',
    finishedAt: run.finishedAt ?? '2026-09-25T14:00:00Z',
    reason: run.reason ?? 'traversal_complete',
    pagesCommitted: 5,
    rowsSeen: 94,
    querySignature: run.signature ?? recheckSignature(),
    cursor: run.cursor === undefined ? recheckCursor() : run.cursor,
  });
}

/** What the incremental head refresh writes: its own mode, never the blank historical shape. */
function incrementalRun(run: {
  id: string;
  status?: string;
  reason?: string | null;
  startedAt?: string;
  finishedAt?: string | null;
}): void {
  insertRun(handle.db, {
    id: run.id,
    sourceId: CPD_SOURCE,
    status: run.status ?? 'complete',
    startedAt: run.startedAt ?? '2026-10-15T12:00:00Z',
    heartbeatAt: run.startedAt ?? '2026-10-15T12:00:00Z',
    finishedAt: run.finishedAt === undefined ? '2026-10-15T12:10:00Z' : run.finishedAt,
    reason: run.reason ?? 'overlap_reached',
    pagesCommitted: 16,
    rowsSeen: 320,
    querySignature: {
      ...broadSignature('ASC'),
      sort: 'SOURCE_DEFAULT',
      sortdir: 'SOURCE_DEFAULT',
      mode: 'incremental',
      algorithm: 'head11+5-overlap2-v1',
    },
    cursor: { baseline_max_id: 100, committed_page: 16, invocations: 1 },
  });
}

describe('an incremental head refresh is not a run of the source', () => {
  it('leaves the historical coverage run, status, backfill and lastCompletedAt untouched', async () => {
    broadRun({ id: 'SYNTH-RUN-ASC-HIST', startedAt: '2026-09-01T00:00:00Z' });
    incrementalRun({ id: 'SYNTH-RUN-INC-DONE' });
    const { source, text } = await cpdMeta();
    expect(source.status).toBe('importing');
    expect(source.latestRun.id).toBe('SYNTH-RUN-ASC-HIST');
    expect(source.lastCompletedAt).toBeNull();
    expect(source.backfill).toMatchObject({
      inProgress: true,
      order: 'oldest_first',
      frontierDate: '2024-12-01',
      coveredTypes: [],
    });
    expect(text).not.toContain('SYNTH-RUN-INC-DONE');
    expect(text).not.toContain('overlap_reached');
  });

  it('is never the latest run even when it is the only run, partial or complete', async () => {
    incrementalRun({ id: 'SYNTH-RUN-INC-ONLY', status: 'partial', reason: 'budget_reached', finishedAt: null });
    const { source } = await cpdMeta();
    expect(source.latestRun).toBeNull();
    expect(source.lastCompletedAt).toBeNull();
  });
});

/**
 * The v2 head refresh, as `incremental_signature()` in ingestion/cpd_incremental.py writes it:
 * the blank filters with `sort`/`sortdir` as the SOURCE_DEFAULT sentinels (the parameters are
 * not sent at all), the mode that sets it apart, and the algorithm's own frame. Only the
 * endpoint is synthetic.
 */
function incrementalV2Signature(): Record<string, unknown> {
  return {
    source: CPD_SOURCE,
    endpoint: 'https://example.invalid/synthetic/Results',
    record_type: '',
    sort: 'SOURCE_DEFAULT',
    sortdir: 'SOURCE_DEFAULT',
    page_size: 20,
    mode: 'incremental',
    algorithm: 'batch_any_baseline_v2',
    ordering: 'source_default',
    first_pages: 11,
    extend_pages: 5,
    replay_before_pages: 2,
    verify_pages: 5,
  };
}

/** Invented 64-hex digests, each unmistakable in a response body. */
const HEAD_DIGEST = 'a1'.repeat(32);
const DEEP_DIGEST = 'b2'.repeat(32);

/**
 * The cursor of a run stopped after its 101st page, the checkpoint written by `rotated()`: the
 * immutable baseline, both anchors `{d, n, o}`, and the saved logical batch (the first eleven
 * pages, then five at a time, so 101 pages leaves a fresh batch of five with nothing done and,
 * because the rollover zeroes a batch's evidence, no dated rows counted either).
 * `deep_next_page` follows the anchor exactly as `load_state` insists.
 */
function incrementalV2Cursor(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  const deep = { d: DEEP_DIGEST, n: 20, o: 2000 };
  return {
    baseline_max_id: 1,
    algorithm: 'batch_any_baseline_v2',
    invocations: 1,
    head_anchor: { d: HEAD_DIGEST, n: 20, o: 0 },
    deep_anchor: deep,
    deep_next_page: Math.floor((deep.o + deep.n) / 20) + 1,
    deep_batch_size: 5,
    deep_batch_done: 0,
    deep_batch_has_old: false,
    deep_dated: 0,
    ...overrides,
  };
}

/**
 * Why `load_state(cursor, wrote=True)` in ingestion/cpd_incremental.py would refuse a saved walk
 * state, or null when it accepts it: the same checks in the same order. The collector cannot be
 * called from this suite, so its rules are restated here, because a fixture the collector itself
 * rejects says nothing about a run it really wrote. The tests below keep the restatement honest:
 * it must accept the fixture and still refuse the state it exists to catch.
 */
function savedWalkStateProblem(cursor: Record<string, any>): string | null {
  const PAGE_SIZE = 20;
  const FIRST_PAGES = 11;
  const EXTEND_PAGES = 5;
  const STATE_KEYS = [
    'head_anchor',
    'deep_anchor',
    'deep_next_page',
    'deep_batch_size',
    'deep_batch_done',
    'deep_batch_has_old',
    'deep_dated',
  ];
  if (STATE_KEYS.some((key) => !(key in cursor))) return 'walk state is incomplete';
  if ('walk_reset' in cursor) return 'walk reset marker beside a live state';
  const anchor = (value: any): { n: number; o: number } | null =>
    value !== null &&
    typeof value === 'object' &&
    Object.keys(value).sort().join() === 'd,n,o' &&
    typeof value.d === 'string' &&
    /^[0-9a-f]{64}$/.test(value.d) &&
    Number.isInteger(value.n) &&
    value.n >= 1 &&
    value.n <= PAGE_SIZE &&
    Number.isInteger(value.o) &&
    value.o >= 0
      ? { n: value.n, o: value.o }
      : null;
  const head = anchor(cursor.head_anchor);
  const deep = anchor(cursor.deep_anchor);
  if (!head || !deep) return 'anchor is not well formed';
  if (head.o !== 0) return 'head anchor is not the top of the listing';
  if (cursor.deep_next_page !== Math.floor((deep.o + deep.n) / PAGE_SIZE) + 1) return 'position is inconsistent';
  const { deep_batch_size: size, deep_batch_done: done, deep_batch_has_old: old, deep_dated: dated } = cursor;
  if (size !== FIRST_PAGES && size !== EXTEND_PAGES) return 'batch size is not well formed';
  // Saved after a page was added, so the first batch has read at least one; a decided or
  // terminal batch is rolled over rather than stored complete.
  if (!(Number.isInteger(done) && (size === FIRST_PAGES ? 1 : 0) <= done && done < size)) {
    return 'batch progress is not well formed';
  }
  if (typeof old !== 'boolean' || !(Number.isInteger(dated) && dated >= 0)) return 'batch evidence is not well formed';
  if (dated > done * PAGE_SIZE) return 'dated evidence exceeds the saved batch';
  return null;
}

describe('the v2 cursor fixture is a walk state the collector really writes', () => {
  // The page count failedRefresh() records for the run: one invocation, 101 pages of 20 rows.
  const PAGES_READ = 101;

  it('is accepted by the collector rules, with exactly the keys rotated() stores', () => {
    const cursor = incrementalV2Cursor();
    expect(Object.keys(cursor).sort()).toEqual([
      'algorithm',
      'baseline_max_id',
      'deep_anchor',
      'deep_batch_done',
      'deep_batch_has_old',
      'deep_batch_size',
      'deep_dated',
      'deep_next_page',
      'head_anchor',
      'invocations',
    ]);
    expect(savedWalkStateProblem(cursor)).toBeNull();
  });

  it('is the batch that 101 pages leave: the first eleven, then five at a time, rolled over at 101', () => {
    const cursor = incrementalV2Cursor();
    // Pages 1-11 are the first batch; every five after it close another one, and the batch that
    // page 101 completes is rolled over at once with its evidence zeroed (`_Batch.roll`).
    const pastFirst = PAGES_READ - 11;
    expect(pastFirst % 5).toBe(0);
    expect(cursor).toMatchObject({
      deep_batch_size: 5,
      deep_batch_done: pastFirst % 5,
      deep_batch_has_old: false,
      deep_dated: 0,
      deep_next_page: PAGES_READ + 1,
      invocations: 1,
    });
    // The deep anchor is the last page read, at its source-row ordinal, the head anchor the top.
    expect(cursor.deep_anchor).toEqual({ d: DEEP_DIGEST, n: 20, o: (PAGES_READ - 1) * 20 });
    expect(cursor.head_anchor).toEqual({ d: HEAD_DIGEST, n: 20, o: 0 });
  });

  it('keeps the mirror honest: dated evidence beside a batch with nothing done cannot exist', () => {
    expect(savedWalkStateProblem(incrementalV2Cursor({ deep_dated: 37 }))).toBe(
      'dated evidence exceeds the saved batch',
    );
    // The same evidence is fine once the batch holds pages to have found it in (2 x 20 >= 37).
    expect(savedWalkStateProblem(incrementalV2Cursor({ deep_batch_done: 2, deep_dated: 37 }))).toBeNull();
    expect(savedWalkStateProblem(incrementalV2Cursor({ deep_batch_done: 5 }))).toBe('batch progress is not well formed');
  });
});

describe('a failed v2 incremental head refresh is not a run of the source', () => {
  const RUN_ID = 'SYNTH-RUN-INC-V2-FAILED';
  const SEEN = '2026-10-15T12:30:00Z';
  // 60 rows: 42 dated tows (2026-10-08 .. 2026-10-14) and 18 undated stolen-vehicle rows; 48
  // placed on a block centroid and 12 not.
  const WRITTEN = { total: 60, undated: 18, mapped: 48, unmapped: 12 };

  /**
   * The ledger the refresh started into, oldest first: a broad traversal that failed on a
   * transient fault past the dated records, a finished TOW-only pass, and two partial rechecks.
   * All of them started before the refresh did.
   */
  function historicalLedger(): void {
    broadRun({
      id: 'SYNTH-RUN-ASC-FAULTED',
      status: 'failed',
      reason: 'source_fault',
      startedAt: '2026-09-01T00:00:00Z',
      finishedAt: '2026-09-29T00:00:00Z',
      cursor: liveCursor({
        frontier_date: '2026-09-20',
        last_page_rows: 20,
        last_page_dated_rows: 0,
        skipped_pages: [{ page: 1000, after_date: '2026-08-03', at: '2026-09-25T00:00:00Z' }],
      }),
    });
    insertRun(handle.db, {
      id: 'SYNTH-RUN-TOW-COMPLETE',
      sourceId: CPD_SOURCE,
      status: 'complete',
      startedAt: '2026-10-01T00:00:00Z',
      finishedAt: '2026-10-06T00:00:00Z',
      reason: 'traversal_complete',
      querySignature: scopedSignature('TOW'),
      cursor: { committed_page: 2883, frontier_date: '2019-01-02' },
    });
    recheckRun({
      id: 'SYNTH-RUN-RECHECK-OLDER-A',
      status: 'partial',
      reason: 'budget_reached',
      startedAt: '2026-10-13T00:00:00Z',
      finishedAt: '2026-10-13T00:10:00Z',
      cursor: {
        dates: {
          '2026-10-05': { attempts: 1, status: 'verified' },
          '2026-10-06': { attempts: 2, status: 'unreadable' },
        },
      },
    });
    recheckRun({
      id: 'SYNTH-RUN-RECHECK-OLDER-B',
      status: 'partial',
      reason: 'interrupted',
      startedAt: '2026-10-14T00:00:00Z',
      finishedAt: '2026-10-14T00:10:00Z',
      cursor: { dates: { '2026-10-07': { attempts: 1 } } },
    });
  }

  /** What the refresh's committed pages left behind: dated and undated, mapped and not. */
  function writtenEvents(): void {
    handle.db.exec('BEGIN');
    try {
      for (let i = 0; i < WRITTEN.total; i += 1) {
        const dated = i < WRITTEN.total - WRITTEN.undated;
        const mapped = i % 5 !== 4;
        insertEvent(handle.db, {
          sourceId: CPD_SOURCE,
          rowKey: `SYNTH-INC-V2-EVENT-${i}`,
          recordType: dated ? 'TOW' : 'STLVEH',
          occurredAt: dated ? `2026-10-${String(8 + (i % 7)).padStart(2, '0')}` : null,
          block: '001XX N SYNTHETIC ST',
          latitude: mapped ? 41.88 : null,
          longitude: mapped ? -87.63 : null,
          locationMethod: mapped ? 'block-centroid' : 'unmapped',
          lastSeenAt: SEEN,
        });
      }
      handle.db.exec('COMMIT');
    } catch (error) {
      handle.db.exec('ROLLBACK');
      throw error;
    }
  }

  /** The newest run in the ledger by `started_at`: failed on request_failed after 101 pages. */
  function failedRefresh(cursor: Record<string, unknown> = incrementalV2Cursor()): void {
    insertRun(handle.db, {
      id: RUN_ID,
      sourceId: CPD_SOURCE,
      status: 'failed',
      reason: 'request_failed',
      startedAt: '2026-10-15T12:12:11Z',
      finishedAt: '2026-10-15T12:40:00Z',
      pagesCommitted: 101,
      rowsSeen: 2020,
      querySignature: incrementalV2Signature(),
      cursor,
    });
    handle.db.prepare('UPDATE import_runs SET rows_written = ? WHERE id = ?').run(2020, RUN_ID);
  }

  const PUBLIC_PATHS = [
    '/api/meta',
    '/api/summary',
    '/api/events?limit=100&view=records',
    '/api/map',
    '/api/map?mode=heatmap',
  ];

  type Snapshot = Record<string, { body: any; text: string }>;

  async function snapshot(): Promise<Snapshot> {
    const out: Snapshot = {};
    for (const path of PUBLIC_PATHS) {
      const { status, body, text } = await getJson(server!, path);
      expect(status, path).toBe(200);
      out[path] = { body, text };
    }
    return out;
  }

  const cpdOf = (shot: Snapshot) => shot['/api/meta'].body.sources.find((entry: any) => entry.id === CPD_SOURCE);

  /** Every run-derived field of the source: what the ledger decides, and none of what rows decide. */
  function ledgerFields(source: any): Record<string, unknown> {
    const { status, coverage, latestRun, coverageRun, lastCompletedRun, lastCompletedAt, backfill } = source;
    return { status, coverage, latestRun, coverageRun, lastCompletedRun, lastCompletedAt, backfill };
  }

  /** The standing disclosures of the older runs, which the refresh must neither add to nor hide. */
  function standingWarnings(warnings: string[]): string[] {
    return warnings.filter((warning) => /server error|have not been verified|historical backfill/.test(warning));
  }

  function expectNoPrivateRunMaterial(shot: Snapshot): void {
    for (const [path, { text }] of Object.entries(shot)) {
      for (const forbidden of [
        'baseline_max_id',
        'head_anchor',
        'deep_anchor',
        'deep_next_page',
        'deep_batch',
        'deep_dated',
        'invocations',
        'batch_any_baseline_v2',
        'SOURCE_DEFAULT',
        'source_default',
        HEAD_DIGEST,
        DEEP_DIGEST,
        'query_signature',
        'source_row_key',
        'example.invalid',
        RUN_ID,
        'SYNTH-INC-V2-EVENT',
        'request_failed',
      ]) {
        expect(text, `${path} leaked ${forbidden}`).not.toContain(forbidden);
      }
    }
    // Not as a run either: its page and row counters appear nowhere in the published ledger.
    expect(shot['/api/meta'].text).not.toContain('"pagesCommitted":101');
    expect(shot['/api/meta'].text).not.toContain('"rowsSeen":2020');
  }

  it('changes no run-derived field, and no response at all beyond the rows it wrote', async () => {
    historicalLedger();
    server = await startServer(handle.db, testConfig(handle.file));
    const before = await snapshot();

    // The refresh's pages commit rows; those rows are in the collection from then on.
    writtenEvents();
    const withRows = await snapshot();
    failedRefresh();
    const after = await snapshot();

    const source = cpdOf(after);
    // The ledger still reads exactly as it did before the refresh began: a failed coverage run
    // past the dated records (partial), the TOW pass as the latest and the last completed run.
    expect(ledgerFields(source)).toEqual(ledgerFields(cpdOf(before)));
    expect(source.status).toBe('partial');
    expect(source.latestRun).toMatchObject({ id: 'SYNTH-RUN-TOW-COMPLETE', status: 'complete', scope: 'typed' });
    expect(source.coverageRun).toMatchObject({ id: 'SYNTH-RUN-ASC-FAULTED', status: 'failed', reason: 'source_fault' });
    expect(source.lastCompletedRun).toMatchObject({ id: 'SYNTH-RUN-TOW-COMPLETE', reason: 'traversal_complete' });
    expect(source.lastCompletedAt).toBe('2026-10-06T00:00:00Z');
    expect(source.backfill).toEqual({
      inProgress: true,
      order: 'oldest_first',
      frontierDate: '2026-09-20',
      stage: 'undated',
      coveredTypes: ['TOW'],
    });

    // The run row itself changes nothing anywhere: every public response is identical to the
    // one served from the same rows without it.
    for (const path of PUBLIC_PATHS) {
      expect(after[path].body, path).toEqual(withRows[path].body);
    }

    // Its rows are real rows, and count as such everywhere a count is published.
    const held = cpdOf(before);
    expect(held).toMatchObject({ count: 1, analyticsCount: 1, undated: 0, mapped: 0, unmapped: 1 });
    expect(source).toMatchObject({
      count: held.count + WRITTEN.total,
      analyticsCount: held.analyticsCount + WRITTEN.total,
      undated: held.undated + WRITTEN.undated,
      mapped: held.mapped + WRITTEN.mapped,
      unmapped: held.unmapped + WRITTEN.unmapped,
      lastUpdated: SEEN,
      loadedDateRange: { from: '2023-05-13', to: '2026-10-14' },
    });
    expect(held.lastUpdated).toBe('2026-09-20T00:00:00Z');
    expect(after['/api/meta'].body.lastUpdated).toBe(SEEN);
    expect(after['/api/summary'].body).toMatchObject({
      total: 61,
      undated: 18,
      mapped: 48,
      unmapped: 13,
    });
    expect(after['/api/events?limit=100&view=records'].body.total).toBe(61);
    expect(after['/api/map'].body.total).toBe(48);

    expectNoPrivateRunMaterial(after);
  });

  it('adds no standing loss and takes none away from the backfill disclosures', async () => {
    historicalLedger();
    server = await startServer(handle.db, testConfig(handle.file));
    const before = await snapshot();
    writtenEvents();
    failedRefresh();
    const after = await snapshot();

    const warnings = after['/api/meta'].body.warnings as string[];
    // One unreadable page, the broad traversal's own; the refresh's request failure is not a loss.
    expect(warnings.filter((warning) => /server error/.test(warning))).toEqual([
      'Find My Car returned a server error for 1 results page that could not be read after ' +
        'repeated attempts, so up to 20 records near 2026-08-03 are missing from this collection.',
    ]);
    // The two older rechecks' dates, none of the refresh's.
    expect(warnings.filter((warning) => /have not been verified/.test(warning))).toEqual([
      'Find My Car periodically reorders rows that share a tow date (observed roughly every 30 minutes in September 2026), ' +
        'so a date read across a reorder can miss records. Of the 3 tow dates re-read to check for that, ' +
        '2 have not been verified: 2026-10-06 and 2026-10-07. ' +
        'Records dated on those days may be missing from this collection.',
    ]);
    // The backfill is still the broad traversal's: its frontier, not the refresh's rows. What
    // the refresh's rows change is the loaded date range, which the sentence names as loaded by
    // independent reads, not by the traversal.
    const backfill = warnings.filter((warning) => /historical backfill/.test(warning));
    expect(backfill).toHaveLength(1);
    expect(backfill[0]).toContain('This traversal read dated records through 2026-09-20');
    expect(backfill[0]).toContain(
      'records dated after 2026-09-20 were loaded by independent refresh reads (this copy holds dated records through 2026-10-14)',
    );
    // Before any of its rows existed, the same backfill sentence said they were not collected.
    const earlier = (before['/api/meta'].body.warnings as string[]).filter((warning) => /historical backfill/.test(warning));
    expect(earlier).toHaveLength(1);
    expect(earlier[0]).toContain('records dated after 2026-09-20 have not been collected');
    expect(standingWarnings(before['/api/meta'].body.warnings)).toHaveLength(3);
    for (const path of PUBLIC_PATHS) {
      expect(after[path].text, path).not.toMatch(/server error for [2-9]/);
    }
  });

  it('is not read as a loss, a backfill position or a re-read even if its cursor carries those keys', async () => {
    historicalLedger();
    server = await startServer(handle.db, testConfig(handle.file));
    writtenEvents();
    const control = await snapshot();
    failedRefresh(
      incrementalV2Cursor({
        // None of these is written by the refresh; isolation rests on the signature's mode, not
        // on the absence of these keys, so each of them must stay inert.
        frontier_date: '2026-10-14',
        last_page_rows: 20,
        last_page_dated_rows: 20,
        skipped_pages: [{ page: 100, after_date: '2026-10-14', at: '2026-10-15T12:30:00Z' }],
        replay_unreadable: 9,
        dates: { '2026-10-14': { attempts: 1, status: 'unreadable' } },
      }),
    );
    const after = await snapshot();
    for (const path of PUBLIC_PATHS) {
      expect(after[path].body, path).toEqual(control[path].body);
    }
    expect(cpdOf(after).backfill).toMatchObject({ frontierDate: '2026-09-20', stage: 'undated' });
    expect(standingWarnings(after['/api/meta'].body.warnings)).toEqual(
      standingWarnings(control['/api/meta'].body.warnings),
    );
    expectNoPrivateRunMaterial(after);
  });
});

/**
 * The collector does not trust a run's mode marker to say what the run was. In
 * ingestion/cpd_incremental.py, `_has_incremental_evidence` calls a run incremental on ANY of:
 * `mode == "incremental"`; `sort` or `sortdir` equal to the SOURCE_DEFAULT sentinel; an
 * `algorithm` key in the signature; or any of the cursor keys only that module writes. A record
 * whose mode marker was damaged (removed, nulled, overwritten, the whole signature reduced to
 * `{}`) is therefore refused by the collector as an incompatible incremental run. The public
 * ledger has to recognise the same run, or the very record the collector refuses would be
 * published as a broad run of the source: its latest run, its coverage run, its last completion.
 * The fixtures below are v2-shaped failed refreshes; `intact` is the unmodified signature.
 */
describe('a run the collector reads as incremental is excluded on the same evidence', () => {
  const RUN_ID = 'SYNTH-RUN-INC-DAMAGED';
  /** The cursor keys `_CURSOR_KEYS` lists in ingestion/cpd_incremental.py, and only those. */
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

  /** The v2 signature with a few fields replaced, or removed when the replacement is `undefined`. */
  function v2Signature(changes: Record<string, unknown> = {}): Record<string, unknown> {
    const signature: Record<string, unknown> = { ...incrementalV2Signature(), ...changes };
    for (const [key, value] of Object.entries(changes)) {
      if (value === undefined) delete signature[key];
    }
    return signature;
  }

  /** The ledger the refresh started into: a faulted broad traversal, a TOW pass, a recheck. */
  function ledgerBeforeRefresh(): void {
    broadRun({
      id: 'SYNTH-RUN-ASC-FAULTED',
      status: 'failed',
      reason: 'source_fault',
      startedAt: '2026-09-01T00:00:00Z',
      finishedAt: '2026-09-29T00:00:00Z',
      cursor: liveCursor({ frontier_date: '2026-09-20', last_page_rows: 20, last_page_dated_rows: 0 }),
    });
    insertRun(handle.db, {
      id: 'SYNTH-RUN-TOW-COMPLETE',
      sourceId: CPD_SOURCE,
      status: 'complete',
      startedAt: '2026-10-01T00:00:00Z',
      finishedAt: '2026-10-06T00:00:00Z',
      reason: 'traversal_complete',
      querySignature: scopedSignature('TOW'),
      cursor: { committed_page: 2883, frontier_date: '2019-01-02' },
    });
    recheckRun({
      id: 'SYNTH-RUN-RECHECK-OLDER',
      status: 'partial',
      reason: 'budget_reached',
      startedAt: '2026-10-13T00:00:00Z',
      finishedAt: '2026-10-13T00:10:00Z',
      cursor: { dates: { '2026-10-06': { attempts: 2, status: 'unreadable' } } },
    });
  }

  /** The newest run by `started_at`, as a refresh that stopped after 101 pages leaves it. */
  function damagedRun(
    signature: Record<string, unknown> | string,
    cursor: Record<string, unknown> | string | null,
    outcome: { status: string; reason: string; finishedAt: string } = {
      status: 'failed',
      reason: 'request_failed',
      finishedAt: '2026-10-15T12:40:00Z',
    },
  ): void {
    insertRun(handle.db, {
      id: RUN_ID,
      sourceId: CPD_SOURCE,
      status: outcome.status,
      reason: outcome.reason,
      startedAt: '2026-10-15T12:12:11Z',
      finishedAt: outcome.finishedAt,
      pagesCommitted: 101,
      rowsSeen: 2020,
      querySignature: signature,
      cursor,
    });
  }

  const PATHS = ['/api/meta', '/api/summary', '/api/map', '/api/map?mode=heatmap'];

  async function snapshot(): Promise<Record<string, { body: any; text: string }>> {
    const out: Record<string, { body: any; text: string }> = {};
    for (const path of PATHS) {
      const { status, body, text } = await getJson(server!, path);
      expect(status, path).toBe(200);
      out[path] = { body, text };
    }
    return out;
  }

  const cpdOf = (shot: Record<string, { body: any }>) =>
    shot['/api/meta'].body.sources.find((entry: any) => entry.id === CPD_SOURCE);

  /** Asserts the run left every public response exactly as it was served without it. */
  async function expectExcluded(
    signature: Record<string, unknown> | string,
    cursor: Record<string, unknown> | string | null,
    outcome?: { status: string; reason: string; finishedAt: string },
  ): Promise<void> {
    ledgerBeforeRefresh();
    server = await startServer(handle.db, testConfig(handle.file));
    const before = await snapshot();
    damagedRun(signature, cursor, outcome);
    const after = await snapshot();

    for (const path of PATHS) {
      expect(after[path].body, path).toEqual(before[path].body);
    }
    // The ledger still reads as it did: the faulted traversal as the coverage run, the TOW pass
    // as the latest and last completed run.
    const source = cpdOf(after);
    expect(source.latestRun).toMatchObject({ id: 'SYNTH-RUN-TOW-COMPLETE' });
    expect(source.coverageRun).toMatchObject({ id: 'SYNTH-RUN-ASC-FAULTED' });
    expect(source.lastCompletedRun).toMatchObject({ id: 'SYNTH-RUN-TOW-COMPLETE' });
    expect(source.lastCompletedAt).toBe('2026-10-06T00:00:00Z');
    expect(source.backfill).toMatchObject({ frontierDate: '2026-09-20', coveredTypes: ['TOW'] });
    for (const [path, { text }] of Object.entries(after)) {
      for (const forbidden of [
        RUN_ID,
        'request_failed',
        '"pagesCommitted":101',
        '"rowsSeen":2020',
        'baseline_max_id',
        'head_anchor',
        'batch_any_baseline_v2',
        'SOURCE_DEFAULT',
        'source_default',
        HEAD_DIGEST,
        DEEP_DIGEST,
        'query_signature',
        'example.invalid',
      ]) {
        expect(text, `${path} leaked ${forbidden}`).not.toContain(forbidden);
      }
    }
  }

  const intactCursor = () => incrementalV2Cursor();

  it('excludes the intact v2 run, which is the reference these cases must match', async () => {
    await expectExcluded(incrementalV2Signature(), intactCursor());
  });

  describe('with the mode marker damaged and the rest of the signature intact', () => {
    const cases: Array<[string, Record<string, unknown>]> = [
      ['removed', v2Signature({ mode: undefined })],
      ['null', v2Signature({ mode: null })],
      ['a foreign string', v2Signature({ mode: 'traverse' })],
      ['an empty string', v2Signature({ mode: '' })],
      ['a number', v2Signature({ mode: 7 })],
      ['an object', v2Signature({ mode: { kind: 'incremental' } })],
    ];
    for (const [label, signature] of cases) {
      it(`excludes a failed refresh whose mode is ${label}`, async () => {
        await expectExcluded(signature, intactCursor());
      });
    }

    it('excludes it even when the cursor is gone as well, on the sentinels and the algorithm', async () => {
      await expectExcluded(v2Signature({ mode: undefined }), null);
    });
  });

  describe('with the signature reduced to nothing but the cursor to go on', () => {
    it('excludes a failed refresh whose signature is {} and whose cursor keys are intact', async () => {
      await expectExcluded({}, intactCursor());
    });

    // The collector would stop on an unreadable signature before looking further; the public
    // ledger has only the cursor's evidence left, and it is conclusive.
    for (const signature of ['not json at all', '[]', '"incremental"', '7', 'null']) {
      it(`excludes it on the cursor alone when the stored signature is ${signature}`, async () => {
        await expectExcluded(signature, intactCursor());
      });
    }

    it('excludes it when the signature has lost its sentinels and algorithm and is the broad shape', async () => {
      await expectExcluded(broadSignature('ASC'), intactCursor());
    });

    for (const key of INCREMENTAL_CURSOR_KEYS) {
      it(`takes the cursor key ${key} alone as evidence, whatever its value`, async () => {
        await expectExcluded({}, { [key]: null });
      });
    }
  });

  describe('with the cursor gone and one signature fingerprint left', () => {
    const cases: Array<[string, Record<string, unknown>]> = [
      ['sort is the SOURCE_DEFAULT sentinel', { ...broadSignature('ASC'), sort: 'SOURCE_DEFAULT' }],
      ['sortdir is the SOURCE_DEFAULT sentinel', { ...broadSignature('ASC'), sortdir: 'SOURCE_DEFAULT' }],
      ['an algorithm key is present', { ...broadSignature('ASC'), algorithm: 'anything' }],
      ['an algorithm key is present and null', { ...broadSignature('ASC'), algorithm: null }],
      ['the mode is the only fingerprint', { ...broadSignature('ASC'), mode: 'incremental' }],
    ];
    for (const [label, signature] of cases) {
      it(`excludes a run when ${label}`, async () => {
        await expectExcluded(signature, { committed_page: 4, frontier_date: '2026-10-14' });
      });
    }
  });

  describe('a damaged run that finished is no more a completion than one that failed', () => {
    const complete = { status: 'complete', reason: 'overlap_reached', finishedAt: '2026-10-15T12:40:00Z' };
    it('does not move lastCompletedAt or lastCompletedRun with the mode removed', async () => {
      await expectExcluded(v2Signature({ mode: undefined }), intactCursor(), complete);
    });
    it('does not move them with the signature reduced to {}', async () => {
      await expectExcluded({}, intactCursor(), complete);
    });
    it('does not move them with a foreign mode and no cursor', async () => {
      await expectExcluded(v2Signature({ mode: 'traverse' }), null, complete);
    });
  });

  describe('malformed private JSON never takes /api/meta down', () => {
    const cursors: Array<[string, string | null]> = [
      ['a truncated object that names an incremental key', '{"baseline_max_id": 1, "head_anchor": {"d": '],
      ['a bare array naming an incremental key', '["baseline_max_id", "head_anchor"]'],
      ['a bare string', '"baseline_max_id"'],
      ['a number', '12'],
      ['null', 'null'],
      ['an empty string', ''],
      ['no cursor at all', null],
      ['text that is not JSON', 'not json at all'],
    ];

    for (const [label, cursor] of cursors) {
      it(`excludes a sentinel-signed run whose cursor is ${label}`, async () => {
        // The signature's evidence is enough; the cursor is never needed and never trusted.
        await expectExcluded(v2Signature({ mode: undefined }), cursor);
      });

      it(`reads a historical run with a cursor that is ${label} as it always has, and answers`, async () => {
        broadRun({ id: 'SYNTH-RUN-ASC-ODD-CURSOR', startedAt: '2026-09-01T00:00:00Z', cursor });
        const { source } = await cpdMeta();
        expect(source.status).toBe('importing');
        expect(source.latestRun.id).toBe('SYNTH-RUN-ASC-ODD-CURSOR');
        expect(source.coverageRun.id).toBe('SYNTH-RUN-ASC-ODD-CURSOR');
      });
    }

    it('reads a run with a damaged mode, a {} signature and an unreadable cursor as the broad run it can only be', async () => {
      // Nothing left says it was incremental, so the collector sees no evidence either: it
      // understates coverage rather than hiding a run that may be a real one.
      insertRun(handle.db, {
        id: 'SYNTH-RUN-NO-EVIDENCE',
        sourceId: CPD_SOURCE,
        status: 'failed',
        reason: 'source_fault',
        startedAt: '2026-10-15T12:12:11Z',
        finishedAt: '2026-10-15T12:40:00Z',
        querySignature: {},
        cursor: '{"baseline_max_id": ',
      });
      const { source } = await cpdMeta();
      expect(source.latestRun.id).toBe('SYNTH-RUN-NO-EVIDENCE');
    });
  });

  /** Asserts a run carrying no evidence stays in the ledger: still the latest run, as it always was. */
  async function expectIncluded(
    signature: Record<string, unknown> | string,
    cursor: Record<string, unknown> | string | null,
    id = 'SYNTH-RUN-HISTORICAL-KEPT',
  ): Promise<{ source: any; text: string }> {
    ledgerBeforeRefresh();
    insertRun(handle.db, {
      id,
      sourceId: CPD_SOURCE,
      status: 'failed',
      reason: 'source_fault',
      startedAt: '2026-10-15T12:12:11Z',
      finishedAt: '2026-10-15T12:40:00Z',
      pagesCommitted: 3472,
      rowsSeen: 69440,
      querySignature: signature,
      cursor,
    });
    const meta = await cpdMeta();
    expect(meta.source.latestRun).toMatchObject({ id, status: 'failed', reason: 'source_fault' });
    return meta;
  }

  describe("a document only Python's json.loads accepts: bare NaN, Infinity and -Infinity", () => {
    // The collector reads both private documents with json.loads, which takes these three bare
    // tokens as numbers; JSON.parse refuses them. Read strictly, such a document was unreadable,
    // contributed no evidence, and let a run the collector refuses as an incompatible incremental
    // one become the latest run, the coverage run and the source's status. They are read as null
    // for the evidence only: the value is never published and never needed, only the keys beside it.
    const TOKENS = ['NaN', 'Infinity', '-Infinity'];

    /** `value` as JSON text, with one member's value replaced by raw, non-standard text. */
    function withRaw(value: Record<string, unknown>, member: string, raw: string): string {
      const marker = '__RAW_VALUE__';
      return JSON.stringify({ ...value, [member]: marker }).replace(`"${marker}"`, () => raw);
    }

    /** A fixture is only a regression if strict JSON really refuses it. */
    function nonStandard(text: string): string {
      expect(() => JSON.parse(text)).toThrow();
      return text;
    }

    /** For documents whose reading is not the point: the run is in the ledger and the API answers. */
    async function expectAnswers(
      signature: Record<string, unknown> | string,
      cursor: string,
    ): Promise<{ source: any; text: string }> {
      ledgerBeforeRefresh();
      damagedRun(signature, cursor);
      const meta = await cpdMeta();
      expect(meta.source.id).toBe(CPD_SOURCE);
      return meta;
    }

    for (const token of TOKENS) {
      it(`excludes a {} signature beside an intact cursor whose baseline is ${token}`, async () => {
        await expectExcluded({}, nonStandard(withRaw(incrementalV2Cursor(), 'baseline_max_id', token)));
      });

      it(`excludes a run with no signature evidence beside an intact walk state holding ${token} elsewhere`, async () => {
        const signature = v2Signature({ mode: undefined, algorithm: undefined, sort: 'TOW_DATE', sortdir: 'ASC' });
        await expectExcluded(signature, nonStandard(withRaw(incrementalV2Cursor(), 'invocations', token)));
      });

      for (const key of INCREMENTAL_CURSOR_KEYS) {
        it(`takes the cursor key ${key} alone as evidence with ${token} as its value`, async () => {
          await expectExcluded({}, nonStandard(withRaw({}, key, token)));
        });
      }

      it(`takes an incremental key as evidence with ${token} in an unrelated member beside it`, async () => {
        await expectExcluded({}, nonStandard(`{"committed_page": 4, "unrelated": ${token}, "deep_dated": 0}`));
      });

      it(`takes an incremental key as evidence with ${token} inside its own nested value`, async () => {
        await expectExcluded({}, nonStandard(`{"head_anchor": {"d": ${token}, "n": [${token}, 1], "o": 0}}`));
      });

      it(`excludes a run whose signature holds ${token} and names an algorithm`, async () => {
        const signature = withRaw({ mode: 'traverse', algorithm: null }, 'unrelated', token);
        await expectExcluded(nonStandard(signature), '{}');
      });

      it(`excludes the intact v2 signature with ${token} as its page size, with no cursor`, async () => {
        await expectExcluded(nonStandard(withRaw(incrementalV2Signature(), 'page_size', token)), null);
      });

      for (const [label, fingerprint] of [
        ['the mode marker', { mode: 'incremental' }],
        ['the sort sentinel', { sort: 'SOURCE_DEFAULT' }],
        ['the sortdir sentinel', { sortdir: 'SOURCE_DEFAULT' }],
      ] as Array<[string, Record<string, unknown>]>) {
        it(`excludes a signature whose only fingerprint is ${label}, with ${token} beside it`, async () => {
          const signature = withRaw({ ...broadSignature('ASC'), ...fingerprint }, 'page_size', token);
          await expectExcluded(nonStandard(signature), '{"committed_page": 4, "frontier_date": "2026-10-14"}');
        });
      }

      it(`excludes a run when both documents hold ${token} and the evidence is in the cursor`, async () => {
        const signature = withRaw(broadSignature('ASC'), 'page_size', token);
        const cursor = withRaw({ walk_reset: true }, 'baseline_max_id', token);
        await expectExcluded(nonStandard(signature), nonStandard(cursor));
      });
    }

    it('reads all three tokens in one document, in an array and as members', async () => {
      await expectExcluded(
        {},
        nonStandard('{"baseline_max_id": NaN, "vals": [NaN, Infinity, -Infinity], "a":-Infinity,"b":Infinity,"c":NaN}'),
      );
    });

    it('reads a document with no whitespace around its tokens', async () => {
      await expectExcluded({}, nonStandard('{"baseline_max_id":NaN,"x":[-Infinity,Infinity]}'));
    });

    it('reads a document with tabs and newlines around its tokens', async () => {
      await expectExcluded({}, nonStandard('{\n\t"baseline_max_id"\t:\r\n\tNaN\n}'));
    });

    describe('the rewrite itself', () => {
      // No response shows what the rewrite leaves alone inside a string, so it is pinned here.
      it('answers null for text with nothing to rewrite, strings holding the tokens included', () => {
        for (const text of [
          '',
          '{}',
          '{"a": 1}',
          '{"a": "NaN"}',
          '["Infinity", "-Infinity", "NaN"]',
          '{"NaN": "Infinity"}',
          '{"a": nan, "b": INFINITY}',
          '{"a": "NaN',
          '"NaN\\',
        ]) {
          expect(withNonFiniteAsNull(text), text).toBeNull();
        }
      });

      it('rewrites each of the three tokens outside a string, and only those characters', () => {
        expect(withNonFiniteAsNull('NaN')).toBe('null');
        expect(withNonFiniteAsNull('Infinity')).toBe('null');
        expect(withNonFiniteAsNull('-Infinity')).toBe('null');
        expect(withNonFiniteAsNull('[NaN,Infinity,-Infinity]')).toBe('[null,null,null]');
        expect(withNonFiniteAsNull('{"a":-Infinity, "b" :\tNaN\n,"c":[ Infinity ]}')).toBe(
          '{"a":null, "b" :\tnull\n,"c":[ null ]}',
        );
      });

      it('leaves every string exactly as written, whatever it holds', () => {
        const cases: Array<[string, string]> = [
          ['{"a":"NaN","b":NaN}', '{"a":"NaN","b":null}'],
          ['{"a":"-Infinity Infinity","b":-Infinity}', '{"a":"-Infinity Infinity","b":null}'],
          ['{"a":"x\\"NaN","b":Infinity}', '{"a":"x\\"NaN","b":null}'],
          ['{"a":"C:\\\\","b":NaN}', '{"a":"C:\\\\","b":null}'],
          ['{"a":"\\\\\\"NaN","b":NaN}', '{"a":"\\\\\\"NaN","b":null}'],
          ['{"NaN":NaN,"-Infinity":-Infinity}', '{"NaN":null,"-Infinity":null}'],
          ['{"a":"\\u0022","b":"NaN","c":NaN}', '{"a":"\\u0022","b":"NaN","c":null}'],
          ['["NaN",NaN,"Infinity",Infinity]', '["NaN",null,"Infinity",null]'],
          ['{"a":NaN,"b":"Infinity', '{"a":null,"b":"Infinity'],
        ];
        for (const [text, expected] of cases) expect(withNonFiniteAsNull(text), text).toBe(expected);
      });

      it('rewrites the token and not the minus before it, so what Python rejects stays rejected', () => {
        for (const text of ['-NaN', '--Infinity', '+Infinity', '- Infinity', '1NaN', 'NaNx', 'Infinit', '-Infinit']) {
          const rewritten = withNonFiniteAsNull(text) ?? text;
          expect(() => JSON.parse(rewritten), `${text} -> ${rewritten}`).toThrow();
        }
      });

      it('passes a lone trailing backslash and an unterminated string without throwing', () => {
        expect(withNonFiniteAsNull('{"a": NaN, "b": "x\\')).toBe('{"a": null, "b": "x\\');
        expect(withNonFiniteAsNull('{"a": NaN, "b": "')).toBe('{"a": null, "b": "');
      });

      it('is one linear pass: a million tokens, a million levels, a million escapes', () => {
        const tokens = withNonFiniteAsNull(`[${'NaN,'.repeat(1_000_000)}NaN]`) as string;
        expect(tokens.length).toBe(1_000_001 * 'null'.length + 1_000_000 + 2);
        expect(tokens.startsWith('[null,null,')).toBe(true);
        const nested = withNonFiniteAsNull(`${'['.repeat(1_000_000)}NaN${']'.repeat(1_000_000)}`) as string;
        expect(nested.length).toBe(2_000_000 + 'null'.length);
        // A string of an escaped quote, NaN and an escaped backslash, then a real token after it.
        const unit = '"\\"NaN\\\\",';
        expect(withNonFiniteAsNull(`[${unit.repeat(500_000)}Infinity]`)).toBe(`[${unit.repeat(500_000)}null]`);
      });
    });

    describe('a token inside a string is text, never a value to rewrite', () => {
      // The tokens that count are the ones outside string literals, so each of these puts a real
      // token behind a string that would mislead a tokenizer about where the string ends.
      const cases: Array<[string, string]> = [
        ['holding all three token names', '{"note": "NaN Infinity -Infinity", "baseline_max_id": NaN}'],
        ['holding a token flush against its quotes', '{"a": "NaN", "b": "-Infinity", "baseline_max_id": Infinity}'],
        ['holding an escaped quote before a token name', '{"note": "say \\"NaN\\" and \\"Infinity", "baseline_max_id": NaN}'],
        ['ending in an escaped backslash', '{"path": "C:\\\\", "baseline_max_id": -Infinity}'],
        ['ending in an escaped backslash and a quote', '{"path": "\\\\\\"", "baseline_max_id": NaN}'],
        ['holding a unicode escape for a quote', '{"note": "\\u0022NaN\\u0022", "baseline_max_id": Infinity}'],
        ['named after a token', '{"NaN": 1, "Infinity": 2, "-Infinity": 3, "baseline_max_id": NaN}'],
        ['holding the brackets and commas of a document', '{"note": "[NaN, {\\"x\\": -Infinity}]", "head_anchor": NaN}'],
      ];
      for (const [label, cursor] of cases) {
        it(`still finds the real token behind a string ${label}`, async () => {
          await expectExcluded({}, nonStandard(cursor));
        });
      }

      // Nothing outside a string is a token, so there is nothing to rewrite and the document
      // stays invalid; with no evidence left the run is the broad run it can only be.
      const unreadable = [
        '{"note": "NaN", "baseline_max_id": ',
        '{"note": "Infinity -Infinity", "frontier_date": "2026-10-14",',
        '{"head_anchor": "NaN"',
      ];
      for (const cursor of unreadable) {
        it(`leaves ${cursor} exactly as unreadable as before`, async () => {
          await expectIncluded(broadSignature('ASC'), nonStandard(cursor));
        });
      }

      it('reads a valid document that merely mentions the tokens as the ordinary strict document it is', async () => {
        const { source } = await expectIncluded(broadSignature('ASC'), {
          committed_page: 4,
          frontier_date: '2026-10-14',
          note: 'NaN Infinity -Infinity',
        });
        expect(source.backfill.frontierDate).toBe('2026-10-14');
      });
    });

    describe('what Python rejects too is still no evidence', () => {
      // The collector's json.loads refuses each of these as well, so it finds no evidence; a
      // tolerant parse that accepted one would exclude a run the collector counts as ordinary.
      const cases: Array<[string, string]> = [
        ['a lowercase token', '{"baseline_max_id": nan}'],
        ['an upper-case Infinity', '{"baseline_max_id": INFINITY}'],
        ['a signed NaN', '{"baseline_max_id": -NaN}'],
        ['a plus-signed Infinity', '{"baseline_max_id": +Infinity}'],
        ['a doubled minus', '{"baseline_max_id": --Infinity}'],
        ['a minus apart from its Infinity', '{"baseline_max_id": - Infinity}'],
        ['a truncated token', '{"baseline_max_id": Infinit}'],
        ['a token with trailing letters', '{"baseline_max_id": NaNx}'],
        ['a token fused to a number', '{"baseline_max_id": 1NaN}'],
        ['a token fused to a string', '{"baseline_max_id": NaN"x"}'],
        ['a token as a member name', '{NaN: 1, "baseline_max_id": 1}'],
        ['a token in place of a colon', '{"baseline_max_id" NaN}'],
        ['a token that ends the document unclosed', '{"baseline_max_id": NaN'],
        ['a trailing comma after a token', '{"baseline_max_id": NaN,}'],
        ['a missing comma after a token', '{"baseline_max_id": NaN "algorithm": null}'],
        ['an extra token after the document', '{"baseline_max_id": NaN} NaN'],
        ['two documents', '{"baseline_max_id": NaN}{"algorithm": NaN}'],
        ['a single-quoted member name', "{'baseline_max_id': NaN}"],
      ];
      for (const [label, cursor] of cases) {
        it(`keeps a run whose cursor has ${label}`, async () => {
          await expectIncluded(broadSignature('ASC'), nonStandard(cursor));
        });
      }

      it('keeps a run whose signature has a rejected token beside an algorithm key', async () => {
        await expectIncluded('{"algorithm": null, "page_size": NaNx}', '{"committed_page": 4}');
      });
    });

    describe('a document that is not an object is no evidence, whatever tokens it holds', () => {
      for (const cursor of ['NaN', '-Infinity', '[NaN]', '[NaN, "baseline_max_id"]', '"baseline_max_id"']) {
        it(`keeps a run whose cursor is ${cursor}`, async () => {
          await expectIncluded(broadSignature('ASC'), cursor);
        });
      }
      for (const signature of ['NaN', 'Infinity', '[NaN]']) {
        it(`reads a signature of ${signature} as no signature, and a cursor with no evidence stays in`, async () => {
          await expectIncluded(signature, '{"committed_page": 4}');
        });
        it(`reads a signature of ${signature} as no signature, and still takes the cursor's evidence`, async () => {
          await expectExcluded(signature, '{"baseline_max_id": NaN}');
        });
      }
    });

    describe('a non-standard document without evidence changes nothing else', () => {
      it('keeps a run whose signature holds a token and no fingerprint, read as broad as before', async () => {
        const signature = nonStandard(withRaw(scopedSignature('TOW', 'ASC'), 'page_size', 'NaN'));
        const { source } = await expectIncluded(signature, { committed_page: 4, frontier_date: '2026-10-14' });
        // An unparseable signature reads as the broad scope, so the run is the coverage run: the
        // same reading as before the token was looked at.
        expect(source.coverageRun).toMatchObject({ id: 'SYNTH-RUN-HISTORICAL-KEPT' });
      });

      it('publishes no frontier, stage or standing loss from a cursor that strict JSON refuses', async () => {
        const cursor = nonStandard(
          '{"frontier_date": "2026-10-14", "last_page_rows": 20, "last_page_dated_rows": 0, ' +
            '"skipped_pages": [{"page": 1000, "after_date": "2026-08-03"}], "rate": NaN}',
        );
        const { source, text } = await expectIncluded(broadSignature('ASC'), cursor);
        expect(source.backfill.frontierDate).toBeNull();
        expect(source.backfill.stage).toBeNull();
        expect(text).not.toContain('2026-08-03');
      });

      it('leaves recheck recognition strict: a recheck signature holding a token stays in', async () => {
        ledgerBeforeRefresh();
        recheckRun({
          id: 'SYNTH-RUN-RECHECK-NONSTANDARD',
          startedAt: '2026-10-16T00:00:00Z',
          finishedAt: '2026-10-16T00:10:00Z',
          signature: nonStandard(withRaw(recheckSignature(), 'page_size', 'NaN')),
        });
        const { source } = await cpdMeta();
        expect(source.latestRun.id).toBe('SYNTH-RUN-RECHECK-NONSTANDARD');
      });
    });

    describe('deeply nested and huge documents', () => {
      const nest = (depth: number, inner = 'NaN') => '['.repeat(depth) + inner + ']'.repeat(depth);

      it('reads a document nested as deep as the collector can read one', async () => {
        // json.loads gives up near a thousand levels (RecursionError), so this is deep for it.
        await expectExcluded({}, nonStandard(`{"baseline_max_id": NaN, "nest": ${nest(500)}}`));
      });

      it('answers, and never throws, for nesting far beyond any parser the collector has', async () => {
        // Whether the run counts as evidence is not asserted at this depth, only that an answer
        // comes back, well formed, with nothing of the run in it.
        const { text } = await expectAnswers({}, nonStandard(`{"baseline_max_id": NaN, "nest": ${nest(200_000)}}`));
        expect(text).not.toContain('baseline_max_id');
      }, 30_000);

      it('answers for deep nesting with no token anywhere', async () => {
        await expectIncluded(broadSignature('ASC'), `{"nest": ${nest(200_000, '1')}}`);
      }, 30_000);

      it('answers for deep nesting that is never closed', async () => {
        await expectAnswers(broadSignature('ASC'), nonStandard(`{"nest": ${nest(200_000).slice(0, -3)}`));
      }, 30_000);

      it('reads a six-megabyte document with a token in it', async () => {
        const pad = 'x'.repeat(6_000_000);
        await expectExcluded({}, nonStandard(`{"baseline_max_id": NaN, "pad": "${pad}"}`));
      }, 30_000);

      it('reads a million tokens in one evidence value', async () => {
        const values = Array.from({ length: 1_000_000 }, () => 'NaN').join(',');
        await expectExcluded({}, nonStandard(`{"head_anchor": [${values}]}`));
      }, 30_000);

      it('reads a document of a million quote and backslash escapes, token names among them', async () => {
        const pad = JSON.stringify('\\"NaN-Infinity\\'.repeat(250_000));
        await expectExcluded({}, nonStandard(`{"baseline_max_id": NaN, "pad": ${pad}}`));
      }, 30_000);

      it('keeps a huge unreadable document whose tokens are all inside strings, and answers', async () => {
        const pad = '"NaN",'.repeat(1_000_000);
        await expectIncluded(broadSignature('ASC'), nonStandard(`{"baseline_max_id": [${pad}`));
      }, 30_000);

      it('keeps a huge unreadable document that holds no token at all, and answers', async () => {
        await expectIncluded(broadSignature('ASC'), nonStandard(`{"baseline_max_id": ${' '.repeat(6_000_000)}`));
      }, 30_000);
    });
  });

  describe('an intact historical or crimes run carries none of the evidence and stays in the ledger', () => {
    it('keeps an ascending traversal whose cursor holds unrelated keys', async () => {
      await expectIncluded(broadSignature('ASC'), {
        committed_page: 3472,
        frontier_date: '2026-10-14',
        last_page_rows: 20,
        last_page_dated_rows: 20,
        invocations: 4,
        skipped_pages: [{ page: 1000, after_date: '2026-08-03', at: '2026-09-25T00:00:00Z' }],
        replay_unreadable: 1,
        dates: { '2026-10-14': { attempts: 1, status: 'verified' } },
        // Near misses: similar names, different keys.
        baseline: 1,
        baseline_max: 1,
        Algorithm: 'x',
        algorithm_note: 'x',
        head: 1,
        deep: 1,
        deep_anchors: 1,
        walk: 1,
      });
    });

    it('keeps one whose cursor mentions the incremental keys only nested, never at the top', async () => {
      await expectIncluded(broadSignature('DESC'), {
        committed_page: 12,
        details: { baseline_max_id: 1, algorithm: 'x', head_anchor: {}, walk_reset: true },
        notes: ['deep_anchor', 'algorithm'],
      });
    });

    it('keeps one whose signature mentions them only nested, or in a value that is not the sentinel', async () => {
      await expectIncluded(
        {
          ...broadSignature('ASC'),
          filters: { algorithm: 'x', sort: 'SOURCE_DEFAULT', mode: 'incremental' },
          sort: 'source_default',
          sortdir: 'ASC',
          mode: 'traverse',
        },
        liveCursor(),
      );
    });

    it('keeps a typed crimes-style run and a typed traversal with an ordinary cursor', async () => {
      await expectIncluded(scopedSignature('TOW', 'DESC'), { committed_page: 40, frontier_date: '2026-10-01' });
    });

    it('keeps one whose cursor is an object that merely has no keys', async () => {
      await expectIncluded(broadSignature('ASC'), {});
    });

    it('keeps a historical run beside an excluded incremental one, and only that one', async () => {
      ledgerBeforeRefresh();
      server = await startServer(handle.db, testConfig(handle.file));
      insertRun(handle.db, {
        id: 'SYNTH-RUN-HISTORICAL-NEWER',
        sourceId: CPD_SOURCE,
        status: 'running',
        startedAt: '2026-10-15T12:00:00Z',
        heartbeatAt: NOW(),
        querySignature: broadSignature('ASC'),
        cursor: liveCursor({ committed_page: 3600, frontier_date: '2026-10-12' }),
      });
      damagedRun(v2Signature({ mode: null }), intactCursor());
      const shot = await snapshot();
      const source = cpdOf(shot);
      expect(source.latestRun).toMatchObject({ id: 'SYNTH-RUN-HISTORICAL-NEWER' });
      expect(source.coverageRun).toMatchObject({ id: 'SYNTH-RUN-HISTORICAL-NEWER' });
      expect(shot['/api/meta'].text).not.toContain(RUN_ID);
    });
  });

  it('leaves recheck recognition unchanged: a recheck stays out, a damaged recheck stays in', async () => {
    ledgerBeforeRefresh();
    // A recheck whose cursor happens to carry an incremental key is still just a recheck.
    recheckRun({
      id: 'SYNTH-RUN-RECHECK-NEWEST',
      status: 'complete',
      startedAt: '2026-10-16T00:00:00Z',
      finishedAt: '2026-10-16T00:10:00Z',
      cursor: recheckCursor({ algorithm: 'x' }),
    });
    // The same recheck with its mode marker gone has no incremental evidence at all, so it
    // reads as the broad run it always did.
    recheckRun({
      id: 'SYNTH-RUN-RECHECK-DAMAGED',
      status: 'complete',
      startedAt: '2026-10-16T01:00:00Z',
      finishedAt: '2026-10-16T01:10:00Z',
      signature: broadSignature('ASC'),
    });
    const { source, text } = await cpdMeta();
    expect(source.latestRun.id).toBe('SYNTH-RUN-RECHECK-DAMAGED');
    expect(text).not.toContain('SYNTH-RUN-RECHECK-NEWEST');
  });
});

describe('a recheck run is not a run of the source', () => {
  it('leaves the live traversal as the coverage run, however recently the recheck finished', async () => {
    broadRun({ id: 'SYNTH-RUN-ASC-LIVE', startedAt: '2026-09-01T00:00:00Z' });
    recheckRun({ id: 'SYNTH-RUN-RECHECK-DONE' });
    const { source, warnings } = await cpdMeta();

    // Without the exclusion the recheck would be the newest blank-scope run, so it would be
    // both the coverage run and the latest run, and its completion would report the
    // years-long historical traversal as finished.
    expect(source.status).toBe('importing');
    expect(source.latestRun.id).toBe('SYNTH-RUN-ASC-LIVE');
    expect(source.backfill).toMatchObject({
      inProgress: true,
      order: 'oldest_first',
      frontierDate: '2024-12-01',
      coveredTypes: [],
    });
    expect(warnings).toMatch(/has reached 2024-12-01/);
  });

  it('never becomes latestRun, even when it is the only newer run of any scope', async () => {
    broadRun({
      id: 'SYNTH-RUN-ASC-CHUNK',
      status: 'partial',
      reason: 'budget_reached',
      startedAt: '2026-09-24T00:00:00Z',
      finishedAt: '2026-09-24T06:00:00Z',
    });
    recheckRun({ id: 'SYNTH-RUN-RECHECK-LATEST' });
    const { source, text } = await cpdMeta();
    expect(source.latestRun.id).toBe('SYNTH-RUN-ASC-CHUNK');
    expect(text).not.toContain('SYNTH-RUN-RECHECK-LATEST');
  });

  it('does not move lastCompletedAt, which reports the last collection', async () => {
    broadRun({
      id: 'SYNTH-RUN-ASC-FINISHED-CHUNK',
      status: 'complete',
      reason: 'traversal_complete',
      startedAt: '2026-09-20T00:00:00Z',
      finishedAt: '2026-09-20T06:00:00Z',
    });
    recheckRun({ id: 'SYNTH-RUN-RECHECK-AFTER', finishedAt: '2026-09-25T14:00:00Z' });
    const { source } = await cpdMeta();
    expect(source.lastCompletedAt).toBe('2026-09-20T06:00:00Z');
  });

  it('leaves lastCompletedAt null when only rechecks have ever finished', async () => {
    broadRun({ id: 'SYNTH-RUN-ASC-UNFINISHED', startedAt: '2026-09-01T00:00:00Z' });
    recheckRun({ id: 'SYNTH-RUN-RECHECK-ONLY-FINISH' });
    const { source } = await cpdMeta();
    expect(source.lastCompletedAt).toBeNull();
  });

  it('cannot become a covered type, nor retract one', async () => {
    broadRun({ id: 'SYNTH-RUN-ASC-WITH-TOW', startedAt: '2026-09-01T00:00:00Z' });
    insertRun(handle.db, {
      id: 'SYNTH-RUN-TOW-DONE',
      sourceId: CPD_SOURCE,
      status: 'complete',
      startedAt: '2026-09-22T00:00:00Z',
      finishedAt: '2026-09-22T06:00:00Z',
      reason: 'traversal_complete',
      querySignature: scopedSignature('TOW'),
      cursor: { committed_page: 2883, frontier_date: '2019-01-02' },
    });
    // A recheck that ended partial is the newest run carrying the blank scope. Counted as a
    // run of that scope it would say nothing about TOW either way, but counted as the latest
    // *broad* run it would replace the coverage run — so check both claims survive it.
    recheckRun({
      id: 'SYNTH-RUN-RECHECK-PARTIAL',
      status: 'partial',
      reason: 'interrupted',
      cursor: recheckCursor({
        totals: { dates: 1, new: 0, pages: 2, verified: 0, unverified: 1 },
      }),
    });
    const { source } = await cpdMeta();
    expect(source.backfill.coveredTypes).toEqual(['TOW']);
    expect(source.status).toBe('importing');
    expect(source.latestRun.id).toBe('SYNTH-RUN-TOW-DONE');
    // A scoped pass is still a collection, so it is still the last completion reported.
    expect(source.lastCompletedAt).toBe('2026-09-22T06:00:00Z');
  });

  it('is not the fallback coverage run when nothing else has ever run', async () => {
    // Only a recheck in the ledger is the same as no run at all: the rows are there, but
    // nothing has claimed to collect the source, so the fallback must not promote it.
    recheckRun({ id: 'SYNTH-RUN-RECHECK-ALONE' });
    const { source } = await cpdMeta();
    expect(source.status).toBe('partial');
    expect(source.latestRun).toBeNull();
    expect(source.lastCompletedAt).toBeNull();
    expect(source.backfill).toEqual({
      inProgress: false,
      order: null,
      frontierDate: null,
      stage: null,
      coveredTypes: [],
    });
  });

  it('contributes no standing loss of its own', async () => {
    // The recheck records a date it could not read as a per-date status, not as a skipped
    // page, and it is not a traversal whose losses stand. Should a recheck cursor ever carry
    // the collector's keys, they still describe no pass over the source.
    broadRun({ id: 'SYNTH-RUN-ASC-CLEAN', startedAt: '2026-09-01T00:00:00Z' });
    recheckRun({
      id: 'SYNTH-RUN-RECHECK-SKIPS',
      cursor: recheckCursor({
        skipped_pages: [{ page: 1181, after_date: '2023-05-13', at: '2026-09-25T13:00:00Z' }],
        replay_unreadable: 2,
      }),
    });
    const { warnings } = await cpdMeta();
    expect(warnings).not.toMatch(/could not be read/);
  });

  it('keeps the public shape unchanged', async () => {
    broadRun({ id: 'SYNTH-RUN-ASC-SHAPE', startedAt: '2026-09-01T00:00:00Z' });
    recheckRun({ id: 'SYNTH-RUN-RECHECK-SHAPE' });
    const { source, text } = await cpdMeta();
    expect(Object.keys(source).sort()).toEqual(
      [
        'analyticsCount',
        'backfill',
        'count',
        'coverage',
        'coverageRun',
        'freshnessTtlSeconds',
        'id',
        'lastCompletedAt',
        'lastCompletedRun',
        'lastUpdated',
        'latestRun',
        'loadedDateRange',
        'mapped',
        'name',
        'staleCount',
        'status',
        'undated',
        'unmapped',
        'url',
      ].sort(),
    );
    // Nothing of the recheck travels: not its id, not its marker, not its per-date record.
    // ('unverified' is deliberately absent from this list: the source's own coverage blurb
    // already calls Find My Car's retention unverified.)
    for (const key of ['SYNTH-RUN-RECHECK-SHAPE', 'recheck', 'first_page', 'held_after', 'held_before']) {
      expect(text, `meta leaked ${key}`).not.toContain(key);
    }
  });
});

describe('only a genuine recheck marker excludes a run', () => {
  const included: Array<[string, Record<string, unknown> | string]> = [
    ['a signature that will not parse at all', 'not json at all'],
    ['a mode that names something else', { ...broadSignature('ASC'), mode: 'traverse' }],
    ['a mode that is not a string', { ...broadSignature('ASC'), mode: true }],
    ['a mode nested where nothing reads it', { ...broadSignature('ASC'), cursor: { mode: 'recheck' } }],
  ];

  for (const [label, signature] of included) {
    it(`still reads ${label} as a run of the source`, async () => {
      // An unreadable or unexpected signature reads as the broad scope, as it always has:
      // that understates coverage, where treating it as a recheck would hide a real run.
      insertRun(handle.db, {
        id: 'SYNTH-RUN-NOT-RECHECK',
        sourceId: CPD_SOURCE,
        status: 'running',
        startedAt: NOW(),
        heartbeatAt: NOW(),
        querySignature: signature,
        cursor: liveCursor(),
      });
      const { source } = await cpdMeta();
      expect(source.status).toBe('importing');
      expect(source.latestRun.id).toBe('SYNTH-RUN-NOT-RECHECK');
    });
  }

  it('answers normally when a recheck run holds a malformed cursor', async () => {
    broadRun({ id: 'SYNTH-RUN-ASC-BESIDE-BAD', startedAt: '2026-09-01T00:00:00Z' });
    recheckRun({ id: 'SYNTH-RUN-RECHECK-BAD-CURSOR', cursor: '{"dates": {"2023-05-13": ' });
    const { source } = await cpdMeta();
    expect(source.status).toBe('importing');
    expect(source.backfill.frontierDate).toBe('2024-12-01');
  });
});

describe('dates a re-read could not verify are disclosed, in aggregate', () => {
  const record = (extra: Record<string, unknown>) => ({ attempts: 1, ...extra });

  it('lists every attempted date no re-read verified', async () => {
    broadRun({ id: 'SYNTH-RUN-ASC-REREAD' });
    recheckRun({
      id: 'SYNTH-RUN-RECHECK-OPEN',
      cursor: recheckCursor({
        dates: {
          '2023-05-13': record({ status: 'verified' }),
          '2023-06-02': record({ status: 'unreadable', attempts: 2 }),
          '2023-07-19': record({}),
        },
      }),
    });
    const { warnings, text } = await cpdMeta();
    expect(warnings).toContain('Of the 3 tow dates re-read to check for that, 2 have not been verified: 2023-06-02 and 2023-07-19.');
    for (const key of ['SYNTH-RUN-RECHECK-OPEN', 'recheck', 'first_page', 'held_before', 'held_after']) {
      expect(warnings, `warning leaked ${key}`).not.toContain(key);
    }
    expect(text).not.toContain('SYNTH-RUN-RECHECK-OPEN');
  });

  for (const order of ['unreadable first', 'verified first'] as const) {
    it(`closes a date any run verified (${order})`, async () => {
      const bad = { dates: { '2023-06-02': record({ status: 'unreadable' }) } };
      const good = { dates: { '2023-06-02': record({ status: 'verified' }) } };
      const [first, second] = order === 'unreadable first' ? [bad, good] : [good, bad];
      recheckRun({ id: 'SYNTH-RUN-RECHECK-A', startedAt: '2026-09-25T10:00:00Z', cursor: first });
      recheckRun({ id: 'SYNTH-RUN-RECHECK-B', startedAt: '2026-09-26T10:00:00Z', cursor: second });
      const { warnings } = await cpdMeta();
      expect(warnings).not.toMatch(/have not been verified|has not been verified/);
    });
  }

  it('says nothing for the default fixture', async () => {
    recheckRun({ id: 'SYNTH-RUN-RECHECK-DEFAULT' });
    const { warnings } = await cpdMeta();
    expect(warnings).not.toMatch(/not been verified/);
  });

  it('ignores junk and still answers', async () => {
    recheckRun({ id: 'SYNTH-RUN-RECHECK-ARRAY', cursor: { dates: ['2023-06-02'] } });
    recheckRun({ id: 'SYNTH-RUN-RECHECK-STRING', cursor: { dates: { '2023-06-03': 'unreadable' } } });
    recheckRun({ id: 'SYNTH-RUN-RECHECK-BADKEY', cursor: { dates: { '2023-02-30': record({ status: 'unreadable' }) } } });
    recheckRun({ id: 'SYNTH-RUN-RECHECK-TRUNC', cursor: '{"dates": ' });
    const first = await cpdMeta();
    expect(first.warnings).not.toMatch(/not been verified/);
    await server!.close();
    server = null;
    recheckRun({
      id: 'SYNTH-RUN-RECHECK-GOOD',
      startedAt: '2026-09-27T10:00:00Z',
      cursor: { dates: { '2023-06-02': record({ status: 'unreadable' }) } },
    });
    const { warnings } = await cpdMeta();
    expect(warnings).toContain('Of the 1 tow date re-read to check for that, 1 has not been verified: 2023-06-02.');
  });

  it('does not parse a run that is not a re-read', async () => {
    // A broad run whose cursor happens to hold a `dates` map is not a re-read.
    broadRun({ id: 'SYNTH-RUN-ASC-DATES', cursor: liveCursor({ dates: { '2023-06-02': record({ status: 'unreadable' }) } }) });
    const { warnings } = await cpdMeta();
    expect(warnings).not.toMatch(/not been verified/);
  });

  it('stays out of another source\'s warnings', async () => {
    recheckRun({ id: 'SYNTH-RUN-RECHECK-OPEN2', cursor: { dates: { '2023-06-02': record({ status: 'unreadable' }) } } });
    server = await startServer(handle.db, testConfig(handle.file));
    const { body } = await getJson(server, `/api/summary?source=${CRIME_SOURCE}`);
    expect(body.warnings.join(' ')).not.toMatch(/not been verified/);
  });
});
