import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import {
  CPD_SOURCE,
  createTestDb,
  getJson,
  insertEvent,
  insertRun,
  startServer,
  testConfig,
  type RunningServer,
} from './helpers';

/**
 * Disclosure of results pages the source would not render.
 *
 * Find My Car answers HTTP 500 for any page holding one particular record; the collector
 * skips such a page after a neighbour check and a recheck, and records the skip in its
 * private cursor. /api/meta has to say how much is missing without publishing the cursor.
 *
 * Every fixture is synthetic: invented run ids, invented cursors, invented streets. The
 * cursor shapes mirror the real ones because that is what the parse has to survive.
 */

const NOW = () => new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');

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

/** One entry of the collector's private `skipped_pages` list. */
function skip(page: number, afterDate: string | null): Record<string, unknown> {
  return { page, after_date: afterDate, at: '2026-09-24T11:22:33Z' };
}

function cursor(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    committed_page: 2502,
    frontier_date: '2026-08-03',
    last_page_rows: 20,
    repeats: 3,
    already_held: 1,
    ...overrides,
  };
}

let handle: ReturnType<typeof createTestDb>;
let server: RunningServer | null = null;

beforeEach(() => {
  handle = createTestDb();
  insertEvent(handle.db, {
    sourceId: CPD_SOURCE,
    rowKey: 'SYNTH-CPD-UNREADABLE-1',
    recordType: 'TOW',
    occurredAt: '2026-08-02',
    block: '044XX S FABRICATED BLVD',
  });
});

afterEach(async () => {
  if (server) await server.close();
  server = null;
  handle.cleanup();
});

async function meta(): Promise<{ warnings: string; text: string; body: any }> {
  server = await startServer(handle.db, testConfig(handle.file));
  const { body, text } = await getJson(server, '/api/meta');
  return { warnings: body.warnings.join(' | '), text, body };
}

/** The blank historical traversal, which is also the coverage run. */
function broadRun(run: {
  id: string;
  status?: string;
  reason?: string | null;
  startedAt?: string;
  finishedAt?: string | null;
  cursor?: Record<string, unknown> | string | null;
}): void {
  insertRun(handle.db, {
    id: run.id,
    sourceId: CPD_SOURCE,
    status: run.status ?? 'running',
    startedAt: run.startedAt ?? NOW(),
    heartbeatAt: run.startedAt ?? NOW(),
    finishedAt: run.finishedAt ?? null,
    reason: run.reason ?? null,
    pagesCommitted: 2502,
    rowsSeen: 50040,
    querySignature: broadSignature('ASC'),
    cursor: run.cursor === undefined ? cursor() : run.cursor,
  });
}

describe('a page the source refused to render is disclosed', () => {
  it('names one skipped page, its twenty records and the date it sat near', async () => {
    broadRun({ id: 'SYNTH-RUN-SKIP-ONE', cursor: cursor({ skipped_pages: [skip(2502, '2026-08-03')] }) });
    const { warnings } = await meta();
    expect(warnings).toContain(
      'Find My Car returned a server error for 1 results page that could not be read after ' +
        'repeated attempts, so up to 20 records near 2026-08-03 are missing from this collection.',
    );
  });

  it('counts several skipped pages and lists every date they sat near', async () => {
    broadRun({
      id: 'SYNTH-RUN-SKIP-MANY',
      cursor: cursor({
        skipped_pages: [skip(2502, '2026-08-03'), skip(2731, '2026-08-11'), skip(2904, '2026-08-11')],
      }),
    });
    const { warnings } = await meta();
    // Three pages, sixty records; the repeated date is named once.
    expect(warnings).toMatch(/for 3 results pages that could not be read/);
    expect(warnings).toMatch(/up to 60 records near 2026-08-03 and 2026-08-11 are missing/);
  });

  it('sums the skips of every scope, because each pass is its own collection', async () => {
    broadRun({ id: 'SYNTH-RUN-SKIP-BROAD', startedAt: '2026-09-01T00:00:00Z', cursor: cursor({ skipped_pages: [skip(2502, '2026-08-03')] }) });
    insertRun(handle.db, {
      id: 'SYNTH-RUN-SKIP-TOW',
      sourceId: CPD_SOURCE,
      status: 'complete',
      startedAt: '2026-09-23T00:00:00Z',
      finishedAt: '2026-09-23T06:00:00Z',
      reason: 'traversal_complete',
      querySignature: scopedSignature('TOW'),
      cursor: { committed_page: 386, skipped_pages: [skip(386, '2026-08-03'), skip(512, '2026-07-19')] },
    });
    const { warnings } = await meta();
    expect(warnings).toMatch(/for 3 results pages/);
    expect(warnings).toMatch(/up to 60 records near 2026-07-19 and 2026-08-03 are missing/);
    // Exactly one such sentence, however many runs contributed to it.
    expect(warnings.match(/returned a server error for/g)).toHaveLength(1);
  });

  it('keeps the disclosure after the traversal completes', async () => {
    // Nothing else on a finished traversal still says records are missing, so this must.
    broadRun({
      id: 'SYNTH-RUN-SKIP-DONE',
      status: 'complete',
      reason: 'traversal_complete',
      finishedAt: NOW(),
      cursor: cursor({ frontier_date: '2026-09-23', skipped_pages: [skip(2502, '2026-08-03')] }),
    });
    const { body, warnings } = await meta();
    expect(body.sources.find((entry: any) => entry.id === CPD_SOURCE).status).toBe('ready');
    expect(warnings).not.toMatch(/historical backfill/i);
    expect(warnings).toMatch(/up to 20 records near 2026-08-03 are missing/);
  });

  it('keeps a finished pass’s skips when a later short run of the same scope has none', async () => {
    // A completed TOW pass skipped a page; an operator then ran a one-page TOW sample. The
    // sample is that scope's latest run and skipped nothing, but the hole the finished pass
    // left is still in the database, so the disclosure has to survive the sample.
    broadRun({ id: 'SYNTH-RUN-BROAD-CLEAN', startedAt: '2026-09-01T00:00:00Z' });
    insertRun(handle.db, {
      id: 'SYNTH-RUN-TOW-FINISHED',
      sourceId: CPD_SOURCE,
      status: 'complete',
      startedAt: '2026-09-23T00:00:00Z',
      finishedAt: '2026-09-23T06:00:00Z',
      reason: 'traversal_complete',
      querySignature: scopedSignature('TOW'),
      cursor: { committed_page: 2884, skipped_pages: [skip(386, '2026-08-03')] },
    });
    insertRun(handle.db, {
      id: 'SYNTH-RUN-TOW-SAMPLE',
      sourceId: CPD_SOURCE,
      status: 'partial',
      startedAt: '2026-09-24T00:00:00Z',
      finishedAt: '2026-09-24T00:01:00Z',
      reason: 'budget_reached',
      querySignature: scopedSignature('TOW'),
      cursor: { committed_page: 1 },
    });
    const { warnings } = await meta();
    expect(warnings).toMatch(/up to 20 records near 2026-08-03 are missing/);
  });

  it('discloses a page the source refused to re-read, which was never collected either', async () => {
    // The replayed page is re-fetched because the collector asked for it again, so its rows
    // were committed by an earlier chunk. A page that answers 500 can never have been
    // committed, though, so an unreadable replay means the record that breaks it has shifted
    // onto that page since — it, and whatever moved with it, was never read.
    broadRun({ id: 'SYNTH-RUN-REPLAY-ONLY', cursor: cursor({ replay_unreadable: 1 }) });
    const { warnings } = await meta();
    expect(warnings).toMatch(
      /server error for 1 results page that could not be read after repeated attempts, so up to 20 records are missing/,
    );
  });

  it('counts unreadable replays alongside skipped pages', async () => {
    broadRun({
      id: 'SYNTH-RUN-REPLAY-AND-SKIP',
      cursor: cursor({ replay_unreadable: 2, skipped_pages: [skip(2502, '2026-08-03')] }),
    });
    const { warnings } = await meta();
    expect(warnings).toMatch(/for 3 results pages/);
    expect(warnings).toMatch(/up to 60 records near 2026-08-03 are missing/);
  });

  it('carries the disclosure onto an empty result', async () => {
    broadRun({ id: 'SYNTH-RUN-SKIP-EMPTY', cursor: cursor({ skipped_pages: [skip(2502, '2026-08-03')] }) });
    server = await startServer(handle.db, testConfig(handle.file));
    const { body } = await getJson(server, '/api/summary?types=');
    expect(body.total).toBe(0);
    const disclosed = body.warnings.filter((warning: string) => warning.includes('could not be read'));
    expect(disclosed).toHaveLength(1);
  });
});

describe('nothing is claimed without evidence for it', () => {
  it('says nothing when no run skipped a page', async () => {
    broadRun({ id: 'SYNTH-RUN-NO-SKIPS' });
    const { warnings } = await meta();
    expect(warnings).not.toMatch(/could not be read/);
  });

  it('says nothing for an empty list, which the collector should not write at all', async () => {
    broadRun({ id: 'SYNTH-RUN-EMPTY-LIST', cursor: cursor({ skipped_pages: [] }) });
    const { warnings } = await meta();
    expect(warnings).not.toMatch(/could not be read/);
  });

  it('ignores a superseded older run of the same scope', async () => {
    // The scope was traversed again; the earlier attempt's skips describe a collection that
    // has since been redone, and reporting them would overstate what is missing today.
    broadRun({
      id: 'SYNTH-RUN-TOW-FIRST',
      startedAt: '2026-09-20T00:00:00Z',
      cursor: cursor({ skipped_pages: [skip(2502, '2026-08-03'), skip(2731, '2026-08-11')] }),
    });
    broadRun({ id: 'SYNTH-RUN-TOW-AGAIN', startedAt: '2026-09-23T00:00:00Z' });
    const { warnings } = await meta();
    expect(warnings).not.toMatch(/could not be read/);
  });

  it('counts a skip whose date is unusable, but names no date for it', async () => {
    broadRun({
      id: 'SYNTH-RUN-SKIP-UNDATED',
      cursor: cursor({
        skipped_pages: [
          skip(2502, null),
          // Not a real calendar date, and a date that is not a string at all.
          skip(2731, '2026-02-30'),
          { page: 2904, after_date: 20260803 },
        ],
      }),
    });
    const { warnings } = await meta();
    // A page is missing whether or not its date is legible; the date is simply left out.
    expect(warnings).toMatch(
      /for 3 results pages that could not be read after repeated attempts, so up to 60 records are missing from this collection\./,
    );
    expect(warnings).not.toMatch(/could not be read.*near/);
  });
});

describe('an unreadable cursor never takes /api/meta down', () => {
  const tolerated: Array<[string, Record<string, unknown> | string | null]> = [
    ['a malformed cursor document', '{"skipped_pages": [{"page": 2502}, '],
    ['a cursor that is not an object', '[{"page": 2502}]'],
    ['no cursor at all', null],
    ['a non-list skip record', cursor({ skipped_pages: { page: 2502 } })],
    ['a skip list of scalars', cursor({ skipped_pages: [2502, '2731'] })],
    ['a nested list where an object belongs', cursor({ skipped_pages: [[2502]] })],
    ['a null entry', cursor({ skipped_pages: [null] })],
    ['a non-integer page', cursor({ skipped_pages: [skip(25.5, '2026-08-03')] })],
    ['a page number that is not a number', cursor({ skipped_pages: [{ page: '2502' }] })],
    ['a page number below one', cursor({ skipped_pages: [skip(0, '2026-08-03')] })],
    ['an entry with no page at all', cursor({ skipped_pages: [{ after_date: '2026-08-03' }] })],
    ['a replay counter that is not a number', cursor({ replay_unreadable: 'several' })],
    ['a fractional replay counter', cursor({ replay_unreadable: 1.5 })],
    ['a negative replay counter', cursor({ replay_unreadable: -4 })],
  ];

  for (const [label, planted] of tolerated) {
    it(`answers normally for ${label}`, async () => {
      broadRun({ id: 'SYNTH-RUN-BAD-CURSOR', cursor: planted });
      const { body, warnings } = await meta();
      expect(body.sources.find((entry: any) => entry.id === CPD_SOURCE).status).toBe('importing');
      // Nothing credible was recorded, so nothing is claimed — but the request still answers.
      expect(warnings).not.toMatch(/could not be read/);
    });
  }

  it('reads the credible entries of a list that also holds junk', async () => {
    broadRun({
      id: 'SYNTH-RUN-MIXED-CURSOR',
      cursor: cursor({ skipped_pages: [skip(2502, '2026-08-03'), 'nonsense', { page: null }] }),
    });
    const { warnings } = await meta();
    expect(warnings).toMatch(/for 1 results page .* up to 20 records near 2026-08-03 are missing/);
  });
});

describe('the cursor itself stays private', () => {
  it('publishes the aggregate and none of the keys it came from', async () => {
    broadRun({
      id: 'SYNTH-RUN-SKIP-PRIVATE',
      // The skipped page is deliberately not the committed page: `pagesCommitted` is a public
      // field, so only a different number can show that the skip's own page never travels.
      cursor: cursor({ replay_unreadable: 7, skipped_pages: [skip(2731, '2026-08-03')] }),
    });
    const { text, warnings } = await meta();
    // Seven pages the source would not re-read plus the one skipped outright.
    expect(warnings).toMatch(/for 8 results pages .* up to 160 records near 2026-08-03 are missing/);
    for (const key of [
      'skipped_pages',
      'committed_page',
      'replay_unreadable',
      'after_date',
      'last_page_rows',
      'repeats',
      'already_held',
      'cursor',
      'query_signature',
    ]) {
      expect(text, `meta leaked ${key}`).not.toContain(key);
    }
    // Nor the skipped page number itself, in any field or sentence.
    expect(text).not.toContain('2731');
  });
});
