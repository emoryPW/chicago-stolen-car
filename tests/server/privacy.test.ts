import { afterAll, beforeAll, describe, expect, it } from 'vitest';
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
 * Forbidden strings are fabricated stand-ins for the private material that really exists in
 * the working database: a source row key derived from a VIN, a normalized case number and the
 * private replay parameters of an import run.
 */
const PRIVATE_ROW_KEY = 'SYNTHETIC-VIN-0000000000001';
const PRIVATE_CASE_KEY = 'SYNTHETIC-CASE-0000001';
const FORBIDDEN = [PRIVATE_ROW_KEY, PRIVATE_CASE_KEY, 'replay-parameters', 'POUND', 'source_row_key'];

const PUBLIC_EVENT_KEYS = [
  'id',
  'recordType',
  'occurredAt',
  'block',
  'latitude',
  'longitude',
  'locationMethod',
  'source',
  'description',
  'make',
  'year',
  'lastSeenAt',
  'freshness',
  'overlap',
];

let handle: ReturnType<typeof createTestDb>;
let server: RunningServer;

beforeAll(async () => {
  handle = createTestDb();
  insertEvent(handle.db, {
    sourceId: CPD_SOURCE,
    rowKey: PRIVATE_ROW_KEY,
    recordType: 'STLVEH',
    block: '022XX N EXAMPLE AVE',
    latitude: 41.92,
    longitude: -87.8,
    locationMethod: 'block-centroid',
    make: 'TSTM',
    year: 2018,
    caseKey: PRIVATE_CASE_KEY,
  });
  insertEvent(handle.db, {
    sourceId: CRIME_SOURCE,
    rowKey: 'SYNTH-CRIME-P',
    recordType: 'STLVEH',
    occurredAt: '2026-04-04T04:04:00',
    block: '022XX N EXAMPLE AVE',
    latitude: 41.92,
    longitude: -87.8,
    locationMethod: 'source',
    description: 'AUTOMOBILE',
  });
  insertRun(handle.db, {
    id: 'run-private',
    sourceId: CPD_SOURCE,
    status: 'partial',
    startedAt: '2026-09-19T00:00:00Z',
    finishedAt: '2026-09-19T00:30:00Z',
    reason: 'budget_reached',
    pageBudget: 10,
    pagesCommitted: 10,
    rowsSeen: 200,
  });
  server = await startServer(handle.db, testConfig(handle.file));
});

afterAll(async () => {
  await server.close();
  handle.cleanup();
});

const ENDPOINTS = [
  '/api/meta',
  '/api/summary',
  '/api/summary?view=records',
  '/api/summary?bbox=-87.9,41.8,-87.5,42.0&weekdays=1,6',
  '/api/analysis',
  '/api/analysis?view=records',
  '/api/analysis?bbox=-87.9,41.8,-87.5,42.0&weekdays=1,6',
  '/api/events?view=records&limit=100',
  '/api/events?view=records&bbox=-87.9,41.8,-87.5,42.0&weekdays=1,6',
  '/api/map',
  '/api/map?mode=heatmap',
  '/api/map?mode=clusters',
  '/api/map?mode=clusters&view=records',
  '/api/map?mode=clusters&bbox=-87.9,41.8,-87.5,42.0&weekdays=1,6',
  '/api/health',
  '/api/ready',
];

const PUBLIC_CLUSTER_KEYS = [
  'key',
  'latitude',
  'longitude',
  'count',
  'byType',
  'bySource',
];

const PUBLIC_ANALYSIS_KEYS = [
  'scope',
  'total',
  'mapped',
  'unmapped',
  'dated',
  'undated',
  'dateRange',
  'composition',
  'mapping',
  'monthly',
  'weekday',
  'counting',
  'warnings',
];

describe('public output allowlist', () => {
  it('never serializes private identifiers on any endpoint', async () => {
    for (const endpoint of ENDPOINTS) {
      const { text } = await getJson(server, endpoint);
      for (const forbidden of FORBIDDEN) {
        expect(text, `${endpoint} leaked ${forbidden}`).not.toContain(forbidden);
      }
    }
  });

  it('exposes exactly the contracted event fields', async () => {
    const { body } = await getJson(server, '/api/events?view=records&limit=100');
    expect(body.events.length).toBeGreaterThan(0);
    for (const event of body.events) {
      expect(Object.keys(event).sort()).toEqual([...PUBLIC_EVENT_KEYS].sort());
    }
  });

  it('uses opaque public ids that are not the private row key', async () => {
    const { body } = await getJson(server, '/api/events?view=records&limit=100');
    for (const event of body.events) {
      expect(event.id).not.toContain('SYNTHETIC');
      expect(event.id).toMatch(/^[0-9a-f]{24}$/);
    }
  });

  it('publishes hundred-block geography only', async () => {
    const { body } = await getJson(server, '/api/events?view=records&limit=100');
    for (const event of body.events) {
      if (event.block === null) continue;
      expect(event.block).toMatch(/^\d{3}XX /);
    }
  });

  it('sanitizes error responses', async () => {
    const { status, body, text } = await getJson(server, "/api/summary?q=' OR 1=1--");
    expect(status).toBe(400);
    expect(Object.keys(body)).toEqual(['error']);
    expect(text).not.toMatch(/select|from events|sqlite/i);
  });

  it('keeps run replay material out of the sanitized run projection', async () => {
    const { body } = await getJson(server, '/api/meta');
    const cpd = body.sources.find((source: any) => source.id === CPD_SOURCE);
    expect(Object.keys(cpd.latestRun).sort()).toEqual(
      [
        'id',
        'status',
        'startedAt',
        'finishedAt',
        'requestedDateRange',
        'pageBudget',
        'pagesCommitted',
        'rowsSeen',
        'reason',
        'scope',
        'recordType',
        'order',
      ].sort(),
    );
    // The fixture's only run is partial/budget_reached: it is the coverage run, and nothing
    // has completed, so no last-completed run exists.
    expect(Object.keys(cpd.coverageRun).sort()).toEqual(Object.keys(cpd.latestRun).sort());
    expect(cpd.latestRun.status).toBe('partial');
    expect(cpd.lastCompletedRun).toBeNull();
  });

  it('exposes only contracted public fields on analysis and cluster responses', async () => {
    const analysis = await getJson(server, '/api/analysis?view=records');
    expect(analysis.status).toBe(200);
    expect(Object.keys(analysis.body).sort()).toEqual([...PUBLIC_ANALYSIS_KEYS].sort());
    for (const row of analysis.body.composition) {
      expect(Object.keys(row).sort()).toEqual(['count', 'recordType', 'source']);
    }
    for (const row of analysis.body.mapping) {
      expect(Object.keys(row).sort()).toEqual(['count', 'locationMethod', 'source']);
    }
    expect(Object.keys(analysis.body.monthly).sort()).toEqual(
      ['buckets', 'capMonths', 'excludedOutsideRange', 'excludedUndated', 'from', 'included', 'to'].sort(),
    );
    expect(Object.keys(analysis.body.weekday).sort()).toEqual(
      ['buckets', 'excludedUndated', 'included'].sort(),
    );

    const clusters = await getJson(server, '/api/map?mode=clusters&view=records');
    expect(clusters.status).toBe(200);
    expect(Object.keys(clusters.body).sort()).toEqual(
      [
        'mode',
        'total',
        'truncated',
        'points',
        'cells',
        'clusters',
        'cellSize',
        'requestedCellSize',
        'coarsened',
        'maxClusters',
        'scope',
        'counting',
        'warnings',
      ].sort(),
    );
    expect(clusters.body.clusters.length).toBeGreaterThan(0);
    for (const cluster of clusters.body.clusters) {
      expect(Object.keys(cluster).sort()).toEqual([...PUBLIC_CLUSTER_KEYS].sort());
      expect(cluster.key).toMatch(/^grid:\d+(?:\.\d+)?:-?\d+:-?\d+$/);
      expect(cluster.key).not.toContain('SYNTHETIC');
      for (const entry of cluster.byType) {
        expect(Object.keys(entry).sort()).toEqual(['code', 'count']);
      }
      for (const entry of cluster.bySource) {
        expect(Object.keys(entry).sort()).toEqual(['count', 'id']);
      }
    }
  });
});
