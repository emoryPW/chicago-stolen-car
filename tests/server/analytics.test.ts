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

let handle: ReturnType<typeof createTestDb>;
let server: RunningServer | null = null;

beforeEach(() => {
  handle = createTestDb();
});

afterEach(async () => {
  if (server) await server.close();
  server = null;
  handle.cleanup();
});

async function start(configOverrides = {}) {
  server = await startServer(handle.db, testConfig(handle.file, configOverrides));
  return server;
}

describe('cross-source suppression', () => {
  it('suppresses a matched CPD theft row before user filters are applied', async () => {
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey: 'SYNTH-CRIME-A',
      recordType: 'STLVEH',
      occurredAt: '2023-05-05T01:00:00',
      block: '010XX N SAMPLE AVE',
      caseKey: 'SYNTHCASE-A',
    });
    insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: 'SYNTH-CPD-A',
      recordType: 'STLVEH',
      occurredAt: '2026-02-02',
      block: '010XX N SAMPLE AVE',
      caseKey: 'SYNTHCASE-A',
    });
    const api = await start();

    // CPD-only view over a window that excludes the crime row entirely.
    const analytics = await getJson(
      api,
      `/api/summary?source=${CPD_SOURCE}&from=2026-01-01&to=2026-12-31`,
    );
    expect(analytics.body.total).toBe(0);
    expect(analytics.body.counting.suppressed).toBe(1);

    const records = await getJson(
      api,
      `/api/summary?source=${CPD_SOURCE}&from=2026-01-01&to=2026-12-31&view=records`,
    );
    expect(records.body.total).toBe(1);
    expect(records.body.counting.suppressed).toBe(0);
  });

  it('labels retained matched rows in records view without exposing the matching key', async () => {
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey: 'SYNTH-CRIME-B',
      recordType: 'STLVEH',
      occurredAt: '2026-02-01T00:00:00',
      block: '010XX N SAMPLE AVE',
      caseKey: 'SYNTHCASE-B',
    });
    insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: 'SYNTH-CPD-B',
      recordType: 'STLVEH',
      block: '010XX N SAMPLE AVE',
      caseKey: 'SYNTHCASE-B',
    });
    const api = await start();

    const { body, text } = await getJson(api, `/api/events?view=records&source=${CPD_SOURCE}`);
    expect(body.events[0].overlap).toBe('matched_crime_case');
    expect(text).not.toContain('SYNTHCASE-B');
    expect(body.warnings.join(' ')).toMatch(/retained/i);
  });

  it('ignores blank case keys and never suppresses tows or the official source', async () => {
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey: 'SYNTH-CRIME-C',
      recordType: 'STLVEH',
      occurredAt: '2026-02-01T00:00:00',
      caseKey: 'SYNTHCASE-C',
    });
    // Same case number, but a tow: tows are never suppressed.
    insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: 'SYNTH-CPD-TOW-C',
      recordType: 'TOW',
      occurredAt: '2026-02-03',
      caseKey: 'SYNTHCASE-C',
    });
    // Theft row with no case number at all.
    insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: 'SYNTH-CPD-STL-NOCASE',
      recordType: 'STLVEH',
      occurredAt: '2026-02-04',
    });
    // Two official rows sharing one case: both are kept.
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey: 'SYNTH-CRIME-C2',
      recordType: 'STLVEH',
      occurredAt: '2026-02-01T00:10:00',
      caseKey: 'SYNTHCASE-C',
    });
    const api = await start();

    const { body } = await getJson(api, '/api/summary');
    expect(body.total).toBe(4);
    expect(body.counting.suppressed).toBe(0);
  });

  it('suppresses every CPD vehicle row sharing one matched case', async () => {
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey: 'SYNTH-CRIME-D',
      recordType: 'STLVEH',
      occurredAt: '2026-02-01T00:00:00',
      caseKey: 'SYNTHCASE-D',
    });
    for (const suffix of ['D1', 'D2']) {
      insertEvent(handle.db, {
        sourceId: CPD_SOURCE,
        rowKey: `SYNTH-CPD-${suffix}`,
        recordType: 'STLVEH',
        occurredAt: '2026-02-02',
        caseKey: 'SYNTHCASE-D',
      });
    }
    const api = await start();
    const { body } = await getJson(api, '/api/summary');
    expect(body.total).toBe(1);
    expect(body.counting.suppressed).toBe(2);
  });

  it('relinks live when a case number is corrected', async () => {
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey: 'SYNTH-CRIME-E',
      recordType: 'STLVEH',
      occurredAt: '2026-02-01T00:00:00',
      caseKey: 'SYNTHCASE-E',
    });
    insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: 'SYNTH-CPD-E',
      recordType: 'STLVEH',
      occurredAt: '2026-02-02',
      caseKey: 'SYNTHCASE-E',
    });
    const api = await start();
    expect((await getJson(api, '/api/summary')).body.total).toBe(1);

    // The official record is corrected to a different case: the CPD row reappears.
    handle.db
      .prepare(
        `UPDATE event_case_keys SET case_key = 'SYNTHCASE-E-CORRECTED'
          WHERE event_id = (SELECT id FROM events WHERE source_row_key = 'SYNTH-CRIME-E')`,
      )
      .run();
    const after = await getJson(api, '/api/summary');
    expect(after.body.total).toBe(2);
    expect(after.body.counting.suppressed).toBe(0);
  });
});

describe('coverage metadata', () => {
  it('derives source status from the run ledger and keeps the last completion', async () => {
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey: 'SYNTH-CRIME-F',
      recordType: 'STLVEH',
      occurredAt: '2026-02-01T00:00:00',
    });
    insertRun(handle.db, {
      id: 'run-complete',
      sourceId: CRIME_SOURCE,
      status: 'complete',
      startedAt: '2026-09-01T00:00:00Z',
      finishedAt: '2026-09-01T01:00:00Z',
      reason: 'traversal_complete',
      pagesCommitted: 3,
      rowsSeen: 30,
    });
    insertRun(handle.db, {
      id: 'run-failed',
      sourceId: CRIME_SOURCE,
      status: 'failed',
      startedAt: '2026-09-02T00:00:00Z',
      finishedAt: '2026-09-02T00:05:00Z',
      reason: 'request_failed',
    });
    const api = await start();

    const { body, text } = await getJson(api, '/api/meta');
    const source = body.sources.find((entry: any) => entry.id === CRIME_SOURCE);
    expect(source.status).toBe('failed');
    expect(source.lastCompletedAt).toBe('2026-09-01T01:00:00Z');
    expect(source.latestRun).toMatchObject({ id: 'run-failed', status: 'failed', reason: 'request_failed' });
    // Replay parameters and cursors stay private.
    expect(text).not.toContain('replay-parameters');
    expect(text).not.toContain('"cursor"');
    expect(body.warnings.join(' ')).toMatch(/partial/i);
  });

  it('keeps the crimes publisher claim apart from what this copy holds', async () => {
    insertEvent(handle.db, { sourceId: CRIME_SOURCE, rowKey: 'SYNTH-CRIME-LAG-1', recordType: 'STLVEH', occurredAt: '2026-02-01T00:00:00' });
    insertEvent(handle.db, { sourceId: CRIME_SOURCE, rowKey: 'SYNTH-CRIME-LAG-2', recordType: 'STLVEH', occurredAt: '2025-12-30T00:00:00' });
    insertRun(handle.db, {
      id: 'run-lag-complete',
      sourceId: CRIME_SOURCE,
      status: 'complete',
      startedAt: '2026-09-01T00:00:00Z',
      finishedAt: '2026-09-01T01:00:00Z',
      reason: 'traversal_complete',
    });
    const api = await start();
    const warnings = (await getJson(api, '/api/meta')).body.warnings.join(' ');
    expect(warnings).toContain('This copy holds reports dated through 2026-02-01, from a load that finished on 2026-09-01 (UTC)');
    expect(warnings).toMatch(/describes the dataset as refreshed daily/);
    expect(warnings).toContain('Crime rows have no freshness window');
    expect(warnings).not.toMatch(/exclude the most recent seven days/);
  });

  it('drops the load clause while no crimes run has completed', async () => {
    insertEvent(handle.db, { sourceId: CRIME_SOURCE, rowKey: 'SYNTH-CRIME-LAG-3', recordType: 'STLVEH', occurredAt: '2026-02-01T00:00:00' });
    const api = await start();
    const warnings = (await getJson(api, '/api/meta')).body.warnings.join(' ');
    expect(warnings).toContain('This copy holds reports dated through 2026-02-01;');
    expect(warnings).not.toContain('from a load');
  });

  it('reports an abandoned running run as an interrupted partial', async () => {
    insertRun(handle.db, {
      id: 'run-abandoned',
      sourceId: CPD_SOURCE,
      status: 'running',
      startedAt: '2020-01-01T00:00:00Z',
      heartbeatAt: '2020-01-01T00:00:00Z',
    });
    const api = await start();
    const { body } = await getJson(api, '/api/meta');
    const source = body.sources.find((entry: any) => entry.id === CPD_SOURCE);
    expect(source.latestRun.status).toBe('partial');
    expect(source.latestRun.reason).toBe('interrupted');
    expect(source.status).toBe('partial');
  });

  it('still reports importing while a run is heartbeating', async () => {
    insertRun(handle.db, {
      id: 'run-live',
      sourceId: CPD_SOURCE,
      status: 'running',
      startedAt: new Date().toISOString().replace(/\.\d{3}Z$/, 'Z'),
      heartbeatAt: new Date().toISOString().replace(/\.\d{3}Z$/, 'Z'),
      // The blank historical traversal: broad scope, ascending by tow date. The ordering
      // claim in the warning is read off this signature, never assumed.
      querySignature: { source: CPD_SOURCE, record_type: '', sortdir: 'ASC', page_size: 20 },
    });
    const api = await start();
    const { body } = await getJson(api, '/api/meta');
    const source = body.sources.find((entry: any) => entry.id === CPD_SOURCE);
    expect(source.status).toBe('importing');
    // An in-flight backfill must say so: counts read mid-traversal are not proportionate to the
    // finished archive, and the oldest-first ordering is why recent tow types look undercounted.
    const warnings = body.warnings.join(' ');
    expect(warnings).toMatch(/still in progress/i);
    expect(warnings).toMatch(/oldest records first/i);
  });

  it('separates raw and analytics contributions per source', async () => {
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey: 'SYNTH-CRIME-G',
      recordType: 'STLVEH',
      occurredAt: '2026-02-01T00:00:00',
      caseKey: 'SYNTHCASE-G',
    });
    insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: 'SYNTH-CPD-G',
      recordType: 'STLVEH',
      caseKey: 'SYNTHCASE-G',
    });
    const api = await start();
    const { body } = await getJson(api, '/api/meta');
    const cpd = body.sources.find((entry: any) => entry.id === CPD_SOURCE);
    expect(cpd.count).toBe(1);
    expect(cpd.analyticsCount).toBe(0);
    expect(cpd.undated).toBe(1);
    expect(cpd.unmapped).toBe(1);
    expect(body.total).toBe(1);
  });
});

describe('observation freshness', () => {
  it('expires observations at read time without any collector run', async () => {
    const old = new Date(Date.now() - 10 * 3600 * 1000).toISOString().replace(/\.\d{3}Z$/, 'Z');
    const now = new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
    insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: 'SYNTH-CPD-STALE',
      recordType: 'TOW',
      occurredAt: '2026-01-02',
      lastSeenAt: old,
    });
    insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: 'SYNTH-CPD-FRESH',
      recordType: 'TOW',
      occurredAt: '2026-01-03',
      lastSeenAt: now,
    });
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey: 'SYNTH-CRIME-H',
      recordType: 'STLVEH',
      occurredAt: '2026-01-04T00:00:00',
      lastSeenAt: old,
    });
    // One hour TTL: the ten-hour-old observation is stale on read.
    const api = await start({ cpdFreshnessTtlSeconds: 3600 });

    const { body } = await getJson(api, '/api/events?view=records&limit=100');
    const byKey = new Map(body.events.map((event: any) => [event.occurredAt, event.freshness]));
    expect(byKey.get('2026-01-02')).toBe('stale');
    expect(byKey.get('2026-01-03')).toBe('recent_observation');
    expect(byKey.get('2026-01-04T00:00:00')).toBe('not_applicable');

    const meta = await getJson(api, '/api/meta');
    const cpd = meta.body.sources.find((entry: any) => entry.id === CPD_SOURCE);
    expect(cpd.freshnessTtlSeconds).toBe(3600);
    expect(cpd.staleCount).toBe(1);
    expect(meta.body.warnings.join(' ')).toMatch(/stale/i);
    expect(meta.body.warnings.join(' ')).toMatch(/observed again only when a collection pass reads it/);
  });
});
