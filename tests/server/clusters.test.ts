import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { requestedCellSizeForZoom, selectClusterCellSize } from '../../server/clusters';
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

const MAPPED_CRIME_COUNT = 2200;
const MAPPED_CPD_TOW_COUNT = 1200;
const MAPPED_CPD_UNKNOWN_COUNT = 105;
const TOTAL_ANALYTICS_MAPPED =
  MAPPED_CRIME_COUNT + MAPPED_CPD_TOW_COUNT + MAPPED_CPD_UNKNOWN_COUNT; // 3505 (> 3000 sample cap)

let handle: ReturnType<typeof createTestDb>;
let server: RunningServer;

beforeAll(async () => {
  handle = createTestDb();
  handle.db.exec('BEGIN');

  // Cluster A: exact boundary at (41.88, -87.63) and slightly inside (41.8802, -87.6299).
  for (let i = 0; i < MAPPED_CRIME_COUNT; i += 1) {
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey: `SYNTH-CL-CRIME-${i}`,
      recordType: 'STLVEH',
      occurredAt: '2026-05-10T12:00:00',
      block: '010XX N CLUSTER ST',
      latitude: i === 0 ? 41.88 : 41.8802,
      longitude: i === 0 ? -87.63 : -87.6299,
      locationMethod: 'source',
      caseKey: i === 0 ? 'SYNTH-CL-MATCHED-CASE' : null,
    });
  }

  // Cluster A + Cluster B: CPD TOW rows. Half share Cluster A, half sit just west of -87.63
  // at -87.6301 so negative longitude flooring places them in the adjacent west cell (gx = -8764).
  for (let i = 0; i < MAPPED_CPD_TOW_COUNT; i += 1) {
    const west = i >= MAPPED_CPD_TOW_COUNT / 2;
    insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: `SYNTH-CL-TOW-${i}`,
      recordType: 'TOW',
      occurredAt: '2026-05-11',
      block: west ? '011XX W WEST CELL ST' : '010XX N CLUSTER ST',
      latitude: 41.8802,
      longitude: west ? -87.6301 : -87.6299,
      locationMethod: 'block-centroid',
    });
  }

  // Cluster C: far corner at (41.62, -87.92) with unknown record type code XXAREA, widening
  // the city-wide bounding box to 0.26° lat × 0.29° lon so high zoom levels must coarsen.
  for (let i = 0; i < MAPPED_CPD_UNKNOWN_COUNT; i += 1) {
    insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: `SYNTH-CL-XX-${i}`,
      recordType: 'XXAREA',
      occurredAt: '2026-05-12',
      block: '099XX S SOUTHWEST HWY',
      latitude: 41.6205,
      longitude: -87.9205,
      locationMethod: 'block-centroid',
    });
  }

  // Suppressed matched CPD STLVEH row (mapped): excluded in analytics, included in records view.
  insertEvent(handle.db, {
    sourceId: CPD_SOURCE,
    rowKey: 'SYNTH-CL-SUPPRESSED',
    recordType: 'STLVEH',
    occurredAt: '2026-05-10',
    block: '010XX N CLUSTER ST',
    latitude: 41.8802,
    longitude: -87.6299,
    locationMethod: 'block-centroid',
    caseKey: 'SYNTH-CL-MATCHED-CASE',
  });

  // Unmapped row: never included in map clusters.
  insertEvent(handle.db, {
    sourceId: CPD_SOURCE,
    rowKey: 'SYNTH-CL-UNMAPPED',
    recordType: 'PVTTOW',
    occurredAt: '2026-05-12',
    block: '055XX W UNMAPPED AVE',
    locationMethod: 'unmapped',
  });

  handle.db.exec('COMMIT');
  server = await startServer(handle.db, testConfig(handle.file));
});

afterAll(async () => {
  await server.close();
  handle.cleanup();
});

describe('cluster zoom ladder and coarsening helpers', () => {
  it('maps every zoom integer 0..19 to its documented base degree resolution', () => {
    for (let z = 0; z <= 8; z += 1) expect(requestedCellSizeForZoom(z)).toBe(0.05);
    for (const z of [9, 10]) expect(requestedCellSizeForZoom(z)).toBe(0.02);
    for (const z of [11, 12]) expect(requestedCellSizeForZoom(z)).toBe(0.01);
    for (const z of [13, 14]) expect(requestedCellSizeForZoom(z)).toBe(0.005);
    for (let z = 15; z <= 19; z += 1) expect(requestedCellSizeForZoom(z)).toBe(0.002);
  });

  it('coarsens along the fixed resolution ladder when the bounding box exceeds 1,200 cells', () => {
    // 0.40° × 0.40° city-wide extent at zoom 16 (requested 0.002° -> 201×201 = 40,401 cells)
    // must coarsen through 0.005 (81×81 = 6,561) and 0.01 (41×41 = 1,681) to 0.02 (21×21 = 441 <= 1200).
    const cityWide = selectClusterCellSize(0.002, {
      minLat: 41.65,
      maxLat: 42.04,
      minLon: -87.92,
      maxLon: -87.53,
    });
    expect(cityWide).toEqual({
      requestedCellSize: 0.002,
      cellSize: 0.02,
      coarsened: true,
    });

    // Tight neighborhood extent (0.02° × 0.02° -> 11×11 = 121 cells) stays at 0.002°.
    const local = selectClusterCellSize(0.002, {
      minLat: 41.87,
      maxLat: 41.89,
      minLon: -87.64,
      maxLon: -87.62,
    });
    expect(local).toEqual({
      requestedCellSize: 0.002,
      cellSize: 0.002,
      coarsened: false,
    });
  });
});

describe('GET /api/map?mode=clusters', () => {
  it('aggregates all matching mapped records beyond the 3,000-point cap with complete type and source breakdowns', async () => {
    const { status, body } = await getJson(server, '/api/map?mode=clusters');
    expect(status).toBe(200);
    expect(body.mode).toBe('clusters');
    expect(body.scope).toBe('all_matching_mapped_records');
    expect(body.truncated).toBe(false);
    expect(body.points).toEqual([]);
    expect(body.cells).toEqual([]);
    expect(body.maxClusters).toBe(1200);
    expect(body.total).toBe(TOTAL_ANALYTICS_MAPPED);
    expect(body.counting).toEqual({
      view: 'analytics',
      unit: 'source_records',
      suppressed: 1,
    });

    const clusterSum = body.clusters.reduce((sum: number, c: any) => sum + c.count, 0);
    expect(clusterSum).toBe(TOTAL_ANALYTICS_MAPPED);

    const typeTotals = new Map<string, number>();
    const sourceTotals = new Map<string, number>();

    for (const cluster of body.clusters) {
      const byTypeSum = cluster.byType.reduce((s: number, t: any) => s + t.count, 0);
      const bySourceSum = cluster.bySource.reduce((s: number, src: any) => s + src.count, 0);
      expect(byTypeSum).toBe(cluster.count);
      expect(bySourceSum).toBe(cluster.count);

      for (const t of cluster.byType) {
        typeTotals.set(t.code, (typeTotals.get(t.code) ?? 0) + t.count);
      }
      for (const src of cluster.bySource) {
        sourceTotals.set(src.id, (sourceTotals.get(src.id) ?? 0) + src.count);
      }
    }

    expect(Object.fromEntries(typeTotals)).toEqual({
      STLVEH: MAPPED_CRIME_COUNT,
      TOW: MAPPED_CPD_TOW_COUNT,
      XXAREA: MAPPED_CPD_UNKNOWN_COUNT,
    });
    expect(Object.fromEntries(sourceTotals)).toEqual({
      [CRIME_SOURCE]: MAPPED_CRIME_COUNT,
      [CPD_SOURCE]: MAPPED_CPD_TOW_COUNT + MAPPED_CPD_UNKNOWN_COUNT,
    });

    // Records view includes the suppressed mapped CPD theft row.
    const recordsRes = await getJson(server, '/api/map?mode=clusters&view=records');
    expect(recordsRes.body.total).toBe(TOTAL_ANALYTICS_MAPPED + 1);
    const recordsSum = recordsRes.body.clusters.reduce((sum: number, c: any) => sum + c.count, 0);
    expect(recordsSum).toBe(TOTAL_ANALYTICS_MAPPED + 1);
  });

  it('coarsens at high zoom on wide selections and preserves fine resolution on narrow filtered selections', async () => {
    // Full dataset spans (41.6205, -87.9205) to (41.8802, -87.6299): ~0.26° × 0.29°.
    // At zoom 16, requestedCellSize is 0.002°, which would span ~131×146 = 19,126 cells > 1,200,
    // so it coarsens to 0.01° (27×30 = 810 cells <= 1,200).
    const wide = (await getJson(server, '/api/map?mode=clusters&zoom=16')).body;
    expect(wide.requestedCellSize).toBe(0.002);
    expect(wide.cellSize).toBe(0.01);
    expect(wide.coarsened).toBe(true);
    expect(wide.clusters.length).toBeLessThanOrEqual(1200);
    expect(wide.clusters.reduce((s: number, c: any) => s + c.count, 0)).toBe(
      TOTAL_ANALYTICS_MAPPED,
    );

    // Filtering out XXAREA (`types=STLVEH,TOW`) narrows the extent to (41.88, -87.6301)..(41.8802, -87.6299),
    // which fits in 2 cells at 0.002°, so zoom 16 does NOT coarsen.
    const narrow = (await getJson(server, '/api/map?mode=clusters&zoom=16&types=STLVEH,TOW')).body;
    expect(narrow.requestedCellSize).toBe(0.002);
    expect(narrow.cellSize).toBe(0.002);
    expect(narrow.coarsened).toBe(false);
  });

  it('floors negative longitudes and exact grid boundaries deterministically', async () => {
    // With `types=STLVEH,TOW` at zoom=11 (`cellSize = 0.01`):
    // - Cluster A sits in lat [41.88, 41.89) -> gy = 4188 (center 41.885)
    //   and lon [-87.63, -87.62) -> gx = -8763 (center -87.625).
    //   Both exact boundary -87.63 and interior -87.6299 fall into gx = -8763.
    //   Count = 2200 STLVEH + 600 TOW = 2800.
    // - Cluster B sits in lat [41.88, 41.89) -> gy = 4188 (center 41.885)
    //   and lon [-87.64, -87.63) -> gx = -8764 (center -87.635) for -87.6301.
    //   Count = 600 TOW.
    const { body } = await getJson(server, '/api/map?mode=clusters&zoom=11&types=STLVEH,TOW');
    expect(body.cellSize).toBe(0.01);
    expect(body.coarsened).toBe(false);
    expect(body.clusters).toEqual([
      {
        key: 'grid:0.01:4188:-8763',
        latitude: 41.885,
        longitude: -87.625,
        count: 2800,
        byType: [
          { code: 'STLVEH', count: 2200 },
          { code: 'TOW', count: 600 },
        ],
        bySource: [
          { id: CRIME_SOURCE, count: 2200 },
          { id: CPD_SOURCE, count: 600 },
        ],
      },
      {
        key: 'grid:0.01:4188:-8764',
        latitude: 41.885,
        longitude: -87.635,
        count: 600,
        byType: [{ code: 'TOW', count: 600 }],
        bySource: [{ id: CPD_SOURCE, count: 600 }],
      },
    ]);
  });

  it('returns empty clusters for unmapped or empty selections without error', async () => {
    const unmappedOnly = (await getJson(server, '/api/map?mode=clusters&locations=unmapped')).body;
    expect(unmappedOnly.total).toBe(0);
    expect(unmappedOnly.clusters).toEqual([]);
    expect(unmappedOnly.coarsened).toBe(false);
    expect(unmappedOnly.cellSize).toBe(0.01);
    expect(unmappedOnly.requestedCellSize).toBe(0.01);

    const noneTypes = (await getJson(server, '/api/map?mode=clusters&zoom=15&types=')).body;
    expect(noneTypes.total).toBe(0);
    expect(noneTypes.clusters).toEqual([]);
    expect(noneTypes.cellSize).toBe(0.002);
    expect(noneTypes.requestedCellSize).toBe(0.002);
  });

  it('rejects cell on mode=clusters and rejects invalid zoom values with 400', async () => {
    const invalidUrls = [
      '/api/map?mode=clusters&cell=0.01',
      '/api/map?mode=clusters&cell=',
      '/api/map?mode=clusters&zoom=-1',
      '/api/map?mode=clusters&zoom=20',
      '/api/map?mode=clusters&zoom=11.5',
      '/api/map?mode=clusters&zoom=abc',
      '/api/map?mode=clusters&zoom=',
      '/api/map?mode=clusters&zoom=10&zoom=11',
    ];
    for (const url of invalidUrls) {
      const res = await getJson(server, url);
      expect(res.status, url).toBe(400);
      expect(Object.keys(res.body), url).toEqual(['error']);
    }
  });
});
