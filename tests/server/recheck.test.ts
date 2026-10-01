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
