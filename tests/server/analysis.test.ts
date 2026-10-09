import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { DatabaseSync } from 'node:sqlite';
import { isoWeekday } from '../../server/analysis';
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

async function start(overrides = {}) {
  server = await startServer(handle.db, testConfig(handle.file, overrides));
  return server;
}

function seedExplorationDataset(db: DatabaseSync): void {
  // Official crime report 1: mapped (source), dated 2026-01-05 (Monday = 1), matched case.
  insertEvent(db, {
    sourceId: CRIME_SOURCE,
    rowKey: 'SYNTH-AN-CRIME-1',
    recordType: 'STLVEH',
    occurredAt: '2026-01-05T00:00:00',
    block: '010XX N ALPHA AVE',
    latitude: 41.88,
    longitude: -87.63,
    locationMethod: 'source',
    caseKey: 'SYNTH-CASE-MATCH-1',
  });
  // Official crime report 2: mapped (source), dated 2024-02-29 (Leap Thursday = 4).
  insertEvent(db, {
    sourceId: CRIME_SOURCE,
    rowKey: 'SYNTH-AN-CRIME-2',
    recordType: 'STLVEH',
    occurredAt: '2024-02-29T23:59:59',
    block: '020XX S BETA ST',
    latitude: 41.85,
    longitude: -87.65,
    locationMethod: 'source',
    caseKey: 'SYNTH-CASE-2',
  });
  // Official crime report 3: unmapped, dated 2026-01-04 (Sunday = 7).
  insertEvent(db, {
    sourceId: CRIME_SOURCE,
    rowKey: 'SYNTH-AN-CRIME-3',
    recordType: 'STLVEH',
    occurredAt: '2026-01-04T14:20:00',
    block: '030XX W GAMMA RD',
    locationMethod: 'unmapped',
  });
  // CPD TOW 1: mapped (block-centroid), dated 2026-03-05 (Thursday = 4), shares case with crime 1
  // (tows are never suppressed).
  insertEvent(db, {
    sourceId: CPD_SOURCE,
    rowKey: 'SYNTH-AN-CPD-TOW-1',
    recordType: 'TOW',
    occurredAt: '2026-03-05',
    block: '010XX N ALPHA AVE',
    latitude: 41.88,
    longitude: -87.63,
    locationMethod: 'block-centroid',
    caseKey: 'SYNTH-CASE-MATCH-1',
  });
  // CPD PVTTOW 1: unmapped, pre-2001 dated 1991-05-12 (Sunday = 7).
  insertEvent(db, {
    sourceId: CPD_SOURCE,
    rowKey: 'SYNTH-AN-CPD-PVT-1991',
    recordType: 'PVTTOW',
    occurredAt: '1991-05-12',
    block: '040XX N DELTA BLVD',
    locationMethod: 'unmapped',
  });
  // CPD STLVEH matched to CRIME-1: suppressed in analytics, retained in records view.
  insertEvent(db, {
    sourceId: CPD_SOURCE,
    rowKey: 'SYNTH-AN-CPD-STL-MATCHED-1',
    recordType: 'STLVEH',
    occurredAt: '2026-01-06',
    block: '010XX N ALPHA AVE',
    latitude: 41.88,
    longitude: -87.63,
    locationMethod: 'block-centroid',
    caseKey: 'SYNTH-CASE-MATCH-1',
  });
  // Second CPD STLVEH vehicle row on the same matched case: also suppressed in analytics.
  insertEvent(db, {
    sourceId: CPD_SOURCE,
    rowKey: 'SYNTH-AN-CPD-STL-MATCHED-2',
    recordType: 'STLVEH',
    block: '010XX N ALPHA AVE',
    locationMethod: 'unmapped',
    caseKey: 'SYNTH-CASE-MATCH-1',
  });
  // CPD STLVEH unmatched and undated.
  insertEvent(db, {
    sourceId: CPD_SOURCE,
    rowKey: 'SYNTH-AN-CPD-STL-UNMATCHED',
    recordType: 'STLVEH',
    block: '050XX S EPSILON AVE',
    locationMethod: 'unmapped',
    caseKey: 'SYNTH-CASE-UNMATCHED',
  });
  // CPD unknown record type code XXTEST, dated 2026-03-06 (Friday = 5), mapped block-centroid.
  insertEvent(db, {
    sourceId: CPD_SOURCE,
    rowKey: 'SYNTH-AN-CPD-UNKNOWN',
    recordType: 'XXTEST',
    occurredAt: '2026-03-06',
    block: '060XX W ZETA ST',
    latitude: 41.9,
    longitude: -87.7,
    locationMethod: 'block-centroid',
  });
}

async function assertCrossEndpointReconciliation(api: RunningServer, query = ''): Promise<void> {
  const suffix = query ? `?${query}` : '';
  const mapJoin = query ? `&${query}` : '';
  const [summaryRes, eventsRes, analysisRes, pointsRes, heatmapRes, clustersRes] = await Promise.all([
    getJson(api, `/api/summary${suffix}`),
    getJson(api, `/api/events${suffix}`),
    getJson(api, `/api/analysis${suffix}`),
    getJson(api, `/api/map?mode=points${mapJoin}`),
    getJson(api, `/api/map?mode=heatmap${mapJoin}`),
    getJson(api, `/api/map?mode=clusters${mapJoin}`),
  ]);

  expect(summaryRes.status, `summary ${query}`).toBe(200);
  expect(eventsRes.status, `events ${query}`).toBe(200);
  expect(analysisRes.status, `analysis ${query}`).toBe(200);
  expect(pointsRes.status, `points ${query}`).toBe(200);
  expect(heatmapRes.status, `heatmap ${query}`).toBe(200);
  expect(clustersRes.status, `clusters ${query}`).toBe(200);

  const summary = summaryRes.body;
  const events = eventsRes.body;
  const analysis = analysisRes.body;
  const points = pointsRes.body;
  const heatmap = heatmapRes.body;
  const clusters = clustersRes.body;

  // All selected endpoint totals agree.
  expect(events.total).toBe(summary.total);
  expect(analysis.total).toBe(summary.total);
  expect(analysis.mapped).toBe(summary.mapped);
  expect(analysis.unmapped).toBe(summary.unmapped);
  expect(analysis.undated).toBe(summary.undated);
  expect(analysis.dated + analysis.undated).toBe(analysis.total);
  expect(analysis.dateRange).toEqual(summary.dateRange);

  // Map totals equal mapped summary total.
  expect(points.total).toBe(summary.mapped);
  expect(heatmap.total).toBe(summary.mapped);
  expect(clusters.total).toBe(summary.mapped);

  // Counting and warnings match across all endpoints.
  expect(events.counting).toEqual(summary.counting);
  expect(analysis.counting).toEqual(summary.counting);
  expect(points.counting).toEqual(summary.counting);
  expect(heatmap.counting).toEqual(summary.counting);
  expect(clusters.counting).toEqual(summary.counting);
  expect(analysis.warnings).toEqual(summary.warnings);
  expect(clusters.warnings).toEqual(summary.warnings);

  // Analysis internal sums reconcile with explicit denominators.
  const compositionSum = analysis.composition.reduce((sum: number, r: any) => sum + r.count, 0);
  expect(compositionSum).toBe(analysis.total);

  const mappingSum = analysis.mapping.reduce((sum: number, r: any) => sum + r.count, 0);
  expect(mappingSum).toBe(analysis.total);

  const mappedFromMapping = analysis.mapping
    .filter((r: any) => r.locationMethod !== 'unmapped')
    .reduce((sum: number, r: any) => sum + r.count, 0);
  expect(mappedFromMapping).toBe(analysis.mapped);

  const weekdayBucketSum = analysis.weekday.buckets.reduce(
    (sum: number, b: any) =>
      sum + b.counts.reduce((inner: number, c: any) => inner + c.count, 0),
    0,
  );
  expect(weekdayBucketSum).toBe(analysis.weekday.included);
  expect(analysis.weekday.included + analysis.weekday.excludedUndated).toBe(analysis.total);

  const monthlyBucketSum = analysis.monthly.buckets.reduce(
    (sum: number, b: any) =>
      sum + b.counts.reduce((inner: number, c: any) => inner + c.count, 0),
    0,
  );
  expect(monthlyBucketSum).toBe(analysis.monthly.included);
  expect(
    analysis.monthly.included +
      analysis.monthly.excludedOutsideRange +
      analysis.monthly.excludedUndated,
  ).toBe(analysis.total);

  // Cluster counts reconcile with mapped total.
  const clusterSum = clusters.clusters.reduce((sum: number, c: any) => sum + c.count, 0);
  expect(clusterSum).toBe(clusters.total);
}

describe('Gregorian weekday calculation', () => {
  it('computes 1=Monday through 7=Sunday from calendar dates without timezone drift', () => {
    expect(isoWeekday('2026-01-05')).toBe(1); // Monday
    expect(isoWeekday('2026-01-06')).toBe(2); // Tuesday
    expect(isoWeekday('2026-01-07')).toBe(3); // Wednesday
    expect(isoWeekday('2024-02-29')).toBe(4); // Leap-day Thursday
    expect(isoWeekday('2026-03-05')).toBe(4); // Thursday
    expect(isoWeekday('2026-03-06')).toBe(5); // Friday
    expect(isoWeekday('2026-03-07')).toBe(6); // Saturday
    expect(isoWeekday('2026-01-04')).toBe(7); // Sunday
    expect(isoWeekday('1991-05-12')).toBe(7); // Pre-2001 Sunday
    expect(isoWeekday('2025-02-29')).toBeNull();
  });

  it('keeps date-only CPD rows and midnight crime timestamps on their recorded calendar weekday', async () => {
    // 2026-03-05 is a Thursday (weekday 4). Naive `new Date("2026-03-05")` in America/Chicago
    // would shift 00:00Z to 2026-03-04 18:00 CST (Wednesday = 3).
    insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: 'SYNTH-DATEONLY-THU',
      recordType: 'TOW',
      occurredAt: '2026-03-05',
      block: '001XX N THU ST',
    });
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey: 'SYNTH-MIDNIGHT-THU',
      recordType: 'STLVEH',
      occurredAt: '2026-03-05T00:00:00',
      block: '002XX N THU ST',
    });
    const api = await start();
    const { body } = await getJson(api, '/api/analysis');
    const wednesday = body.weekday.buckets.find((b: any) => b.weekday === 3);
    const thursday = body.weekday.buckets.find((b: any) => b.weekday === 4);
    expect(wednesday.counts).toEqual([
      { source: CRIME_SOURCE, count: 0 },
      { source: CPD_SOURCE, count: 0 },
    ]);
    expect(thursday.counts).toEqual([
      { source: CRIME_SOURCE, count: 1 },
      { source: CPD_SOURCE, count: 1 },
    ]);
  });

  it('relinks live across analysis and clusters when a matched case key is corrected', async () => {
    seedExplorationDataset(handle.db);
    const api = await start();

    const beforeAnalysis = (await getJson(api, `/api/analysis?sources=${CPD_SOURCE}`)).body;
    const beforeClusters = (await getJson(api, `/api/map?mode=clusters&sources=${CPD_SOURCE}`)).body;
    expect(beforeAnalysis.total).toBe(4);
    expect(beforeAnalysis.counting.suppressed).toBe(2);
    expect(beforeClusters.total).toBe(2);

    // Correct the official crime case key so the two CPD STLVEH rows are no longer suppressed.
    handle.db
      .prepare("UPDATE event_case_keys SET case_key = 'SYNTH-CASE-CORRECTED' WHERE case_key = 'SYNTH-CASE-MATCH-1' AND event_id = (SELECT id FROM events WHERE source_row_key = 'SYNTH-AN-CRIME-1')")
      .run();

    const afterAnalysis = (await getJson(api, `/api/analysis?sources=${CPD_SOURCE}`)).body;
    const afterClusters = (await getJson(api, `/api/map?mode=clusters&sources=${CPD_SOURCE}`)).body;
    expect(afterAnalysis.total).toBe(6);
    expect(afterAnalysis.counting.suppressed).toBe(0);
    expect(afterClusters.total).toBe(3);
  });
});

describe('GET /api/analysis and additive filters', () => {
  it('returns honest empty analysis and summary structures on an empty database', async () => {
    const api = await start();
    await assertCrossEndpointReconciliation(api);

    const { body } = await getJson(api, '/api/analysis');
    expect(body.scope).toBe('selected_records');
    expect(body.total).toBe(0);
    expect(body.composition).toEqual([]);
    expect(body.monthly).toEqual({
      from: null,
      to: null,
      capMonths: 600,
      included: 0,
      excludedUndated: 0,
      excludedOutsideRange: 0,
      buckets: [],
    });
    expect(body.mapping).toHaveLength(6);
    expect(body.mapping.every((entry: any) => entry.count === 0)).toBe(true);
    expect(body.weekday.buckets).toHaveLength(7);
    expect(body.weekday.buckets.map((b: any) => b.weekday)).toEqual([1, 2, 3, 4, 5, 6, 7]);
    expect(
      body.weekday.buckets.every((b: any) => b.counts.every((c: any) => c.count === 0)),
    ).toBe(true);

    const summary = (await getJson(api, '/api/summary')).body;
    expect(summary.bySource).toEqual([
      { id: CRIME_SOURCE, count: 0 },
      { id: CPD_SOURCE, count: 0 },
    ]);
  });

  it('reconciles totals, composition, mapping, weekday and monthly across filter combinations', async () => {
    seedExplorationDataset(handle.db);
    const api = await start();

    const queries = [
      '',
      'view=records',
      `sources=${CRIME_SOURCE}`,
      `sources=${CPD_SOURCE}`,
      `sources=${CPD_SOURCE}&view=records`,
      `sources=${ CPD_SOURCE },${ CRIME_SOURCE }`,
      'sources=',
      `source=${CRIME_SOURCE}`,
      'source=',
      'types=STLVEH',
      'types=TOW,PVTTOW',
      'types=XXTEST',
      'types=',
      'locations=source',
      'locations=block-centroid',
      'locations=unmapped',
      'locations=source,block-centroid',
      'locations=',
      'dated=known',
      'dated=unknown',
      'dated=all',
      'from=2024-01-01&to=2026-12-31&dated=known',
      'q=ALPHA',
      `sources=${CPD_SOURCE}&locations=block-centroid&dated=known`,
    ];

    for (const q of queries) {
      await assertCrossEndpointReconciliation(api, q);
    }
  });

  it('preserves marginal facet semantics on summary while analysis reports selected composition', async () => {
    seedExplorationDataset(handle.db);
    const api = await start();

    // Selecting only TOW in CPD:
    // - summary.byType ignores `types` so other CPD types remain visible;
    // - summary.bySource ignores `sources` so chicago-crimes TOW count (0) and cpd TOW count (1) appear;
    // - analysis.composition reports ONLY the selected records (CPD TOW = 1).
    const query = `sources=${CPD_SOURCE}&types=TOW`;
    const summary = (await getJson(api, `/api/summary?${query}`)).body;
    const analysis = (await getJson(api, `/api/analysis?${query}`)).body;

    expect(summary.total).toBe(1);
    expect(analysis.total).toBe(1);
    expect(analysis.composition).toEqual([{ source: CPD_SOURCE, recordType: 'TOW', count: 1 }]);

    const facetTypes = Object.fromEntries(summary.byType.map((t: any) => [t.code, t.count]));
    expect(facetTypes).toMatchObject({ TOW: 1, PVTTOW: 1, STLVEH: 1, XXTEST: 1 });
    expect(summary.bySource).toEqual([
      { id: CRIME_SOURCE, count: 0 },
      { id: CPD_SOURCE, count: 1 },
    ]);

    // Explicit empty `sources=`: summary.bySource ignores `sources` and remains nonzero,
    // while summary.byType honors `sources=` and reports 0.
    const emptySourcesSummary = (await getJson(api, '/api/summary?sources=')).body;
    expect(emptySourcesSummary.total).toBe(0);
    expect(emptySourcesSummary.byType).toEqual([]);
    expect(emptySourcesSummary.bySource).toEqual([
      { id: CRIME_SOURCE, count: 3 },
      { id: CPD_SOURCE, count: 4 },
    ]);

    // Explicit empty `types=`: summary.byType ignores `types` and remains nonzero,
    // while summary.bySource honors `types=` and reports 0 for each source.
    const emptyTypesSummary = (await getJson(api, '/api/summary?types=')).body;
    expect(emptyTypesSummary.total).toBe(0);
    expect(emptyTypesSummary.bySource).toEqual([
      { id: CRIME_SOURCE, count: 0 },
      { id: CPD_SOURCE, count: 0 },
    ]);
    expect(emptyTypesSummary.byType.length).toBeGreaterThan(0);
  });

  it('includes pre-2001 records in analysis monthly while keeping summary monthly capped at 2001', async () => {
    seedExplorationDataset(handle.db);
    const api = await start();

    const summary = (await getJson(api, '/api/summary')).body;
    const analysis = (await getJson(api, '/api/analysis')).body;

    // Summary monthly starts at 2001-01 (or first >=2001 month if startDate < 2001-01), omitting 1991-05.
    expect(summary.monthly[0].month).toBe('2001-01');
    const summaryMonthlySum = summary.monthly.reduce((s: number, b: any) => s + b.count, 0);
    expect(summaryMonthlySum).toBe(analysis.dated - 1);

    // Analysis monthly starts at 1991-05 and includes the 1991 record.
    expect(analysis.monthly.from).toBe('1991-05');
    expect(analysis.monthly.to).toBe('2026-03');
    expect(analysis.monthly.included).toBe(analysis.dated);
    expect(analysis.monthly.excludedOutsideRange).toBe(0);
    expect(analysis.monthly.excludedUndated).toBe(analysis.undated);
    expect(analysis.monthly.buckets[0]).toEqual({
      month: '1991-05',
      counts: [
        { source: CRIME_SOURCE, count: 0 },
        { source: CPD_SOURCE, count: 1 },
      ],
    });
  });

  it('caps analysis monthly to the latest 600 months and discloses older dated rows in excludedOutsideRange', async () => {
    insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: 'SYNTH-OLD-1970',
      recordType: 'TOW',
      occurredAt: '1970-01-15',
      block: '001XX N OLD ST',
    });
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey: 'SYNTH-NEW-2026',
      recordType: 'STLVEH',
      occurredAt: '2026-04-10T12:00:00',
      block: '002XX N NEW ST',
    });
    insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: 'SYNTH-UNDATED-1',
      recordType: 'STLVEH',
      block: '003XX N UNDATED ST',
    });
    const api = await start();

    const { body } = await getJson(api, '/api/analysis');
    expect(body.total).toBe(3);
    expect(body.dated).toBe(2);
    expect(body.undated).toBe(1);
    expect(body.monthly.capMonths).toBe(600);
    expect(body.monthly.buckets).toHaveLength(600);
    expect(body.monthly.from).toBe('1976-05');
    expect(body.monthly.to).toBe('2026-04');
    expect(body.monthly.included).toBe(1);
    expect(body.monthly.excludedOutsideRange).toBe(1);
    expect(body.monthly.excludedUndated).toBe(1);
    expect(
      body.monthly.included + body.monthly.excludedOutsideRange + body.monthly.excludedUndated,
    ).toBe(body.total);
  });

  it('treats missing paired coordinates as unmapped across filters, events, map and analysis', async () => {
    // Directly insert a row whose stored location_method is 'source' but longitude is NULL.
    handle.db
      .prepare(
        `INSERT INTO events (public_id, source_id, source_row_key, record_type, occurred_at,
           occurred_date, block, block_key, latitude, longitude, location_method,
           first_seen_at, last_seen_at)
         VALUES ('000000000000000000000001', ?, 'SYNTH-HALF-COORD', 'STLVEH', '2026-02-01T00:00:00',
           '2026-02-01', '001XX N HALF ST', '001XX N HALF ST', 41.88, NULL, 'source',
           '2026-09-20T00:00:00Z', '2026-09-20T00:00:00Z')`,
      )
      .run(CRIME_SOURCE);

    const api = await start();
    await assertCrossEndpointReconciliation(api);
    await assertCrossEndpointReconciliation(api, 'locations=unmapped');
    await assertCrossEndpointReconciliation(api, 'locations=source');

    const unmappedAnalysis = (await getJson(api, '/api/analysis?locations=unmapped')).body;
    expect(unmappedAnalysis.total).toBe(1);
    expect(unmappedAnalysis.unmapped).toBe(1);
    expect(unmappedAnalysis.mapped).toBe(0);

    const sourceAnalysis = (await getJson(api, '/api/analysis?locations=source')).body;
    expect(sourceAnalysis.total).toBe(0);
  });

  it('preserves selected-source warnings on empty results and removes source warnings when sources=', async () => {
    seedExplorationDataset(handle.db);
    insertRun(handle.db, {
      id: 'run-cpd-partial',
      sourceId: CPD_SOURCE,
      status: 'partial',
      startedAt: '2026-09-01T00:00:00Z',
      finishedAt: '2026-09-01T00:10:00Z',
      reason: 'budget_reached',
      querySignature: { source: CPD_SOURCE, record_type: '', sortdir: 'ASC' },
      cursor: { frontier_date: '2025-01-01', last_page_rows: 20, last_page_dated_rows: 20 },
    });
    const api = await start();

    // Filter to CPD with an impossible block query so 0 records match: CPD warnings still appear.
    const emptyCpd = (await getJson(api, `/api/analysis?sources=${CPD_SOURCE}&q=NOSUCHBLOCK`)).body;
    expect(emptyCpd.total).toBe(0);
    expect(emptyCpd.warnings.join(' ')).toMatch(/Find My Car/);
    expect(emptyCpd.warnings.join(' ')).not.toMatch(/Official crime reports are preliminary/);

    // Explicit empty `sources=`: source-specific warnings are omitted, general warnings remain.
    const noSources = (await getJson(api, '/api/analysis?sources=')).body;
    expect(noSources.total).toBe(0);
    expect(noSources.warnings.join(' ')).not.toMatch(/Find My Car/);
    expect(noSources.warnings.join(' ')).not.toMatch(/Official crime reports are preliminary/);
    expect(noSources.warnings.join(' ')).toMatch(/Counts are source records/);
    expect(noSources.warnings.join(' ')).toMatch(/block-level/);
  });

  it('rejects conflicting, repeated, malformed or oversized filter parameters with 400', async () => {
    seedExplorationDataset(handle.db);
    const api = await start();

    const oversizedSources = Array.from({ length: 33 }, () => CRIME_SOURCE).join(',');
    const invalidUrls = [
      `/api/analysis?source=${CRIME_SOURCE}&sources=${CRIME_SOURCE}`,
      `/api/analysis?source=&sources=${CRIME_SOURCE}`,
      `/api/analysis?source=${CRIME_SOURCE}&sources=`,
      '/api/analysis?source=&sources=',
      `/api/summary?sources=${oversizedSources}`,
      '/api/summary?sources=,',
      `/api/summary?sources=${CRIME_SOURCE},`,
      `/api/summary?sources=,${CRIME_SOURCE}`,
      `/api/summary?sources=${CRIME_SOURCE},,${CPD_SOURCE}`,
      '/api/summary?sources=unknown-source',
      `/api/summary?sources=${CRIME_SOURCE}&sources=${CPD_SOURCE}`,
      '/api/summary?locations=,',
      '/api/summary?locations=source,',
      '/api/summary?locations=exact-address',
      '/api/summary?locations=source&locations=unmapped',
      '/api/summary?dated=none',
      '/api/summary?dated=',
      '/api/summary?dated=known&dated=unknown',
      '/api/summary?dated=unknown&from=2026-01-01',
      '/api/summary?dated=unknown&to=2026-01-01',
      '/api/analysis?dated=unknown&from=2026-01-01&to=2026-02-01',
    ];

    for (const url of invalidUrls) {
      const res = await getJson(api, url);
      expect(res.status, url).toBe(400);
      expect(Object.keys(res.body), url).toEqual(['error']);
    }
  });
});
