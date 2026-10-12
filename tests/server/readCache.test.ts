import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DatabaseSync } from 'node:sqlite';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { ReadCache, isMemoizable } from '../../server/cache';
import { all, readSnapshot } from '../../server/db';
import { buildWhere, totals } from '../../server/query';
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

/** Synthetic fixtures only: invented streets, cases and identifiers. */

const URLS = [
  '/api/meta',
  '/api/summary',
  '/api/summary?view=records',
  '/api/summary?types=TOW',
  '/api/summary?types=STLVEH',
  '/api/summary?types=',
  '/api/summary?types=STLVEH&from=2026-01-01&to=2026-12-31',
  '/api/summary?q=EXAMPLE',
  `/api/summary?source=${CPD_SOURCE}`,
  `/api/summary?sources=${CRIME_SOURCE}`,
  '/api/summary?sources=',
  '/api/summary?locations=source,block-centroid',
  '/api/summary?dated=known',
  '/api/summary?dated=unknown',
  '/api/analysis',
  '/api/analysis?view=records',
  `/api/analysis?sources=${CPD_SOURCE}`,
  '/api/analysis?sources=',
  '/api/analysis?locations=unmapped',
  '/api/analysis?dated=unknown',
  '/api/events',
  '/api/events?view=records&limit=2&offset=1',
  '/api/events?view=records&limit=2&offset=0',
  '/api/events?types=TOW',
  '/api/map',
  '/api/map?view=records',
  '/api/map?mode=heatmap',
  '/api/map?mode=heatmap&cell=0.01',
  '/api/map?mode=clusters',
  '/api/map?mode=clusters&zoom=14',
  `/api/map?source=${CRIME_SOURCE}`,
  '/api/geography',
  '/api/geography?scheme=community',
  '/api/summary?areas=1&areaScheme=police',
  '/api/summary?areas=1,2,12&areaScheme=police',
  '/api/summary?areas=31&areaScheme=police',
  '/api/summary?areas=&areaScheme=police',
  '/api/summary?areas=1&areaScheme=community',
  '/api/analysis?areas=1&areaScheme=police',
  '/api/events?areas=1&areaScheme=police',
  '/api/map?mode=districts&scheme=police',
  '/api/map?mode=districts&scheme=community',
  '/api/map?mode=districts&scheme=police&areas=1&areaScheme=police',
  '/api/map?mode=districts&scheme=community&areas=1&areaScheme=police',
];

let handle: ReturnType<typeof createTestDb>;
let cached: RunningServer | undefined;
let plain: RunningServer | undefined;
let cache: ReadCache;

function seed(db: DatabaseSync, suffix = ''): void {
  insertEvent(db, {
    sourceId: CRIME_SOURCE,
    rowKey: `SYNTH-RC-CRIME-1${suffix}`,
    recordType: 'STLVEH',
    occurredAt: '2026-03-02T08:30:00',
    block: '008XX S EXAMPLE ST',
    latitude: 41.87,
    longitude: -87.72,
    locationMethod: 'source',
    caseKey: `SYNTHCASE-RC-1${suffix}`,
  });
  insertEvent(db, {
    sourceId: CPD_SOURCE,
    rowKey: `SYNTH-RC-CPD-STL${suffix}`,
    recordType: 'STLVEH',
    block: '008XX S EXAMPLE ST',
    caseKey: `SYNTHCASE-RC-1${suffix}`,
  });
  insertEvent(db, {
    sourceId: CPD_SOURCE,
    rowKey: `SYNTH-RC-CPD-TOW${suffix}`,
    recordType: 'TOW',
    occurredAt: '2026-04-05',
    block: '033XX W MADEUP RD',
    latitude: 41.9,
    longitude: -87.7,
    locationMethod: 'block-centroid',
  });
}

async function expectSameAsUncached(urls: readonly string[] = URLS): Promise<void> {
  for (const url of urls) {
    const [a, b] = [await getJson(cached!, url), await getJson(plain!, url)];
    expect(a.status, url).toBe(b.status);
    expect(a.text, url).toBe(b.text);
  }
}

async function startBoth(overrides = {}, limits?: ConstructorParameters<typeof ReadCache>[1]) {
  cache = new ReadCache(handle.db, limits);
  cached = await startServer(handle.db, testConfig(handle.file, overrides), { readCache: cache });
  plain = await startServer(handle.db, testConfig(handle.file, overrides), { readCache: false });
}

beforeEach(() => {
  handle = createTestDb();
});

afterEach(async () => {
  vi.useRealTimers();
  await cached?.close();
  await plain?.close();
  cached = plain = undefined;
  handle.cleanup();
});

describe('read cache invalidation', () => {
  it('serves a commit made by another connection on the very next request', async () => {
    seed(handle.db);
    await startBoth();
    const before = (await getJson(cached!, '/api/meta')).body;
    for (const url of URLS) await getJson(cached!, url); // everything memoized
    expect(cache.stats().hits).toBeGreaterThan(0);

    const other = new DatabaseSync(handle.file);
    other.exec('PRAGMA busy_timeout = 2000');
    seed(other, '-OTHER');
    other.close();

    const after = (await getJson(cached!, '/api/meta')).body;
    expect(after.total).toBe(before.total + 2);
    await expectSameAsUncached();
  });

  it("serves this connection's own inserts, updates and deletes", async () => {
    seed(handle.db);
    await startBoth();
    for (const url of URLS) await getJson(cached!, url);

    seed(handle.db, '-SELF');
    await expectSameAsUncached();
    handle.db.exec("UPDATE event_case_keys SET case_key = 'SYNTHCASE-RC-NOMATCH' WHERE case_key = 'SYNTHCASE-RC-1-SELF'");
    await expectSameAsUncached();
    handle.db.exec("DELETE FROM events WHERE record_type = 'TOW'");
    await expectSameAsUncached();
    expect((await getJson(cached!, '/api/summary?types=TOW')).body.total).toBe(0);
  });

  it('sees a schema change that moves no rows', async () => {
    seed(handle.db);
    await startBoth();
    const before = (await getJson(cached!, '/api/summary')).body;
    expect(before.counting.suppressed).toBe(1);
    // Renaming the private match table away leaves every row in place but unlinks the match.
    handle.db.exec('ALTER TABLE event_case_keys RENAME TO event_case_keys_parked');
    handle.db.exec('CREATE TABLE event_case_keys (event_id INTEGER PRIMARY KEY, case_key TEXT NOT NULL)');
    const after = (await getJson(cached!, '/api/summary')).body;
    expect(after.counting.suppressed).toBe(0);
    expect(after.total).toBe(before.total + 1);
    await expectSameAsUncached();
  });

  it('keeps every filter combination apart', async () => {
    seed(handle.db);
    await startBoth();
    await expectSameAsUncached(URLS);
    await expectSameAsUncached([...URLS].reverse());
    const tow = (await getJson(cached!, '/api/summary?types=TOW')).body.total;
    const stl = (await getJson(cached!, '/api/summary?types=STLVEH')).body.total;
    expect([tow, stl]).toEqual([1, 1]);
  });

  it('pins one snapshot per request and labels the memo with it', async () => {
    seed(handle.db);
    const memo = new ReadCache(handle.db);
    const where = buildWhere({ types: null, from: null, to: null, q: null, source: null, view: 'records' }, 'records');
    const other = new DatabaseSync(handle.file);
    const first = readSnapshot(handle.db, () => totals(handle.db, where).total, memo);
    const during = readSnapshot(
      handle.db,
      () => {
        seed(other, '-MID'); // commits while this request's snapshot is open
        return totals(handle.db, where).total;
      },
      memo,
    );
    const next = readSnapshot(handle.db, () => totals(handle.db, where).total, memo);
    other.close();
    expect(during).toBe(first);
    expect(next).toBe(first + 3);
  });

  it('invalidates area selections and district maps when coordinates cross an area boundary', async () => {
    // Seed an event in Police District 1 / Community 32 (Loop: 41.88, -87.63)
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey: 'SYNTH-RC-BOUNDARY-CROSS',
      recordType: 'STLVEH',
      occurredAt: '2026-05-10T10:00:00',
      block: '001XX S SYNTH LOOP AVE',
      latitude: 41.88,
      longitude: -87.63,
      locationMethod: 'source',
    });
    await startBoth();

    // Warm the read cache on area-filtered and district-map endpoints
    const d1Before = (await getJson(cached!, '/api/summary?areas=1&areaScheme=police')).body;
    const c1Before = (await getJson(cached!, '/api/summary?areas=1&areaScheme=community')).body;
    expect(d1Before.total).toBe(1);
    expect(c1Before.total).toBe(0);
    await expectSameAsUncached();

    // Own-connection update moves coordinate across boundary into Rogers Park (District 24 / Community 1: 42.01, -87.67)
    handle.db.exec(
      "UPDATE events SET latitude = 42.01, longitude = -87.67 WHERE source_row_key = 'SYNTH-RC-BOUNDARY-CROSS'",
    );
    const d1AfterOwn = (await getJson(cached!, '/api/summary?areas=1&areaScheme=police')).body;
    const c1AfterOwn = (await getJson(cached!, '/api/summary?areas=1&areaScheme=community')).body;
    expect(d1AfterOwn.total).toBe(0);
    expect(c1AfterOwn.total).toBe(1);
    await expectSameAsUncached();

    // External connection moves coordinate outside Chicago (42.50, -87.60)
    const other = new DatabaseSync(handle.file);
    other.exec('PRAGMA busy_timeout = 2000');
    other.exec(
      "UPDATE events SET latitude = 42.50, longitude = -87.60 WHERE source_row_key = 'SYNTH-RC-BOUNDARY-CROSS'",
    );
    other.close();

    const c1AfterExt = (await getJson(cached!, '/api/summary?areas=1&areaScheme=community')).body;
    const districtsAfterExt = (
      await getJson(cached!, '/api/map?mode=districts&scheme=police')
    ).body;
    expect(c1AfterExt.total).toBe(0);
    expect(districtsAfterExt.geography.assigned).toBe(0);
    expect(districtsAfterExt.geography.outside).toBe(1);
    await expectSameAsUncached();
  });
});

describe('read cache and the clock', () => {
  it('expires observations on the request after the TTL passes, and back again', async () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-09-20T12:00:00Z'));
    insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: 'SYNTH-RC-TTL',
      recordType: 'TOW',
      occurredAt: '2026-09-19',
      block: '044XX S NOWHERE AVE',
      latitude: 41.81,
      longitude: -87.69,
      locationMethod: 'block-centroid',
      lastSeenAt: '2026-09-20T11:30:00Z',
    });
    await startBoth({ cpdFreshnessTtlSeconds: 3600 });
    const read = async () => ({
      meta: (await getJson(cached!, '/api/meta')).body,
      event: (await getJson(cached!, '/api/events')).body.events[0],
      point: (await getJson(cached!, '/api/map')).body.points[0],
    });

    let r = await read();
    expect(r.meta.sources.find((s: any) => s.id === CPD_SOURCE).staleCount).toBe(0);
    expect([r.event.freshness, r.point.freshness]).toEqual(['recent_observation', 'recent_observation']);
    await expectSameAsUncached();

    vi.setSystemTime(new Date('2026-09-20T12:30:01Z')); // 1 s past the window
    r = await read();
    expect(r.meta.sources.find((s: any) => s.id === CPD_SOURCE).staleCount).toBe(1);
    expect([r.event.freshness, r.point.freshness]).toEqual(['stale', 'stale']);
    expect(r.meta.warnings.join(' ')).toMatch(/labelled stale/);
    await expectSameAsUncached();

    vi.setSystemTime(new Date('2026-09-20T12:00:00Z')); // the clock steps back
    r = await read();
    expect(r.meta.sources.find((s: any) => s.id === CPD_SOURCE).staleCount).toBe(0);
    await expectSameAsUncached();
  });

  it('turns a quiet running run into an interrupted partial one without any write', async () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-09-20T12:00:00Z'));
    seed(handle.db);
    insertRun(handle.db, {
      id: 'synthetic-run-rc',
      sourceId: CPD_SOURCE,
      status: 'running',
      startedAt: '2026-09-20T11:00:00Z',
      heartbeatAt: '2026-09-20T11:59:00Z',
      querySignature: { record_type: '', sortdir: 'ASC' },
      cursor: { frontier_date: '2026-04-05' },
    });
    await startBoth({ runStaleSeconds: 900 });
    let cpd = (await getJson(cached!, '/api/meta')).body.sources.find((s: any) => s.id === CPD_SOURCE);
    expect([cpd.status, cpd.latestRun.status]).toEqual(['importing', 'running']);

    vi.setSystemTime(new Date('2026-09-20T12:14:01Z')); // heartbeat now 15 min 1 s old
    cpd = (await getJson(cached!, '/api/meta')).body.sources.find((s: any) => s.id === CPD_SOURCE);
    expect([cpd.status, cpd.latestRun.status, cpd.latestRun.reason]).toEqual(['partial', 'partial', 'interrupted']);
    await expectSameAsUncached();
  });

  it('extends monthly buckets when the Chicago month turns', async () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-11-01T04:59:00Z')); // 2026-10-31 23:59 in Chicago (CDT)
    insertEvent(handle.db, { sourceId: CRIME_SOURCE, rowKey: 'SYNTH-RC-OCT', recordType: 'STLVEH', occurredAt: '2026-10-15T10:00:00' });
    insertEvent(handle.db, { sourceId: CRIME_SOURCE, rowKey: 'SYNTH-RC-NOV', recordType: 'STLVEH', occurredAt: '2026-11-01T00:00:10' });
    await startBoth();
    let monthly = (await getJson(cached!, '/api/summary')).body.monthly;
    expect(monthly.at(-1)).toEqual({ month: '2026-10', count: 1 });
    let analysisMonthly = (await getJson(cached!, '/api/analysis')).body.monthly;
    expect(analysisMonthly.to).toBe('2026-10');
    expect(analysisMonthly.included).toBe(1);
    expect(analysisMonthly.excludedOutsideRange).toBe(1);

    vi.setSystemTime(new Date('2026-11-01T05:00:30Z')); // 2026-11-01 00:00:30 in Chicago
    monthly = (await getJson(cached!, '/api/summary')).body.monthly;
    expect(monthly.at(-1)).toEqual({ month: '2026-11', count: 1 });
    analysisMonthly = (await getJson(cached!, '/api/analysis')).body.monthly;
    expect(analysisMonthly.to).toBe('2026-11');
    expect(analysisMonthly.included).toBe(2);
    expect(analysisMonthly.excludedOutsideRange).toBe(0);
    await expectSameAsUncached();
  });
});

describe('read cache bounds', () => {
  it('never holds more than its limits under a flood of distinct queries', async () => {
    seed(handle.db);
    await startBoth({}, { maxEntries: 8, maxBytes: 64 * 1024, maxEntryBytes: 16 * 1024 });
    for (let i = 0; i < 40; i++) {
      const url = `/api/events?q=SYNTH${i}`;
      const [a, b] = [await getJson(cached!, url), await getJson(plain!, url)];
      expect(a.text).toBe(b.text);
      const stats = cache.stats();
      expect(stats.entries).toBeLessThanOrEqual(8);
      expect(stats.bytes).toBeLessThanOrEqual(64 * 1024);
    }
    expect(cache.stats().evictions).toBeGreaterThan(0);
    await expectSameAsUncached();
  });

  it('hands out frozen rows, skips oversize results and never memoizes clock-reading SQL', () => {
    seed(handle.db);
    const memo = new ReadCache(handle.db, { maxEntries: 4, maxBytes: 1 << 20, maxEntryBytes: 2000 });
    const rows = readSnapshot(handle.db, () => all(handle.db, 'SELECT id, record_type FROM events ORDER BY id'), memo);
    expect(Object.isFrozen(rows) && Object.isFrozen(rows[0])).toBe(true);
    expect(() => {
      (rows[0] as Record<string, unknown>).record_type = 'X';
    }).toThrow(TypeError);
    readSnapshot(handle.db, () => all(handle.db, 'SELECT * FROM events'), memo); // over 2000 estimated bytes
    expect(memo.stats().oversize).toBe(1);
    const blob = readSnapshot(handle.db, () => all(handle.db, "SELECT x'00ff' AS b"), memo);
    expect(blob[0].b).toBeInstanceOf(Uint8Array);
    expect(memo.stats().uncacheable).toBe(1);
    expect(isMemoizable("SELECT datetime('now') AS t")).toBe(false);
    expect(isMemoizable('SELECT random() AS r')).toBe(false);
    expect(isMemoizable('SELECT COUNT(*) AS c FROM events e WHERE e.occurred_date IS NOT NULL')).toBe(true);
    expect(isMemoizable('PRAGMA data_version')).toBe(false);
    expect(isMemoizable("UPDATE events SET block = 'X'")).toBe(false);
  });
});

describe('read cache hardening', () => {
  it('serves a commit made by a separate OS process on the next request', async () => {
    seed(handle.db);
    await startBoth();
    for (const url of URLS) await getJson(cached!, url);
    const child = spawnSync(
      process.execPath,
      [
        '-e',
        `const { DatabaseSync } = require('node:sqlite');
         const d = new DatabaseSync(process.argv[1]);
         d.exec('PRAGMA busy_timeout = 2000');
         d.exec("UPDATE events SET block = '999XX N CHILDPROC ST' WHERE record_type = 'TOW'");
         d.close();`,
        handle.file,
      ],
      { encoding: 'utf8' },
    );
    expect(child.status, child.stderr).toBe(0);
    const after = await getJson(cached!, '/api/events?types=TOW');
    expect(after.text).toContain('CHILDPROC');
    await expectSameAsUncached();
  });

  it('does not conflate parameters that JSON.stringify collapses', () => {
    const memo = new ReadCache(handle.db);
    const sql = 'SELECT ? IS NULL AS nul';
    const run = (p: unknown) => readSnapshot(handle.db, () => all(handle.db, sql, [p]), memo);
    expect(run(null)[0].nul).toBe(1);
    expect(run(0)[0].nul).toBe(0);
    expect(memo.stats().entries).toBe(2);
    readSnapshot(handle.db, () => all(handle.db, 'SELECT ? AS v', [0]), memo);
    readSnapshot(handle.db, () => all(handle.db, 'SELECT ? AS v', [-0]), memo);
    readSnapshot(handle.db, () => all(handle.db, 'SELECT ? AS v', [Number.NaN]).length, memo);
    expect(memo.stats().entries).toBe(5);
  });

  it('rejects an asynchronous snapshot callback and releases the memo', () => {
    const memo = new ReadCache(handle.db);
    expect(() => readSnapshot(handle.db, () => Promise.resolve(1), memo)).toThrow(/synchronous/);
    expect(() => handle.db.exec('BEGIN')).not.toThrow(); // transaction was rolled back
    handle.db.exec('ROLLBACK');
    expect(all(handle.db, 'SELECT 1 AS x')).toHaveLength(1);
  });

  it('keeps clock-derived parameters out of the memoized all()/get() path', () => {
    // Convention guard: a statement bound to a Date-derived value changes every second and would
    // flood the memo. Such statements must use allFresh/getFresh (see server/meta.ts staleCountAt).
    const dir = path.resolve(__dirname, '../../server');
    const offenders: string[] = [];
    for (const name of fs.readdirSync(dir).filter((f) => f.endsWith('.ts') && f !== 'db.ts' && f !== 'cache.ts')) {
      const lines = fs.readFileSync(path.join(dir, name), 'utf8').split('\n');
      lines.forEach((line, i) => {
        if (/(?<![A-Za-z.])(?:all|get)\(db,/.test(line) && /cutoff|Date\b|nowMs|\bnow\b|toISOString/.test(line)) {
          offenders.push(`${name}:${i + 1}: ${line.trim()}`);
        }
      });
    }
    expect(offenders).toEqual([]);
  });
});
