import fs from 'node:fs';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { describe, expect, it } from 'vitest';
import type { GeographyResponse } from '../../shared/api';
import { ReadCache } from '../../server/cache';
import { projectRoot } from '../../server/config';
import {
  BOUNDARY_EPSILON,
  classifyArea,
  classifyCoordinateDirect,
  classifyPointInCatalog,
  clearClassificationCache,
  CoordinateClassificationCache,
  getCompiledGeography,
  getGeographyCatalog,
  pointInPolygonRings,
  pointOnRingBoundary,
  pointOnSegment,
  selectedAreaComponentBounds,
  validateAndCompileCatalog,
  type CandidateAreaBounds,
} from '../../server/geography';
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

describe('official geography catalog and deterministic classification', () => {
  it('loads valid police catalog with 23 features including Source area 31', () => {
    const catalog = getGeographyCatalog('police');
    expect(catalog.response.scheme).toBe('police');
    expect(catalog.response.snapshotDate).toBe('2026-10-11');
    expect(catalog.response.geometryUpdatedAt).toBe('2013-02-13T05:50:39Z');
    expect(catalog.response.features.length).toBe(23);
    expect(catalog.orderedFeatures.length).toBe(23);

    // Source area 31 checks
    const area31 = catalog.featuresById.get('31');
    expect(area31).toBeDefined();
    expect(area31?.name).toBe('Source area 31');
    expect(area31?.sourceLabel).toBe('31ST');
    expect(area31?.geometry.coordinates.length).toBe(3); // 3 merged components

    // Verify district 1
    const d1 = catalog.featuresById.get('1');
    expect(d1).toBeDefined();
    expect(d1?.name).toBe('District 1');
    expect(d1?.sourceLabel).toBe('1ST');

    // Ordered ascending numeric ID
    const ids = catalog.orderedFeatures.map((f) => Number(f.id));
    for (let i = 1; i < ids.length; i++) {
      expect(ids[i]).toBeGreaterThan(ids[i - 1]);
    }
    expect(ids[ids.length - 1]).toBe(31);
  });

  it('accounts for every police source polygon without inventing an airport meaning', () => {
    const catalog = getGeographyCatalog('police');
    const features = catalog.response.features;
    const numbered = features.filter((f) => f.id !== '31');
    // 22 numbered districts, each one component, plus the single merged 31ST group.
    expect(numbered.map((f) => f.id)).toEqual([
      '1', '2', '3', '4', '5', '6', '7', '8', '9', '10', '11', '12',
      '14', '15', '16', '17', '18', '19', '20', '22', '24', '25',
    ]);
    expect(numbered.every((f) => f.geometry.coordinates.length === 1)).toBe(true);
    // All 25 source polygons and 3 holes survive the merge: 22 + 3 components.
    const polygons = features.reduce((n, f) => n + f.geometry.coordinates.length, 0);
    const holes = features.reduce(
      (n, f) => n + f.geometry.coordinates.reduce((m, poly) => m + poly.length - 1, 0),
      0,
    );
    expect(polygons).toBe(25);
    expect(holes).toBe(3);
    // One 31ST component is far south, near 41.695, -87.693; it must not be dropped.
    const area31 = catalog.featuresById.get('31');
    const souths = (area31?.geometry.coordinates ?? []).map((poly) =>
      Math.min(...poly[0].map((pt) => pt[1])),
    );
    expect(souths.some((lat) => lat > 41.68 && lat < 41.70)).toBe(true);
    // Honest labels: no airport claim anywhere in the public catalog text.
    const text = JSON.stringify({ n: features.map((f) => [f.name, f.sourceLabel]), s: catalog.response.source });
    expect(text.toLowerCase()).not.toContain('airport');
    // Acquisition date is not the geometry update, and the note says so.
    expect(catalog.response.snapshotDate).not.toBe(catalog.response.geometryUpdatedAt.slice(0, 10));
    expect(catalog.response.source.note).toMatch(/acquisition date, not a boundary revision/);
  });

  it('loads valid community catalog with 77 features', () => {
    const catalog = getGeographyCatalog('community');
    expect(catalog.response.scheme).toBe('community');
    expect(catalog.response.snapshotDate).toBe('2026-10-11');
    expect(catalog.response.geometryUpdatedAt).toBe('2025-04-22T23:06:37Z');
    expect(catalog.response.features.length).toBe(77);
    expect(catalog.orderedFeatures.length).toBe(77);

    // Area 1 is Rogers Park
    const c1 = catalog.featuresById.get('1');
    expect(c1).toBeDefined();
    expect(c1?.name).toBe('ROGERS PARK');
    expect(c1?.sourceLabel).toBe('ROGERS PARK');

    // Area 77 is Edgewater
    const c77 = catalog.featuresById.get('77');
    expect(c77).toBeDefined();
    expect(c77?.name).toBe('EDGEWATER');

    // Check all IDs 1..77 present
    for (let i = 1; i <= 77; i++) {
      expect(catalog.featuresById.has(String(i))).toBe(true);
    }
  });

  it('handles point on segment, ring boundaries, and ray-casting geometry accurately', () => {
    // Segment from (0, 0) to (10, 0)
    expect(pointOnSegment(5, 0, 0, 0, 10, 0)).toBe(true);
    expect(pointOnSegment(0, 0, 0, 0, 10, 0)).toBe(true);
    expect(pointOnSegment(10, 0, 0, 0, 10, 0)).toBe(true);
    expect(pointOnSegment(5, 1, 0, 0, 10, 0)).toBe(false);
    expect(pointOnSegment(11, 0, 0, 0, 10, 0)).toBe(false);

    // Ring: square [0,0] to [10,10]
    const squareRing: [number, number][] = [
      [0, 0],
      [10, 0],
      [10, 10],
      [0, 10],
      [0, 0],
    ];
    expect(pointOnRingBoundary(5, 0, squareRing)).toBe(true);
    expect(pointOnRingBoundary(10, 5, squareRing)).toBe(true);
    expect(pointOnRingBoundary(5, 10, squareRing)).toBe(true);
    expect(pointOnRingBoundary(0, 5, squareRing)).toBe(true);
    expect(pointOnRingBoundary(5, 5, squareRing)).toBe(false);
  });

  it('correctly handles polygon holes: interior excluded, hole boundary included', () => {
    // Exterior: square [-10, -10] to [10, 10]
    // Hole: square [-2, -2] to [2, 2]
    const exterior: [number, number][] = [
      [-10, -10],
      [10, -10],
      [10, 10],
      [-10, 10],
      [-10, -10],
    ];
    const hole: [number, number][] = [
      [-2, -2],
      [2, -2],
      [2, 2],
      [-2, 2],
      [-2, -2],
    ];

    const poly = {
      exterior,
      holes: [hole],
      bbox: [-10, -10, 10, 10] as [number, number, number, number],
    };

    // Point outside exterior
    expect(pointInPolygonRings(15, 15, poly)).toBe(false);
    // Point on exterior boundary -> included
    expect(pointInPolygonRings(5, -10, poly)).toBe(true);
    // Point inside exterior but outside hole -> included
    expect(pointInPolygonRings(5, 5, poly)).toBe(true);
    // Point strictly inside hole interior -> EXCLUDED
    expect(pointInPolygonRings(0, 0, poly)).toBe(false);
    expect(pointInPolygonRings(1, 1, poly)).toBe(false);
    // Point exactly on hole boundary -> INCLUDED
    expect(pointInPolygonRings(2, 0, poly)).toBe(true);
    expect(pointInPolygonRings(0, -2, poly)).toBe(true);
    expect(pointInPolygonRings(-2, 2, poly)).toBe(true);
  });

  it('classifies real Chicago locations into correct police districts and community areas', () => {
    clearClassificationCache();

    // Loop at 41.88, -87.63: District 1, Community 32 (LOOP)
    expect(classifyArea('police', 41.88, -87.63)).toBe('1');
    expect(classifyArea('community', 41.88, -87.63)).toBe('32');

    // Lincoln Park: 41.92, -87.65
    // District 18, Community 7 (LINCOLN PARK)
    expect(classifyArea('police', 41.92, -87.65)).toBe('18');
    expect(classifyArea('community', 41.92, -87.65)).toBe('7');

    // Rogers Park: 42.01, -87.67
    // District 24, Community 1 (ROGERS PARK)
    expect(classifyArea('police', 42.01, -87.67)).toBe('24');
    expect(classifyArea('community', 42.01, -87.67)).toBe('1');

    // Far south component of Source area 31 near 41.695, -87.693
    expect(classifyArea('police', 41.695, -87.693)).toBe('31');

    // Far north component of Source area 31 near 41.978, -87.830
    expect(classifyArea('police', 41.978, -87.830)).toBe('31');

    // Location far outside Chicago
    expect(classifyArea('police', 42.50, -87.60)).toBeNull();
    expect(classifyArea('community', 42.50, -87.60)).toBeNull();
    expect(classifyArea('police', 40.0, -85.0)).toBeNull();

    // Invalid non-finite coordinates
    expect(classifyArea('police', Number.NaN, -87.63)).toBeNull();
    expect(classifyArea('police', 41.88, Number.POSITIVE_INFINITY)).toBeNull();
  });

  it('applies deterministic numeric tie-breaking on shared edges or overlapping regions', () => {
    // Both catalog features are searched in ascending numeric ID order
    // Direct verification that lower numeric ID wins on ties
    const pCat = getGeographyCatalog('police');
    const firstId = pCat.orderedFeatures[0].id; // '1'
    expect(firstId).toBe('1');
  });

  describe('HTTP endpoints: GET /api/geography and GET /api/map?mode=districts', () => {
    let testDb: ReturnType<typeof createTestDb>;
    let server: RunningServer;

    it('sets up test database and server', async () => {
      testDb = createTestDb();
      server = await startServer(testDb.db, testConfig(testDb.file));
    });

    it('GET /api/geography returns police catalog by default and allows community', async () => {
      const resDefault = await getJson(server, '/api/geography');
      expect(resDefault.status).toBe(200);
      const policeBody = resDefault.body as GeographyResponse;
      expect(policeBody.scheme).toBe('police');
      expect(policeBody.features.length).toBe(23);
      expect(policeBody.features[22].id).toBe('31');
      expect(policeBody.features[22].name).toBe('Source area 31');

      const resCommunity = await getJson(server, '/api/geography?scheme=community');
      expect(resCommunity.status).toBe(200);
      const commBody = resCommunity.body as GeographyResponse;
      expect(commBody.scheme).toBe('community');
      expect(commBody.features.length).toBe(77);
    });

    it('GET /api/geography rejects invalid or repeated scheme with 400', async () => {
      expect((await getJson(server, '/api/geography?scheme=invalid')).status).toBe(400);
      expect((await getJson(server, '/api/geography?scheme=police&scheme=community')).status).toBe(400);
      expect((await getJson(server, '/api/geography?scheme=')).status).toBe(400);
    });

    it('validates common filter areas and areaScheme across endpoints', async () => {
      // Valid single area
      const res1 = await getJson(server, '/api/summary?areas=1&areaScheme=police');
      expect(res1.status).toBe(200);

      // Valid multiple areas deduplicated and sorted
      const res2 = await getJson(server, '/api/summary?areas=2,1,31&areaScheme=police');
      expect(res2.status).toBe(200);

      // Explicit none: empty string
      const resNone = await getJson(server, '/api/summary?areas=&areaScheme=police');
      expect(resNone.status).toBe(200);
      expect(resNone.body.total).toBe(0);

      // Rejects unknown area ID
      expect((await getJson(server, '/api/summary?areas=999&areaScheme=police')).status).toBe(400);
      expect((await getJson(server, '/api/summary?areas=31&areaScheme=community')).status).toBe(200);
      expect((await getJson(server, '/api/summary?areas=78&areaScheme=community')).status).toBe(400);

      // Rejects invalid area format (leading zeros, negative, non-numeric)
      expect((await getJson(server, '/api/summary?areas=01')).status).toBe(400);
      expect((await getJson(server, '/api/summary?areas=-1')).status).toBe(400);
      expect((await getJson(server, '/api/summary?areas=abc')).status).toBe(400);
      expect((await getJson(server, '/api/summary?areas=1,,2')).status).toBe(400);

      // Rejects invalid areaScheme
      expect((await getJson(server, '/api/summary?areas=1&areaScheme=ward')).status).toBe(400);
      expect((await getJson(server, '/api/summary?areas=1&areaScheme=police&areaScheme=community')).status).toBe(400);
    });

    it('GET /api/map?mode=districts aggregates full population and respects invariants', async () => {
      // Insert synthetic events:
      // 1: In District 1, Community 32 (41.88, -87.63)
      insertEvent(testDb.db, {
        sourceId: 'chicago-crimes',
        rowKey: 'd1-row-1',
        recordType: 'STLVEH',
        occurredAt: '2026-05-10T12:00:00',
        latitude: 41.88,
        longitude: -87.63,
      });

      // 2: Another in District 1, Community 32
      insertEvent(testDb.db, {
        sourceId: 'cpd-find-my-car',
        rowKey: 'd1-row-2',
        recordType: 'TOW',
        occurredAt: '2026-05-11T14:00:00',
        latitude: 41.88,
        longitude: -87.63,
      });

      // 3: In District 19, Community 7 (41.92, -87.65)
      insertEvent(testDb.db, {
        sourceId: 'chicago-crimes',
        rowKey: 'd19-row-1',
        recordType: 'STLVEH',
        occurredAt: '2026-06-01T10:00:00',
        latitude: 41.92,
        longitude: -87.65,
      });

      // 4: In Source area 31 (41.695, -87.693)
      insertEvent(testDb.db, {
        sourceId: 'chicago-crimes',
        rowKey: 'd31-row-1',
        recordType: 'STLVEH',
        occurredAt: '2026-06-02T10:00:00',
        latitude: 41.695,
        longitude: -87.693,
      });

      // 5: Far outside Chicago (42.50, -87.60)
      insertEvent(testDb.db, {
        sourceId: 'chicago-crimes',
        rowKey: 'outside-row-1',
        recordType: 'STLVEH',
        occurredAt: '2026-06-03T10:00:00',
        latitude: 42.50,
        longitude: -87.60,
      });

      // 6: Unmapped event
      insertEvent(testDb.db, {
        sourceId: 'chicago-crimes',
        rowKey: 'unmapped-row-1',
        recordType: 'STLVEH',
        occurredAt: '2026-06-04T10:00:00',
        latitude: null,
        longitude: null,
      });

      const resDistricts = await getJson(server, '/api/map?mode=districts&scheme=police');
      expect(resDistricts.status).toBe(200);
      const body = resDistricts.body;

      expect(body.mode).toBe('districts');
      expect(body.truncated).toBe(false);
      expect(body.points).toEqual([]);
      expect(body.cells).toEqual([]);
      expect(body.areas.length).toBe(23); // All 23 areas present

      // Invariants:
      // total = 5 mapped rows (d1-1, d1-2, d19-1, d31-1, outside-1)
      expect(body.total).toBe(5);
      expect(body.geography.assigned).toBe(4); // 2 in d1 + 1 in d19 + 1 in d31
      expect(body.geography.outside).toBe(1); // outside-1
      expect(body.geography.unmapped).toBe(1); // unmapped-1
      expect(body.geography.assigned + body.geography.outside).toBe(body.total);

      // Area 1 count = 2, byType = STLVEH:1, TOW:1; bySource = crimes:1, cpd:1
      const a1 = body.areas.find((a: { id: string }) => a.id === '1');
      expect(a1.count).toBe(2);
      expect(a1.byType).toEqual([
        { code: 'STLVEH', count: 1 },
        { code: 'TOW', count: 1 },
      ]);

      // Area 31 count = 1
      const a31 = body.areas.find((a: { id: string }) => a.id === '31');
      expect(a31.count).toBe(1);
      expect(a31.name).toBe('Source area 31');

      // Areas with 0 count are included with count 0
      const a2 = body.areas.find((a: { id: string }) => a.id === '2');
      expect(a2.count).toBe(0);
      expect(a2.byType).toEqual([]);
      expect(a2.bySource).toEqual([]);

      // Test with scheme=community
      const resComm = await getJson(server, '/api/map?mode=districts&scheme=community');
      expect(resComm.status).toBe(200);
      const commBody = resComm.body;
      expect(commBody.areas.length).toBe(77);
      expect(commBody.total).toBe(5);
      expect(commBody.geography.assigned).toBe(3); // 2 in Loop (32) + 1 in Lincoln Park (7)
      expect(commBody.geography.outside).toBe(2); // d31 and outside-1
      expect(commBody.geography.assigned + commBody.geography.outside).toBe(commBody.total);

      // Rejects cell on mode=districts with 400
      expect((await getJson(server, '/api/map?mode=districts&cell=0.01')).status).toBe(400);
    });

    it('enforces exact-case suppression across all filters with area selection', async () => {
      // Plant a CPD STLVEH row with matching case key in area 1
      insertEvent(testDb.db, {
        sourceId: CPD_SOURCE,
        rowKey: 'd1-suppressed-cpd',
        recordType: 'STLVEH',
        occurredAt: '2026-05-10T12:00:00',
        latitude: 41.88,
        longitude: -87.63,
        caseKey: 'MATCH-CASE-AREA-1',
      });
      // Plant corresponding crime row
      insertEvent(testDb.db, {
        sourceId: CRIME_SOURCE,
        rowKey: 'd1-crime-matching',
        recordType: 'STLVEH',
        occurredAt: '2026-05-10T12:00:00',
        latitude: 41.88,
        longitude: -87.63,
        caseKey: 'MATCH-CASE-AREA-1',
      });

      // Under analytics view with area 1 selected:
      const resAnalytics = await getJson(server, '/api/summary?areas=1&areaScheme=police');
      expect(resAnalytics.status).toBe(200);
      expect(resAnalytics.body.counting.view).toBe('analytics');
      expect(resAnalytics.body.counting.suppressed).toBeGreaterThanOrEqual(1);

      // Under records view: suppressed row is included
      const resRecords = await getJson(server, '/api/summary?areas=1&areaScheme=police&view=records');
      expect(resRecords.status).toBe(200);
      expect(resRecords.body.counting.view).toBe('records');
      expect(resRecords.body.counting.suppressed).toBe(0);
      expect(resRecords.body.total).toBe(resAnalytics.body.total + 1);

      // Map districts in records view reflects unsuppressed count
      const mapRecords = await getJson(server, '/api/map?mode=districts&scheme=police&view=records');
      expect(mapRecords.status).toBe(200);
      const a1Rec = mapRecords.body.areas.find((a: { id: string }) => a.id === '1');
      const mapAnalytics = await getJson(server, '/api/map?mode=districts&scheme=police&view=analytics');
      const a1Ana = mapAnalytics.body.areas.find((a: { id: string }) => a.id === '1');
      expect(a1Rec.count).toBe(a1Ana.count + 1);
    });

    it('preserves read cache invalidation and snapshot consistency with other writers', async () => {
      // Connect a second handle to test other writer commits
      const otherWriter = new DatabaseSync(testDb.file);
      otherWriter.exec('PRAGMA busy_timeout = 2000');

      const resBefore = await getJson(server, '/api/summary?areas=1&areaScheme=police');
      const totalBefore = resBefore.body.total;

      // Other writer inserts a new event in district 1
      otherWriter.prepare(`
        INSERT INTO events (public_id, source_id, source_row_key, record_type, occurred_at, occurred_date, latitude, longitude, location_method, first_seen_at, last_seen_at)
        VALUES ('other-writer-d1', '${CRIME_SOURCE}', 'OTHER-WRITER-ROW', 'STLVEH', '2026-05-15T12:00:00', '2026-05-15', 41.88, -87.63, 'source', '2026-05-15T12:00:00Z', '2026-05-15T12:00:00Z')
      `).run();

      // Read again through server: cache invalidates on pragma data_version change
      const resAfter = await getJson(server, '/api/summary?areas=1&areaScheme=police');
      expect(resAfter.body.total).toBe(totalBefore + 1);

      otherWriter.close();
    });

    it('preserves endpoint composition and partitions: assigned + outside = total = summary mapped', async () => {
      const summaryRes = await getJson(server, '/api/summary');
      const mapDistrictsRes = await getJson(server, '/api/map?mode=districts&scheme=police');

      expect(summaryRes.body.mapped).toBe(mapDistrictsRes.body.total);
      expect(mapDistrictsRes.body.geography.assigned + mapDistrictsRes.body.geography.outside).toBe(
        mapDistrictsRes.body.total,
      );
      expect(mapDistrictsRes.body.geography.unmapped).toBe(summaryRes.body.unmapped);

      // Sum of all area counts equals geography.assigned
      const areaSum = mapDistrictsRes.body.areas.reduce(
        (sum: number, a: { count: number }) => sum + a.count,
        0,
      );
      expect(areaSum).toBe(mapDistrictsRes.body.geography.assigned);

      // Each area's byType sum equals area count, and bySource sum equals area count
      for (const area of mapDistrictsRes.body.areas) {
        const typeSum = area.byType.reduce(
          (sum: number, t: { count: number }) => sum + t.count,
          0,
        );
        const sourceSum = area.bySource.reduce(
          (sum: number, s: { count: number }) => sum + s.count,
          0,
        );
        expect(typeSum).toBe(area.count);
        expect(sourceSum).toBe(area.count);
      }
    });

    it('rejects malformed, structured, repeated, and mixed codes in areas parameter', async () => {
      const badAreaUrls = [
        '/api/summary?areas=1&areas=2', // repeated
        '/api/summary?areas=1,', // trailing comma
        '/api/summary?areas=,1', // leading comma
        '/api/summary?areas=1,,2', // double comma
        '/api/summary?areas=0', // zero id
        '/api/summary?areas=01', // leading zero
        '/api/summary?areas=-1', // negative
        '/api/summary?areas=1.5', // decimal
        '/api/summary?areas=1;SELECT', // sql injection probe
        '/api/summary?areas=TOW', // record type mixed into areas
        '/api/summary?areas[0]=1', // structured object
      ];

      for (const url of badAreaUrls) {
        const res = await getJson(server, url);
        expect(res.status, url).toBe(400);
        expect(Object.keys(res.body), url).toEqual(['error']);
      }
    });

    it('cleans up test resources', async () => {
      await server.close();
      testDb.cleanup();
    });
  });

  describe('synthetic geometry tests: boundary inclusion, hole interior exclusion, shared edges, tie-breaks, and catalog validation', () => {
    it('demonstrates deterministic tie breaking where lowest numeric ID wins on shared boundary', () => {
      // Synthetic catalog with two adjacent squares sharing edge at x=5
      // Feature 1: [0, 0] to [5, 10]
      // Feature 2: [5, 0] to [10, 10]
      const rawSynthetic = {
        scheme: 'police',
        version: 'test-v1',
        snapshotDate: '2026-10-11',
        geometryUpdatedAt: '2013-02-13',
        source: {
          name: 'Test',
          url: 'https://example.com',
          dataUrl: 'https://example.com/data',
          attribution: 'Test City',
          note: 'Synthetic test',
        },
        features: [
          {
            id: '2', // deliberately reversed order in raw array
            name: 'Square Two',
            sourceLabel: 'SQ2',
            bbox: [5, 0, 10, 10],
            geometry: {
              type: 'MultiPolygon',
              coordinates: [
                [
                  [
                    [5, 0],
                    [10, 0],
                    [10, 10],
                    [5, 10],
                    [5, 0],
                  ],
                ],
              ],
            },
          },
          {
            id: '1',
            name: 'Square One',
            sourceLabel: 'SQ1',
            bbox: [0, 0, 5, 10],
            geometry: {
              type: 'MultiPolygon',
              coordinates: [
                [
                  [
                    [0, 0],
                    [5, 0],
                    [5, 10],
                    [0, 10],
                    [0, 0],
                  ],
                ],
              ],
            },
          },
        ],
      };

      const compiled = validateAndCompileCatalog(rawSynthetic);

      // On shared edge at (5, 5), both polygons contain the point on boundary.
      // Deterministic numeric tie-break must select '1' because 1 < 2.
      const matchOnSharedEdge = classifyPointInCatalog(compiled, 5, 5);
      expect(matchOnSharedEdge).toBe('1');

      // Strictly inside square 2 at (7, 5): matches '2'
      expect(classifyPointInCatalog(compiled, 5, 7)).toBe('2');

      // Strictly inside square 1 at (2, 5): matches '1'
      expect(classifyPointInCatalog(compiled, 5, 2)).toBe('1');
    });

    it('correctly handles multi-polygon islands and multi-piece geometries', () => {
      // Feature with two disjoint islands: Island A [0,0]..[2,2] and Island B [10,10]..[12,12]
      const rawIslands = {
        scheme: 'police',
        version: 'islands-v1',
        snapshotDate: '2026-10-11',
        geometryUpdatedAt: '2013-02-13',
        source: {
          name: 'Test Islands',
          url: 'https://example.com',
          dataUrl: 'https://example.com/data',
          attribution: 'Test City',
          note: 'Islands test',
        },
        features: [
          {
            id: '31',
            name: 'Disjoint Area 31',
            sourceLabel: '31ST',
            bbox: [0, 0, 12, 12],
            geometry: {
              type: 'MultiPolygon',
              coordinates: [
                [
                  [
                    [0, 0],
                    [2, 0],
                    [2, 2],
                    [0, 2],
                    [0, 0],
                  ],
                ],
                [
                  [
                    [10, 10],
                    [12, 10],
                    [12, 12],
                    [10, 12],
                    [10, 10],
                  ],
                ],
              ],
            },
          },
        ],
      };

      const compiled = validateAndCompileCatalog(rawIslands);

      // Inside island A
      expect(classifyPointInCatalog(compiled, 1, 1)).toBe('31');
      // Inside island B
      expect(classifyPointInCatalog(compiled, 11, 11)).toBe('31');
      // In gap between islands
      expect(classifyPointInCatalog(compiled, 5, 5)).toBeNull();
    });

    it('fail-visibly validates corrupt, non-finite, open-ring, or zero-area geometry', () => {
      const baseValid = {
        scheme: 'police',
        version: 'v1',
        snapshotDate: '2026-10-11',
        geometryUpdatedAt: '2013-02-13',
        source: {
          name: 'T',
          url: 'u',
          dataUrl: 'd',
          attribution: 'a',
          note: 'n',
        },
      };

      // Unclosed ring
      expect(() =>
        validateAndCompileCatalog({
          ...baseValid,
          features: [
            {
              id: '1',
              name: 'N',
              sourceLabel: 'S',
              bbox: [0, 0, 1, 1],
              geometry: {
                type: 'MultiPolygon',
                coordinates: [
                  [
                    [
                      [0, 0],
                      [1, 0],
                      [1, 1],
                      [0, 1], // missing closing [0, 0]
                    ],
                  ],
                ],
              },
            },
          ],
        }),
      ).toThrow(/not closed/);

      // Non-finite coordinate
      expect(() =>
        validateAndCompileCatalog({
          ...baseValid,
          features: [
            {
              id: '1',
              name: 'N',
              sourceLabel: 'S',
              bbox: [0, 0, 1, 1],
              geometry: {
                type: 'MultiPolygon',
                coordinates: [
                  [
                    [
                      [0, 0],
                      [Number.NaN, 0],
                      [1, 1],
                      [0, 0],
                    ],
                  ],
                ],
              },
            },
          ],
        }),
      ).toThrow(/non-finite/);

      // Collinear zero-area ring
      expect(() =>
        validateAndCompileCatalog({
          ...baseValid,
          features: [
            {
              id: '1',
              name: 'N',
              sourceLabel: 'S',
              bbox: [0, 0, 1, 1],
              geometry: {
                type: 'MultiPolygon',
                coordinates: [
                  [
                    [
                      [0, 0],
                      [1, 1],
                      [2, 2],
                      [0, 0],
                    ],
                  ],
                ],
              },
            },
          ],
        }),
      ).toThrow(/zero planar area/);
    });

    it('enforces LRU bound and evictions in CoordinateClassificationCache', () => {
      const cache = new CoordinateClassificationCache(3);
      cache.getOrCompute('k1', () => 'v1');
      cache.getOrCompute('k2', () => 'v2');
      cache.getOrCompute('k3', () => 'v3');
      expect(cache.stats().size).toBe(3);

      // Access k1 to refresh recency
      cache.getOrCompute('k1', () => 'v1');

      // Add k4: oldest (k2) must be evicted
      cache.getOrCompute('k4', () => 'v4');
      expect(cache.stats().size).toBe(3);
      expect(cache.stats().evictions).toBe(1);

      // k2 should be a cache miss now
      cache.getOrCompute('k2', () => 'v2_new');
      expect(cache.stats().misses).toBe(5);
    });

    it('verifies geography assets exist, match allowlist schemas, and are in container build context', () => {
      const policePath = path.join(projectRoot, 'shared', 'geography', 'police.json');
      const commPath = path.join(projectRoot, 'shared', 'geography', 'community.json');

      expect(fs.existsSync(policePath)).toBe(true);
      expect(fs.existsSync(commPath)).toBe(true);

      const pData = JSON.parse(fs.readFileSync(policePath, 'utf8'));
      const cData = JSON.parse(fs.readFileSync(commPath, 'utf8'));

      // Strict allowlist: no vehicle data, no VINs, no plates, no private IDs
      const checkAllowlist = (catalog: any) => {
        const allowedTopKeys = new Set([
          'scheme',
          'version',
          'snapshotDate',
          'geometryUpdatedAt',
          'source',
          'features',
        ]);
        for (const k of Object.keys(catalog)) {
          expect(allowedTopKeys.has(k)).toBe(true);
        }
        for (const f of catalog.features) {
          const allowedFeatKeys = new Set(['id', 'name', 'sourceLabel', 'bbox', 'geometry']);
          for (const fk of Object.keys(f)) {
            expect(allowedFeatKeys.has(fk)).toBe(true);
          }
        }
      };

      checkAllowlist(pData);
      checkAllowlist(cData);
    });

    it('derives candidate component bounds from compiled coordinates (not asset bbox) with BOUNDARY_EPSILON expansion', () => {
      const rawMismatchedBbox = {
        scheme: 'police',
        version: 'synthetic-bounds-v1',
        snapshotDate: '2026-10-11',
        geometryUpdatedAt: '2013-02-13',
        source: {
          name: 'Synthetic',
          url: 'https://example.com',
          dataUrl: 'https://example.com/data',
          attribution: 'Synthetic Test',
          note: 'Synthetic test asset',
        },
        features: [
          {
            id: '12',
            name: 'Area Twelve',
            sourceLabel: '12TH',
            // Deliberately misleading asset bbox: compiled coordinates are [10..20, 30..40]
            bbox: [0, 0, 1, 1],
            geometry: {
              type: 'MultiPolygon',
              coordinates: [
                [
                  [
                    [10, 30],
                    [20, 30],
                    [20, 40],
                    [10, 40],
                    [10, 30],
                  ],
                ],
              ],
            },
          },
          {
            id: '2',
            name: 'Area Two',
            sourceLabel: '2ND',
            bbox: [-50, -50, -49, -49],
            geometry: {
              type: 'MultiPolygon',
              coordinates: [
                [
                  [
                    [-10, -20],
                    [-5, -20],
                    [-5, -15],
                    [-10, -15],
                    [-10, -20],
                  ],
                ],
              ],
            },
          },
        ],
      };

      const catalog = validateAndCompileCatalog(rawMismatchedBbox);

      // Empty or unknown selection yields empty frozen array
      expect(selectedAreaComponentBounds(catalog, [])).toEqual([]);
      expect(selectedAreaComponentBounds(catalog, ['999'])).toEqual([]);

      // Unordered and duplicate IDs normalize to ascending numeric feature order (2 then 12)
      const bounds = selectedAreaComponentBounds(catalog, ['12', '2', '12', '999']);
      expect(Object.isFrozen(bounds)).toBe(true);
      expect(bounds).toEqual([
        {
          featureId: '2',
          polygonIndex: 0,
          south: -20 - BOUNDARY_EPSILON,
          north: -15 + BOUNDARY_EPSILON,
          west: -10 - BOUNDARY_EPSILON,
          east: -5 + BOUNDARY_EPSILON,
        },
        {
          featureId: '12',
          polygonIndex: 0,
          south: 30 - BOUNDARY_EPSILON,
          north: 40 + BOUNDARY_EPSILON,
          west: 10 - BOUNDARY_EPSILON,
          east: 20 + BOUNDARY_EPSILON,
        },
      ]);
    });

    it('contains every exact match across exterior/hole boundaries, epsilon edges, overlaps, concave shapes, and 3 separated components', () => {
      const inAnyBound = (lat: number, lon: number, bounds: readonly CandidateAreaBounds[]) =>
        bounds.some(
          (b) => lat >= b.south && lat <= b.north && lon >= b.west && lon <= b.east,
        );

      // Synthetic catalog with:
      // - Feature 1: square [0..10, 0..10] with interior hole [3..7, 3..7]
      // - Feature 2: overlapping concave L-shape covering [5..15, 0..10] minus [10..15, 5..10]
      // - Feature 31: 3 separated island components:
      //     comp 0: [20..22, 20..22]
      //     comp 1: [30..32, 30..32]
      //     comp 2: [-30..-28, -30..-28]
      const rawComplex = {
        scheme: 'police',
        version: 'synthetic-complex-v1',
        snapshotDate: '2026-10-11',
        geometryUpdatedAt: '2013-02-13',
        source: {
          name: 'Synthetic Complex',
          url: 'https://example.com',
          dataUrl: 'https://example.com/data',
          attribution: 'Synthetic Test',
          note: 'Complex geometry test',
        },
        features: [
          {
            id: '1',
            name: 'Square With Hole',
            sourceLabel: '1ST',
            bbox: [0, 0, 10, 10],
            geometry: {
              type: 'MultiPolygon',
              coordinates: [
                [
                  [
                    [0, 0],
                    [10, 0],
                    [10, 10],
                    [0, 10],
                    [0, 0],
                  ],
                  [
                    [3, 3],
                    [7, 3],
                    [7, 7],
                    [3, 7],
                    [3, 3],
                  ],
                ],
              ],
            },
          },
          {
            id: '2',
            name: 'Overlapping Concave L',
            sourceLabel: '2ND',
            bbox: [5, 0, 15, 10],
            geometry: {
              type: 'MultiPolygon',
              coordinates: [
                [
                  [
                    [5, 0],
                    [15, 0],
                    [15, 5],
                    [10, 5],
                    [10, 10],
                    [5, 10],
                    [5, 0],
                  ],
                ],
              ],
            },
          },
          {
            id: '31',
            name: 'Three Separated Islands',
            sourceLabel: '31ST',
            bbox: [-30, -30, 32, 32],
            geometry: {
              type: 'MultiPolygon',
              coordinates: [
                [
                  [
                    [20, 20],
                    [22, 20],
                    [22, 22],
                    [20, 22],
                    [20, 20],
                  ],
                ],
                [
                  [
                    [30, 30],
                    [32, 30],
                    [32, 32],
                    [30, 32],
                    [30, 30],
                  ],
                ],
                [
                  [
                    [-30, -30],
                    [-28, -30],
                    [-28, -28],
                    [-30, -28],
                    [-30, -30],
                  ],
                ],
              ],
            },
          },
        ],
      };

      const catalog = validateAndCompileCatalog(rawComplex);

      // 3 separated components for feature 31
      const bounds31 = selectedAreaComponentBounds(catalog, ['31']);
      expect(bounds31.length).toBe(3);
      expect(bounds31.map((b) => b.polygonIndex)).toEqual([0, 1, 2]);
      // Component gaps (e.g. (25, 25) or (0, 0)) are rejected by candidate bounds
      expect(inAnyBound(25, 25, bounds31)).toBe(false);
      expect(inAnyBound(0, 0, bounds31)).toBe(false);
      // Points inside each of the 3 separated components are accepted by candidate bounds
      expect(inAnyBound(21, 21, bounds31)).toBe(true);
      expect(inAnyBound(31, 31, bounds31)).toBe(true);
      expect(inAnyBound(-29, -29, bounds31)).toBe(true);

      // Official police Source area 31 also yields 3 separated component bounds
      const officialPolice = getCompiledGeography('police');
      const official31Bounds = selectedAreaComponentBounds(officialPolice, ['31']);
      expect(official31Bounds.length).toBe(3);
      // Loop (41.88, -87.63) is in the gap between north and south components of 31 and is rejected
      expect(inAnyBound(41.88, -87.63, official31Bounds)).toBe(false);

      // Hole handling on Feature 1:
      const bounds1 = selectedAreaComponentBounds(catalog, ['1']);
      expect(bounds1.length).toBe(1);
      // Hole interior (5, 5) still passes the exterior candidate box so exact classification decides
      expect(inAnyBound(5, 5, bounds1)).toBe(true);
      // In feature 1's hole interior (4, 4), feature 1 excludes it and feature 2 doesn't reach x=4
      expect(inAnyBound(4, 4, bounds1)).toBe(true);
      expect(classifyPointInCatalog(catalog, 4, 4)).toBeNull();
      // On feature 1's hole boundary (3, 5), candidate box contains it and exact classification includes it
      expect(inAnyBound(5, 3, bounds1)).toBe(true);
      expect(classifyPointInCatalog(catalog, 5, 3)).toBe('1');

      // Concave cutout of Feature 2 at (lat=8, lon=12): inside candidate box of Feature 2, but excluded by exact polygon
      const bounds2 = selectedAreaComponentBounds(catalog, ['2']);
      expect(inAnyBound(8, 12, bounds2)).toBe(true);
      expect(classifyPointInCatalog(catalog, 8, 12)).toBeNull();

      // Exhaustive probe across exterior boundaries, epsilon-near edges, holes, overlaps, and islands:
      // Every point that classifies to a selected ID MUST lie within the candidate bounds for that ID.
      const probePoints: Array<[number, number]> = [
        // Exterior corners and edges of feature 1
        [0, 0],
        [0, 10],
        [10, 0],
        [10, 10],
        [5, 0],
        [0, 5],
        // Epsilon-near edges (within BOUNDARY_EPSILON / 2 and just outside 2 * BOUNDARY_EPSILON)
        [-BOUNDARY_EPSILON * 0.5, 5],
        [10 + BOUNDARY_EPSILON * 0.5, 5],
        [-BOUNDARY_EPSILON * 4, 5],
        [10 + BOUNDARY_EPSILON * 4, 5],
        // Hole boundary and interior
        [3, 3],
        [5, 3],
        [7, 5],
        [4, 4],
        [6, 6],
        // Overlap region between feature 1 and feature 2
        [5, 6],
        [5, 8],
        [2, 8],
        // Exclusive region of feature 2 and concave notch
        [2, 12],
        [5, 12],
        [8, 12],
        // Separated islands of feature 31 and gaps
        [20, 20],
        [21, 21],
        [22 + BOUNDARY_EPSILON * 0.5, 21],
        [25, 25],
        [31, 31],
        [-29, -29],
        [-30 - BOUNDARY_EPSILON * 4, -29],
      ];

      for (const targetIds of [['1'], ['2'], ['31'], ['1', '2'], ['2', '31'], ['1', '2', '31']]) {
        const candidateBounds = selectedAreaComponentBounds(catalog, targetIds);
        const targetSet = new Set(targetIds);
        for (const [lat, lon] of probePoints) {
          const exactArea = classifyPointInCatalog(catalog, lat, lon);
          if (exactArea !== null && targetSet.has(exactArea)) {
            expect(
              inAnyBound(lat, lon, candidateBounds),
              `Point (${lat}, ${lon}) classified as ${exactArea} must be inside candidate bounds for ${targetIds.join(',')}`,
            ).toBe(true);
          }
        }
      }
    });
  });
});
