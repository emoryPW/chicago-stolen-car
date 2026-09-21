import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import type { DatabaseSync } from 'node:sqlite';
import {
  CPD_SOURCE,
  CRIME_SOURCE,
  createTestDb,
  getJson,
  insertEvent,
  startServer,
  testConfig,
  type RunningServer,
} from './helpers';

/** Synthetic fixture set. Streets, cases and identifiers are invented. */
function seed(db: DatabaseSync): void {
  insertEvent(db, {
    sourceId: CRIME_SOURCE,
    rowKey: 'SYNTH-CRIME-1',
    recordType: 'STLVEH',
    occurredAt: '2026-01-15T10:00:00',
    block: '022XX N EXAMPLE AVE',
    latitude: 41.92,
    longitude: -87.8,
    locationMethod: 'source',
    description: 'AUTOMOBILE',
    caseKey: 'SYNTHCASE-1',
  });
  insertEvent(db, {
    sourceId: CRIME_SOURCE,
    rowKey: 'SYNTH-CRIME-2',
    recordType: 'STLVEH',
    occurredAt: '2026-03-02T08:30:00',
    block: '008XX S FICTION ST',
    latitude: 41.87,
    longitude: -87.72,
    locationMethod: 'source',
    description: 'ATTEMPT - AUTOMOBILE',
    caseKey: 'SYNTHCASE-2',
  });
  insertEvent(db, {
    sourceId: CRIME_SOURCE,
    rowKey: 'SYNTH-CRIME-3',
    recordType: 'STLVEH',
    occurredAt: '2024-02-29T12:00:00',
    block: '001XX W TESTAMENT PL',
    description: 'AUTOMOBILE',
    caseKey: 'SYNTHCASE-3',
  });
  insertEvent(db, {
    sourceId: CPD_SOURCE,
    rowKey: 'SYNTH-CPD-TOW-1',
    recordType: 'TOW',
    occurredAt: '2026-03-05',
    block: '033XX W MADEUP RD',
    latitude: 41.9,
    longitude: -87.7,
    locationMethod: 'block-centroid',
    make: 'TSTM',
    year: 2019,
  });
  insertEvent(db, {
    sourceId: CPD_SOURCE,
    rowKey: 'SYNTH-CPD-PVT-1',
    recordType: 'PVTTOW',
    block: '044XX S NOWHERE AVE',
  });
  insertEvent(db, {
    sourceId: CPD_SOURCE,
    rowKey: 'SYNTH-CPD-STL-MATCHED',
    recordType: 'STLVEH',
    block: '022XX N EXAMPLE AVE',
    caseKey: 'SYNTHCASE-1',
  });
  insertEvent(db, {
    sourceId: CPD_SOURCE,
    rowKey: 'SYNTH-CPD-STL-UNMATCHED',
    recordType: 'STLVEH',
    block: '055XX W OTHER ST',
    caseKey: 'SYNTHCASE-999',
  });
  insertEvent(db, {
    sourceId: CPD_SOURCE,
    rowKey: 'SYNTH-CPD-UNKNOWN-1',
    recordType: 'XXTEST',
    occurredAt: '2026-04-01',
    block: '066XX N FUTURE CODE AVE',
  });
}

describe('API on an empty database', () => {
  let handle: ReturnType<typeof createTestDb>;
  let server: RunningServer;

  beforeAll(async () => {
    handle = createTestDb();
    server = await startServer(handle.db, testConfig(handle.file));
  });
  afterAll(async () => {
    await server.close();
    handle.cleanup();
  });

  it('creates the schema without demo rows', () => {
    const row = handle.db.prepare('SELECT COUNT(*) AS c FROM events').get() as { c: number };
    expect(Number(row.c)).toBe(0);
  });

  it('reports health', async () => {
    const response = await getJson(server, '/api/health');
    expect(response.status).toBe(200);
    expect(response.body).toEqual({ ok: true });
  });

  it('reports honest empty metadata with all known types at zero', async () => {
    const { body } = await getJson(server, '/api/meta');
    expect(body.total).toBe(0);
    expect(body.dateRange).toEqual({ from: null, to: null });
    expect(body.lastUpdated).toBeNull();
    const codes = body.types.map((type: any) => type.code);
    expect(codes).toEqual(expect.arrayContaining(['LSTPLT', 'PVTTOW', 'REPOSS', 'STLPLT', 'STLVEH', 'TOW']));
    expect(body.types.every((type: any) => type.count === 0)).toBe(true);
    expect(body.sources.map((source: any) => source.id)).toEqual([CRIME_SOURCE, CPD_SOURCE]);
    expect(body.sources.map((source: any) => source.status)).toEqual(['not_imported', 'not_imported']);
    expect(body.sources.every((source: any) => source.latestRun === null)).toBe(true);
  });

  it('returns empty summary and map payloads with warnings', async () => {
    const summary = await getJson(server, '/api/summary');
    expect(summary.body.total).toBe(0);
    expect(summary.body.monthly).toEqual([]);
    expect(summary.body.warnings.length).toBeGreaterThan(0);

    const map = await getJson(server, '/api/map?mode=heatmap');
    expect(map.body.total).toBe(0);
    expect(map.body.cells).toEqual([]);
    expect(map.body.cellSize).toBe(0.005);
  });

  it('rejects unknown endpoints under /api', async () => {
    const response = await getJson(server, '/api/nope');
    expect(response.status).toBe(404);
    expect(response.body.error).toBeTypeOf('string');
  });
});

describe('API filtering and counting', () => {
  let handle: ReturnType<typeof createTestDb>;
  let server: RunningServer;

  beforeAll(async () => {
    handle = createTestDb();
    seed(handle.db);
    server = await startServer(handle.db, testConfig(handle.file));
  });
  afterAll(async () => {
    await server.close();
    handle.cleanup();
  });

  it('defaults to the analytics view and suppresses only the matched CPD theft row', async () => {
    const analytics = await getJson(server, '/api/summary');
    expect(analytics.body.total).toBe(7);
    expect(analytics.body.counting).toEqual({ view: 'analytics', unit: 'source_records', suppressed: 1 });

    const records = await getJson(server, '/api/summary?view=records');
    expect(records.body.total).toBe(8);
    expect(records.body.counting.suppressed).toBe(0);
  });

  it('keeps mapped + unmapped equal to total and counts undated separately', async () => {
    const { body } = await getJson(server, '/api/summary?view=records');
    expect(body.mapped + body.unmapped).toBe(body.total);
    expect(body.mapped).toBe(3);
    expect(body.undated).toBe(3);
  });

  it('filters by a single type and by a combination of types', async () => {
    const tow = await getJson(server, '/api/summary?types=TOW');
    expect(tow.body.total).toBe(1);

    const both = await getJson(server, '/api/summary?types=TOW,PVTTOW');
    expect(both.body.total).toBe(2);

    const lowercase = await getJson(server, '/api/summary?types=tow');
    expect(lowercase.body.total).toBe(1);
  });

  it('reports byType for unselected types so a type filter cannot read as an empty database', async () => {
    const counts = async (query: string): Promise<Record<string, number>> => {
      const { body } = await getJson(server, query);
      return Object.fromEntries(body.byType.map((entry: any) => [entry.code, entry.count]));
    };

    const unfiltered = await counts('/api/summary');
    expect(unfiltered).toMatchObject({ STLVEH: 4, TOW: 1, PVTTOW: 1, XXTEST: 1 });

    // Selecting one type must not zero the others: that is what made the sidebar claim the
    // database held no stolen vehicles while it held four.
    const towOnly = await counts('/api/summary?types=TOW');
    expect(towOnly).toEqual(unfiltered);

    // The facet is scoped by every other filter, so it still tracks the date range.
    const oneDay = await counts('/api/summary?types=TOW&from=2026-01-15&to=2026-01-15');
    expect(oneDay).toMatchObject({ STLVEH: 1, TOW: 0 });
  });

  it('treats types= as an explicitly empty selection', async () => {
    const summary = await getJson(server, '/api/summary?types=');
    expect(summary.body.total).toBe(0);
    expect(summary.body.monthly).toEqual([]);
    // The total is zero, but each type still advertises what ticking it would return.
    expect(summary.body.byType).toEqual(
      expect.arrayContaining([{ code: 'STLVEH', count: 4 }, { code: 'TOW', count: 1 }]),
    );

    const events = await getJson(server, '/api/events?types=');
    expect(events.body.total).toBe(0);
    expect(events.body.events).toEqual([]);

    const map = await getJson(server, '/api/map?types=');
    expect(map.body.total).toBe(0);
    expect(map.body.points).toEqual([]);
  });

  it('preserves unknown record type codes', async () => {
    const summary = await getJson(server, '/api/summary?types=XXTEST');
    expect(summary.body.total).toBe(1);
    const meta = await getJson(server, '/api/meta');
    const unknown = meta.body.types.find((type: any) => type.code === 'XXTEST');
    expect(unknown).toMatchObject({ count: 1, confidence: 'unknown' });
  });

  it('applies inclusive date bounds and excludes undated records under them', async () => {
    const january = await getJson(server, '/api/summary?from=2026-01-15&to=2026-01-15');
    expect(january.body.total).toBe(1);
    expect(january.body.undated).toBe(0);

    const quarter = await getJson(server, '/api/summary?from=2026-01-01&to=2026-03-31');
    expect(quarter.body.total).toBe(3);
  });

  it('accepts a real leap day and rejects a fake one', async () => {
    const leap = await getJson(server, '/api/summary?from=2024-02-29&to=2024-02-29');
    expect(leap.status).toBe(200);
    expect(leap.body.total).toBe(1);

    const fake = await getJson(server, '/api/summary?from=2025-02-29');
    expect(fake.status).toBe(400);
    expect(fake.body.error).toMatch(/calendar date/i);
  });

  it('rejects inverted date bounds and malformed dates', async () => {
    expect((await getJson(server, '/api/summary?from=2026-05-01&to=2026-04-01')).status).toBe(400);
    expect((await getJson(server, '/api/summary?from=2026-13-01')).status).toBe(400);
    expect((await getJson(server, '/api/summary?to=20260401')).status).toBe(400);
  });

  it('zero-fills monthly buckets inside the selected bounds', async () => {
    const { body } = await getJson(server, '/api/summary?from=2026-01-01&to=2026-04-30');
    expect(body.monthly).toEqual([
      { month: '2026-01', count: 1 },
      { month: '2026-02', count: 0 },
      { month: '2026-03', count: 2 },
      { month: '2026-04', count: 1 },
    ]);
  });

  it('never assigns undated records to a month', async () => {
    const { body } = await getJson(server, '/api/summary?view=records');
    const monthlyTotal = body.monthly.reduce((sum: number, bucket: any) => sum + bucket.count, 0);
    expect(monthlyTotal).toBe(body.total - body.undated);
  });

  it('searches the normalized block text', async () => {
    const { body } = await getJson(server, '/api/events?q=EXAMPLE&view=records');
    expect(body.total).toBe(2);
    for (const event of body.events) expect(event.block).toContain('EXAMPLE');

    const lowercase = await getJson(server, '/api/events?q=example&view=records');
    expect(lowercase.body.total).toBe(2);
  });

  it('filters by source', async () => {
    const crimes = await getJson(server, `/api/summary?source=${CRIME_SOURCE}`);
    expect(crimes.body.total).toBe(3);
    const cpd = await getJson(server, `/api/summary?source=${CPD_SOURCE}&view=records`);
    expect(cpd.body.total).toBe(5);
  });

  it('rejects invalid parameters instead of guessing', async () => {
    expect((await getJson(server, '/api/summary?view=everything')).status).toBe(400);
    expect((await getJson(server, '/api/summary?source=not-a-source')).status).toBe(400);
    expect((await getJson(server, '/api/summary?types=THIS_CODE_IS_FAR_TOO_LONG')).status).toBe(400);
    expect((await getJson(server, '/api/events?limit=101')).status).toBe(400);
    expect((await getJson(server, '/api/events?limit=-1')).status).toBe(400);
    expect((await getJson(server, '/api/events?offset=abc')).status).toBe(400);
    expect((await getJson(server, '/api/map?mode=cluster')).status).toBe(400);
    expect((await getJson(server, '/api/map?cell=0.9')).status).toBe(400);
    expect((await getJson(server, '/api/map?cell=0.0001')).status).toBe(400);
    expect((await getJson(server, '/api/summary?from=2026-01-01&from=2026-02-01')).status).toBe(400);
  });

  it('resists SQL injection attempts through every string filter', async () => {
    const attempts = [
      "/api/summary?q=' OR 1=1--",
      '/api/summary?q=%25',
      "/api/summary?types=TOW');DROP TABLE events;--",
      "/api/summary?source=chicago-crimes' OR '1'='1",
      '/api/events?view=records;DROP TABLE events',
    ];
    for (const attempt of attempts) {
      const response = await getJson(server, attempt);
      expect(response.status).toBe(400);
    }
    const still = handle.db.prepare('SELECT COUNT(*) AS c FROM events').get() as { c: number };
    expect(Number(still.c)).toBe(8);
  });

  it('paginates deterministically with dated records first and nulls last', async () => {
    const first = await getJson(server, '/api/events?view=records&limit=3&offset=0');
    expect(first.body.total).toBe(8);
    expect(first.body.events.map((event: any) => event.occurredAt)).toEqual([
      '2026-04-01',
      '2026-03-05',
      '2026-03-02T08:30:00',
    ]);

    const last = await getJson(server, '/api/events?view=records&limit=5&offset=5');
    expect(last.body.events.every((event: any) => event.occurredAt === null)).toBe(true);

    const zero = await getJson(server, '/api/events?limit=0');
    expect(zero.body.events).toEqual([]);
    expect(zero.body.total).toBe(7);
  });

  it('labels location methods and keeps unmapped records visible', async () => {
    const { body } = await getJson(server, '/api/events?view=records&limit=100');
    const methods = new Set(body.events.map((event: any) => event.locationMethod));
    expect(methods).toEqual(new Set(['source', 'block-centroid', 'unmapped']));
    for (const event of body.events) {
      if (event.locationMethod === 'unmapped') {
        expect(event.latitude).toBeNull();
        expect(event.longitude).toBeNull();
      }
    }
  });
});
