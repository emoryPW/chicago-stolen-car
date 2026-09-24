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
 * Coverage reporting for the oldest-first Find My Car traversal.
 *
 * All fixtures are synthetic: invented run ids, invented streets, invented cursors. The
 * shapes mirror the real ledger (a broad ascending traversal plus scoped passes) because
 * that is exactly what the coverage rules have to tell apart.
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

/** A scoped pass over one record type, which covers a narrower population. */
function scopedSignature(recordType: string, sortdir: 'ASC' | 'DESC' = 'DESC'): Record<string, unknown> {
  return { ...broadSignature(sortdir), record_type: recordType };
}

function liveCursor(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    committed_page: 3472,
    frontier_date: '2024-04-09',
    last_page_rows: 20,
    last_page_dated_rows: 20,
    repeats: 14,
    already_held: 6,
    counted_from_page: 1,
    ...overrides,
  };
}

let handle: ReturnType<typeof createTestDb>;
let server: RunningServer | null = null;

beforeEach(() => {
  handle = createTestDb();
  insertEvent(handle.db, {
    sourceId: CPD_SOURCE,
    rowKey: 'SYNTH-CPD-BACKFILL-1',
    recordType: 'TOW',
    occurredAt: '2024-04-08',
    block: '077XX W INVENTED AVE',
  });
});

afterEach(async () => {
  if (server) await server.close();
  server = null;
  handle.cleanup();
});

async function start(): Promise<RunningServer> {
  server = await startServer(handle.db, testConfig(handle.file));
  return server;
}

async function cpdMeta(): Promise<{ source: any; warnings: string; text: string }> {
  const api = await start();
  const { body, text } = await getJson(api, '/api/meta');
  return {
    source: body.sources.find((entry: any) => entry.id === CPD_SOURCE),
    warnings: body.warnings.join(' | '),
    text,
  };
}

function broadRun(run: {
  id: string;
  status: string;
  reason?: string | null;
  startedAt?: string;
  heartbeatAt?: string;
  finishedAt?: string | null;
  sortdir?: 'ASC' | 'DESC';
  cursor?: Record<string, unknown> | string | null;
}): void {
  insertRun(handle.db, {
    id: run.id,
    sourceId: CPD_SOURCE,
    status: run.status,
    startedAt: run.startedAt ?? NOW(),
    heartbeatAt: run.heartbeatAt ?? NOW(),
    finishedAt: run.finishedAt ?? null,
    reason: run.reason ?? null,
    pagesCommitted: 3472,
    rowsSeen: 69440,
    querySignature: broadSignature(run.sortdir ?? 'ASC'),
    cursor: run.cursor === undefined ? liveCursor() : run.cursor,
  });
}

describe('an unfinished oldest-first backfill is always explained', () => {
  it('explains it while the traversal is running', async () => {
    broadRun({ id: 'SYNTH-RUN-ASC-LIVE', status: 'running' });
    const { source, warnings } = await cpdMeta();
    expect(source.status).toBe('importing');
    expect(source.backfill).toMatchObject({
      inProgress: true,
      order: 'oldest_first',
      frontierDate: '2024-04-09',
      coveredTypes: [],
    });
    expect(warnings).toMatch(/has reached 2024-04-09/);
  });

  it('keeps explaining it after a chunk ends failed', async () => {
    // The driver runs the traversal in chunks; one chunk exiting on a source fault does not
    // mean the records after the frontier arrived. This is the case that used to go silent.
    broadRun({
      id: 'SYNTH-RUN-ASC-FAULT',
      status: 'failed',
      reason: 'source_fault',
      finishedAt: NOW(),
    });
    const { source, warnings } = await cpdMeta();
    expect(source.status).toBe('failed');
    expect(source.backfill.inProgress).toBe(true);
    expect(source.latestRun.reason).toBe('source_fault');
    expect(warnings).toMatch(/has reached 2024-04-09/);
  });

  it('keeps explaining it when the heartbeat has gone stale', async () => {
    broadRun({
      id: 'SYNTH-RUN-ASC-STALE',
      status: 'running',
      startedAt: '2020-01-01T00:00:00Z',
      heartbeatAt: '2020-01-01T00:00:00Z',
    });
    const { source, warnings } = await cpdMeta();
    // The stale-heartbeat conversion reports the run as interrupted, and an interrupted
    // oldest-first pass has still not collected the later records.
    expect(source.status).toBe('partial');
    expect(source.latestRun.status).toBe('partial');
    expect(source.backfill.inProgress).toBe(true);
    expect(warnings).toMatch(/has reached 2024-04-09/);
  });

  it('drops the explanation once the traversal completes', async () => {
    broadRun({
      id: 'SYNTH-RUN-ASC-DONE',
      status: 'complete',
      reason: 'traversal_complete',
      finishedAt: NOW(),
      cursor: liveCursor({ frontier_date: '2026-09-20' }),
    });
    const { source, warnings } = await cpdMeta();
    expect(source.status).toBe('ready');
    expect(source.backfill).toMatchObject({
      inProgress: false,
      order: 'oldest_first',
      frontierDate: '2026-09-20',
    });
    expect(warnings).not.toMatch(/historical backfill/i);
    // The standing offset-pagination caveat survives a completed traversal.
    expect(warnings).toMatch(/offset pagination/i);
  });
});

describe('the frontier date is published only when the cursor really holds one', () => {
  const unusable: Array<[string, Record<string, unknown> | string | null]> = [
    ['a legacy cursor from before the frontier existed', { committed_page: 3472 }],
    ['a date that is not a real calendar date', liveCursor({ frontier_date: '2026-02-30' })],
    ['a date with trailing text', liveCursor({ frontier_date: '2024-04-09T00:00:00Z' })],
    ['a non-string frontier', liveCursor({ frontier_date: 20240409 })],
    ['a malformed cursor document', '{"committed_page": 3472, '],
    ['no cursor at all', null],
  ];

  for (const [label, cursor] of unusable) {
    it(`falls back to the undated wording for ${label}`, async () => {
      broadRun({ id: 'SYNTH-RUN-ASC-CURSOR', status: 'running', cursor });
      const { source, warnings } = await cpdMeta();
      expect(source.backfill.inProgress).toBe(true);
      expect(source.backfill.frontierDate).toBeNull();
      expect(warnings).toMatch(/collects oldest records first/);
      expect(warnings).not.toMatch(/has reached/);
    });
  }

  it('answers normally when the signature itself is unreadable', async () => {
    // Unparseable replay material reads as the broad scope: the source keeps a status, and
    // /api/meta must not fail because a future collector wrote something unexpected.
    insertRun(handle.db, {
      id: 'SYNTH-RUN-BAD-SIGNATURE',
      sourceId: CPD_SOURCE,
      status: 'running',
      startedAt: NOW(),
      heartbeatAt: NOW(),
      querySignature: 'not json at all',
      cursor: liveCursor(),
    });
    const { source } = await cpdMeta();
    expect(source.status).toBe('importing');
    // No order can be read, so no oldest-first claim is made.
    expect(source.backfill).toEqual({
      inProgress: false,
      order: null,
      frontierDate: null,
      coveredTypes: [],
    });
  });
});

describe('a scoped pass never stands in for the broad traversal', () => {
  it('leaves the source unfinished when a newer TOW-only run completes', async () => {
    broadRun({ id: 'SYNTH-RUN-ASC-BEHIND', status: 'running', startedAt: '2026-09-01T00:00:00Z' });
    insertRun(handle.db, {
      id: 'SYNTH-RUN-TOW-DONE',
      sourceId: CPD_SOURCE,
      status: 'complete',
      startedAt: '2026-09-22T00:00:00Z',
      finishedAt: '2026-09-22T06:00:00Z',
      reason: 'traversal_complete',
      pagesCommitted: 2883,
      rowsSeen: 57661,
      querySignature: scopedSignature('TOW'),
      cursor: { committed_page: 2883, frontier_date: '2019-01-02' },
    });
    const { source, warnings } = await cpdMeta();

    // latestRun still means the latest run of any scope...
    expect(source.latestRun.id).toBe('SYNTH-RUN-TOW-DONE');
    // ...but a narrower population can never report the source as ready.
    expect(source.status).toBe('importing');
    expect(source.backfill).toMatchObject({
      inProgress: true,
      order: 'oldest_first',
      frontierDate: '2024-04-09',
      coveredTypes: ['TOW'],
    });
    expect(warnings).toMatch(/has reached 2024-04-09/);
    expect(warnings).toMatch(/separate pass over every date has collected Tow records/);
    // The warning used to name municipal tows as the worst case in one sentence and report
    // them collected in the next. Once the TOW pass is done, only the second is true.
    expect(warnings).not.toMatch(/municipal tows \(TOW\) in particular/);
    // Date coverage is not completeness: the scoped pass read the same offset pagination.
    expect(warnings).toMatch(/subject to the same offset-pagination caveat/);
    expect(warnings).not.toMatch(/collected every Tow record/);
  });

  it('still names municipal tows when only another type has been covered', async () => {
    broadRun({ id: 'SYNTH-RUN-ASC-PVT', status: 'running', startedAt: '2026-09-01T00:00:00Z' });
    insertRun(handle.db, {
      id: 'SYNTH-RUN-PVT-DONE',
      sourceId: CPD_SOURCE,
      status: 'complete',
      startedAt: '2026-09-22T00:00:00Z',
      finishedAt: '2026-09-22T08:00:00Z',
      reason: 'traversal_complete',
      querySignature: scopedSignature('PVTTOW'),
    });
    const { source, warnings } = await cpdMeta();
    expect(source.backfill.coveredTypes).toEqual(['PVTTOW']);
    // TOW is still behind the frontier, so it is still the worst case worth naming.
    expect(warnings).toMatch(/municipal tows \(TOW\) in particular/);
    expect(warnings).toMatch(/separate pass over every date has collected Private Tow records/);
  });

  it('does not credit a scoped pass that did not finish its traversal', async () => {
    broadRun({ id: 'SYNTH-RUN-ASC-STILL', status: 'running' });
    insertRun(handle.db, {
      id: 'SYNTH-RUN-TOW-BUDGET',
      sourceId: CPD_SOURCE,
      status: 'partial',
      startedAt: '2026-09-22T00:00:00Z',
      finishedAt: '2026-09-22T00:30:00Z',
      reason: 'budget_reached',
      querySignature: scopedSignature('TOW'),
    });
    const { source, warnings } = await cpdMeta();
    expect(source.backfill.coveredTypes).toEqual([]);
    expect(warnings).not.toMatch(/separate pass over every date/);
  });

  it('falls back to the latest run when no broad traversal has ever run', async () => {
    // A source that has only ever been sampled by type still needs a status; the fallback
    // takes it from the latest run rather than reporting nothing.
    insertRun(handle.db, {
      id: 'SYNTH-RUN-PVT-ONLY',
      sourceId: CPD_SOURCE,
      status: 'partial',
      startedAt: '2026-09-22T00:00:00Z',
      finishedAt: '2026-09-22T00:30:00Z',
      reason: 'budget_reached',
      querySignature: scopedSignature('PVTTOW'),
      cursor: { committed_page: 40, frontier_date: '2026-08-15' },
    });
    const { source } = await cpdMeta();
    expect(source.status).toBe('partial');
    expect(source.backfill).toMatchObject({
      inProgress: false,
      order: 'newest_first',
      frontierDate: '2026-08-15',
      coveredTypes: [],
    });
  });

  it('retracts a covered type when a later run of that scope is unfinished', async () => {
    broadRun({ id: 'SYNTH-RUN-ASC-RETRACT', status: 'running' });
    insertRun(handle.db, {
      id: 'SYNTH-RUN-TOW-OLD-DONE',
      sourceId: CPD_SOURCE,
      status: 'complete',
      startedAt: '2026-09-20T00:00:00Z',
      finishedAt: '2026-09-20T06:00:00Z',
      reason: 'traversal_complete',
      querySignature: scopedSignature('TOW'),
    });
    insertRun(handle.db, {
      id: 'SYNTH-RUN-TOW-RETRY',
      sourceId: CPD_SOURCE,
      status: 'failed',
      startedAt: '2026-09-22T00:00:00Z',
      finishedAt: '2026-09-22T00:10:00Z',
      reason: 'source_fault',
      querySignature: scopedSignature('TOW'),
    });
    const { source } = await cpdMeta();
    expect(source.backfill.coveredTypes).toEqual([]);
  });
});

describe('other traversal shapes make no oldest-first claim', () => {
  it('reports a descending broad sample as newest_first and not in progress', async () => {
    broadRun({
      id: 'SYNTH-RUN-DESC',
      status: 'partial',
      reason: 'budget_reached',
      finishedAt: NOW(),
      sortdir: 'DESC',
      cursor: liveCursor({ frontier_date: '2026-09-18' }),
    });
    const { source, warnings } = await cpdMeta();
    expect(source.backfill).toMatchObject({
      inProgress: false,
      order: 'newest_first',
      frontierDate: '2026-09-18',
    });
    expect(warnings).not.toMatch(/historical backfill/i);
    // The existing partial-coverage wording still covers a bounded sample.
    expect(warnings).toMatch(/explicitly partial/);
  });

  it('leaves the official crime archive untouched', async () => {
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey: 'SYNTH-CRIME-BACKFILL',
      recordType: 'STLVEH',
      occurredAt: '2026-02-01T00:00:00',
    });
    insertRun(handle.db, {
      id: 'SYNTH-RUN-CRIMES',
      sourceId: CRIME_SOURCE,
      status: 'complete',
      startedAt: '2026-09-22T00:00:00Z',
      finishedAt: '2026-09-22T00:20:00Z',
      reason: 'traversal_complete',
      // The crimes signature has no record_type at all: broad scope by absence.
      querySignature: {
        source: CRIME_SOURCE,
        endpoint: 'https://example.invalid/synthetic/crimes.json',
        order: 'id ASC',
        page_size: 5000,
      },
      cursor: { last_id: 14332209 },
    });
    const api = await start();
    const { body } = await getJson(api, '/api/meta');
    const crimes = body.sources.find((entry: any) => entry.id === CRIME_SOURCE);
    expect(crimes.status).toBe('ready');
    expect(crimes.backfill).toEqual({
      inProgress: false,
      order: null,
      frontierDate: null,
      coveredTypes: [],
    });
  });

  it('reports no backfill for a source that has never run', async () => {
    const { source } = await cpdMeta();
    expect(source.status).toBe('partial');
    expect(source.backfill).toEqual({
      inProgress: false,
      order: null,
      frontierDate: null,
      coveredTypes: [],
    });
  });
});

describe('run reasons and cursor privacy', () => {
  it('publishes the two reasons the collector gained', async () => {
    for (const [id, reason] of [
      ['SYNTH-RUN-FAULT', 'source_fault'],
      ['SYNTH-RUN-EMPTY', 'no_results'],
    ] as const) {
      const fresh = createTestDb();
      insertRun(fresh.db, {
        id,
        sourceId: CPD_SOURCE,
        status: 'failed',
        startedAt: '2026-09-22T00:00:00Z',
        finishedAt: '2026-09-22T00:01:00Z',
        reason,
      });
      const api = await startServer(fresh.db, testConfig(fresh.file));
      const { body } = await getJson(api, '/api/meta');
      const source = body.sources.find((entry: any) => entry.id === CPD_SOURCE);
      expect(source.latestRun.reason).toBe(reason);
      await api.close();
      fresh.cleanup();
    }
  });

  it('carries the dated explanation once onto an empty result', async () => {
    // An empty answer is exactly when a reader is most likely to conclude "nothing happened
    // there", so the coverage warning has to survive a selection that matches nothing.
    broadRun({ id: 'SYNTH-RUN-ASC-EMPTY', status: 'running' });
    const api = await start();
    const { body } = await getJson(api, '/api/summary?types=');
    expect(body.total).toBe(0);
    const dated = body.warnings.filter((warning: string) => warning.includes('has reached 2024-04-09'));
    expect(dated).toHaveLength(1);
  });

  it('never serializes the cursor or the signature that produced the frontier', async () => {
    broadRun({ id: 'SYNTH-RUN-ASC-PRIVATE', status: 'running' });
    const { text, source } = await cpdMeta();
    // The frontier date is the only thing the cursor is allowed to contribute.
    expect(source.backfill.frontierDate).toBe('2024-04-09');
    for (const key of [
      'committed_page',
      'last_page_rows',
      'last_page_dated_rows',
      'repeats',
      'already_held',
      'counted_from_page',
      'query_signature',
      'cursor',
      'sortdir',
      'page_size',
      'Results',
    ]) {
      expect(text, `meta leaked ${key}`).not.toContain(key);
    }
  });
});
