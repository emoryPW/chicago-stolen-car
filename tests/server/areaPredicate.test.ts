import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import type { GeographyScheme } from '../../shared/api';
import { listMapDistricts } from '../../server/areas';
import { buildAnalysis } from '../../server/analysis';
import { listMapClusters } from '../../server/clusters';
import { all } from '../../server/db';
import {
  classifyAtlasArea,
  classifyPointInCatalog,
  getCompiledGeography,
  validateAndCompileCatalog,
  type CandidateAreaBounds,
  type CompiledCatalog,
} from '../../server/geography';
import {
  buildAreaPredicate,
  buildFacetWhere,
  buildSourceFacetWhere,
  buildWhere,
  bySource,
  byType,
  counting,
  countMapped,
  dateBounds,
  listEvents,
  listMapCells,
  listMapPoints,
  MAPPED_SQL,
  monthly,
  totals,
  type WhereClause,
} from '../../server/query';
import type { Filters, View } from '../../server/validate';
import {
  CPD_SOURCE,
  CRIME_SOURCE,
  createTestDb,
  insertEvent,
  testConfig,
} from './helpers';

/**
 * Purely synthetic fixtures and polygons. No real vehicle, VIN, plate or case data.
 */

function buildUnprunedWhere(filters: Filters, view: View): WhereClause {
  const base = buildWhere({ ...filters, areas: null }, view);
  if (filters.areas === undefined || filters.areas === null) {
    return base;
  }
  if (filters.areas.length === 0) {
    return {
      sql: `${base.sql} AND 1 = 0`,
      params: [...base.params],
    };
  }
  const scheme = filters.areaScheme ?? 'police';
  const canonicalAreas = Array.from(new Set(filters.areas)).sort((a, b) => Number(a) - Number(b));
  if (canonicalAreas.length === 1) {
    return {
      sql: `${base.sql} AND (${MAPPED_SQL}) AND atlas_area(?, e.latitude, e.longitude) = ?`,
      params: [...base.params, scheme, canonicalAreas[0]],
    };
  }
  return {
    sql: `${base.sql} AND (${MAPPED_SQL}) AND atlas_area(?, e.latitude, e.longitude) IN (${canonicalAreas.map(() => '?').join(', ')})`,
    params: [...base.params, scheme, ...canonicalAreas],
  };
}

function isInsideCandidateBounds(
  lat: number,
  lon: number,
  bounds: readonly CandidateAreaBounds[],
): boolean {
  return bounds.some(
    (b) => lat >= b.south && lat <= b.north && lon >= b.west && lon <= b.east,
  );
}

describe('area predicate candidate pruning and exact scalar membership', () => {
  let handle: ReturnType<typeof createTestDb>;

  beforeEach(() => {
    handle = createTestDb();
  });

  afterEach(() => {
    handle.cleanup();
  });

  it('matches unpruned exact predicate on synthetic overlapping, holed, concave, and multi-island catalogs with zero scalar calls outside candidate boxes', () => {
    // Synthetic catalog where:
    // - Area 1: [0..10, 0..10] with a hole at [6..8, 4..6]
    // - Area 2: [5..15, 0..10] (overlaps Area 1 on x in [5..10], including Area 1's hole [6..8, 4..6])
    // - Area 12: concave L-shape in [-20..-10, -20..-10] minus [-15..-10, -15..-10]
    // - Area 31: 3 separated components at [20..22, 20..22], [30..32, 30..32], [-30..-28, -30..-28]
    const syntheticPoliceCatalog: CompiledCatalog = validateAndCompileCatalog({
      scheme: 'police',
      version: 'synth-police-v1',
      snapshotDate: '2026-10-11',
      geometryUpdatedAt: '2013-02-13',
      source: {
        name: 'Synthetic Police',
        url: 'https://example.com',
        dataUrl: 'https://example.com/data',
        attribution: 'Synthetic',
        note: 'Synthetic test catalog',
      },
      features: [
        {
          id: '1',
          name: 'Synth District 1',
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
                  [6, 4],
                  [8, 4],
                  [8, 6],
                  [6, 6],
                  [6, 4],
                ],
              ],
            ],
          },
        },
        {
          id: '2',
          name: 'Synth District 2',
          sourceLabel: '2ND',
          bbox: [5, 0, 15, 10],
          geometry: {
            type: 'MultiPolygon',
            coordinates: [
              [
                [
                  [5, 0],
                  [15, 0],
                  [15, 10],
                  [5, 10],
                  [5, 0],
                ],
              ],
            ],
          },
        },
        {
          id: '12',
          name: 'Synth District 12',
          sourceLabel: '12TH',
          bbox: [-20, -20, -10, -10],
          geometry: {
            type: 'MultiPolygon',
            coordinates: [
              [
                [
                  [-20, -20],
                  [-10, -20],
                  [-10, -15],
                  [-15, -15],
                  [-15, -10],
                  [-20, -10],
                  [-20, -20],
                ],
              ],
            ],
          },
        },
        {
          id: '31',
          name: 'Synth Area 31',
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
    });

    // Seed synthetic events across all geometric zones:
    const eventsToSeed = [
      // Exclusive to Area 1: (lat=2, lon=2)
      { key: 'a1-exclusive', lat: 2, lon: 2, method: 'source' as const },
      // On Area 1 exterior boundary: (lat=0, lon=3)
      { key: 'a1-ext-edge', lat: 0, lon: 3, method: 'source' as const },
      // In overlap of Area 1 and Area 2 outside hole: (lat=2, lon=7) -> wins Area 1 (lowest ID)
      { key: 'overlap-wins-1', lat: 2, lon: 7, method: 'source' as const },
      // On shared boundary x=5, y=5 -> wins Area 1 (lowest ID)
      { key: 'shared-edge-wins-1', lat: 5, lon: 5, method: 'source' as const },
      // Inside Area 1's hole [6..8, 4..6] which is covered by Area 2: (lat=5, lon=7) -> Area 1 excludes hole interior, so Area 2 wins!
      { key: 'a1-hole-wins-2', lat: 5, lon: 7, method: 'source' as const },
      // On Area 1's hole boundary (lat=4, lon=7): hole boundary is included in Area 1 -> wins Area 1!
      { key: 'a1-hole-edge-wins-1', lat: 4, lon: 7, method: 'source' as const },
      // Exclusive to Area 2: (lat=5, lon=12)
      { key: 'a2-exclusive', lat: 5, lon: 12, method: 'source' as const },
      // Inside Area 12 concave L: (lat=-18, lon=-12)
      { key: 'a12-inside', lat: -18, lon: -12, method: 'source' as const },
      // Inside Area 12 bounding box notch (outside polygon): (lat=-12, lon=-12) -> null
      { key: 'a12-notch-outside', lat: -12, lon: -12, method: 'source' as const },
      // Inside each of Area 31's 3 components:
      { key: 'a31-comp0', lat: 21, lon: 21, method: 'source' as const },
      { key: 'a31-comp1', lat: 31, lon: 31, method: 'source' as const },
      { key: 'a31-comp2', lat: -29, lon: -29, method: 'source' as const },
      // In the gap between Area 31's components: (lat=25, lon=25) and (lat=0, lon=-25)
      { key: 'a31-gap-1', lat: 25, lon: 25, method: 'source' as const },
      { key: 'a31-gap-2', lat: 0, lon: -25, method: 'source' as const },
      // Far outside everything: (lat=45, lon=-80)
      { key: 'far-outside', lat: 45, lon: -80, method: 'source' as const },
      // Unmapped row whose raw coordinates happen to sit inside Area 1 (must NEVER invoke scalar):
      { key: 'unmapped-in-a1-coords', lat: 2, lon: 2, method: 'unmapped' as const },
      // Null coordinate row:
      { key: 'unmapped-null-coords', lat: null, lon: null, method: 'unmapped' as const },
    ];

    for (const item of eventsToSeed) {
      insertEvent(handle.db, {
        sourceId: CRIME_SOURCE,
        rowKey: `SYNTH-PRED-${item.key}`,
        recordType: 'STLVEH',
        occurredAt: '2026-05-10T10:00:00',
        latitude: item.lat,
        longitude: item.lon,
        locationMethod: item.method,
      });
    }

    // Instrument atlas_area on this owned test connection using the synthetic catalog
    const callLog: Array<{ scheme: unknown; lat: unknown; lon: unknown }> = [];
    handle.db.function(
      'atlas_area',
      { deterministic: true },
      (scheme: unknown, lat: unknown, lon: unknown) => {
        callLog.push({ scheme, lat, lon });
        return classifyPointInCatalog(syntheticPoliceCatalog, lat, lon);
      },
    );

    const selections: string[][] = [
      ['1'],
      ['2'], // Selecting ONLY higher ID of overlapping polygons!
      ['12'],
      ['31'], // 3 separated components
      ['1', '2'],
      ['2', '31'],
      ['1', '2', '12', '31'],
    ];

    for (const areas of selections) {
      const pred = buildAreaPredicate('police', areas, syntheticPoliceCatalog);

      // Run pruned query and record every scalar invocation
      callLog.length = 0;
      const prunedRows = all(
        handle.db,
        `SELECT source_row_key AS k FROM events e WHERE ${pred.sql} ORDER BY id ASC`,
        pred.params,
      ).map((r) => String(r.k));

      // Verify zero scalar calls outside candidate boxes and zero calls on unmapped rows
      for (const call of callLog) {
        expect(typeof call.lat).toBe('number');
        expect(typeof call.lon).toBe('number');
        expect(
          isInsideCandidateBounds(call.lat as number, call.lon as number, pred.bounds),
          `Scalar called outside candidate bounds for areas=${areas.join(',')} at (${call.lat}, ${call.lon})`,
        ).toBe(true);
      }

      // Specifically for Area 31, points in Area 1/2/12 or the inter-island gaps must never invoke the scalar
      if (areas.length === 1 && areas[0] === '31') {
        expect(callLog.length).toBe(3); // Only the 3 island points!
      }

      // Compare against unpruned exact predicate
      const unprunedSql =
        areas.length === 1
          ? `(${MAPPED_SQL}) AND atlas_area(?, e.latitude, e.longitude) = ?`
          : `(${MAPPED_SQL}) AND atlas_area(?, e.latitude, e.longitude) IN (${areas.map(() => '?').join(', ')})`;
      const unprunedRows = all(
        handle.db,
        `SELECT source_row_key AS k FROM events e WHERE ${unprunedSql} ORDER BY id ASC`,
        ['police', ...areas],
      ).map((r) => String(r.k));

      expect(prunedRows, `Mismatch for areas=${areas.join(',')}`).toEqual(unprunedRows);
    }

    // Verify specific tie-break expectations:
    // Selecting ONLY Area 2 (higher ID of overlap) must include 'a1-hole-wins-2' and 'a2-exclusive',
    // and must NOT include 'overlap-wins-1', 'shared-edge-wins-1', or 'a1-hole-edge-wins-1'!
    const pred2 = buildAreaPredicate('police', ['2'], syntheticPoliceCatalog);
    const rows2 = all(
      handle.db,
      `SELECT source_row_key AS k FROM events e WHERE ${pred2.sql} ORDER BY id ASC`,
      pred2.params,
    ).map((r) => String(r.k));
    expect(rows2).toEqual([
      'SYNTH-PRED-a1-hole-wins-2',
      'SYNTH-PRED-a2-exclusive',
    ]);
  });

  it('produces identical results to the unpruned classifier across official police and community schemes, mixed filters, facets, suppression, and cross-scheme district maps', () => {
    // Seed a rich synthetic dataset across Chicago coordinates, dates, types, sources, and suppression states
    const fixtures = [
      // District 1 / Community 32 (Loop: 41.88, -87.63) - matched case pair for suppression
      {
        sourceId: CRIME_SOURCE,
        rowKey: 'SYNTH-LOOP-CRIME-1',
        recordType: 'STLVEH',
        occurredAt: '2026-03-02T09:00:00', // Monday (weekday 1)
        block: '001XX S SYNTH LOOP ST',
        latitude: 41.88,
        longitude: -87.63,
        locationMethod: 'source' as const,
        caseKey: 'SYNTH-CASE-LOOP-1',
      },
      {
        sourceId: CPD_SOURCE,
        rowKey: 'SYNTH-LOOP-CPD-SUPPRESSED',
        recordType: 'STLVEH',
        occurredAt: '2026-03-02T10:00:00',
        block: '001XX S SYNTH LOOP ST',
        latitude: 41.88,
        longitude: -87.63,
        locationMethod: 'block-centroid' as const,
        caseKey: 'SYNTH-CASE-LOOP-1',
      },
      // District 1 / Community 32 (Loop) - unsuppressed TOW
      {
        sourceId: CPD_SOURCE,
        rowKey: 'SYNTH-LOOP-CPD-TOW',
        recordType: 'TOW',
        occurredAt: '2026-04-07T14:00:00', // Tuesday (weekday 2)
        block: '002XX S SYNTH STATE ST',
        latitude: 41.878,
        longitude: -87.628,
        locationMethod: 'block-centroid' as const,
      },
      // District 1 / Community 32 - undated mapped CPD STLVEH (unsuppressed)
      {
        sourceId: CPD_SOURCE,
        rowKey: 'SYNTH-LOOP-CPD-UNDATED',
        recordType: 'STLVEH',
        occurredAt: null,
        block: '003XX S SYNTH ADAMS ST',
        latitude: 41.879,
        longitude: -87.635,
        locationMethod: 'block-centroid' as const,
      },
      // District 2 / Community 35 (Douglas: 41.835, -87.618)
      {
        sourceId: CRIME_SOURCE,
        rowKey: 'SYNTH-D2-CRIME-1',
        recordType: 'STLVEH',
        occurredAt: '2026-05-06T11:00:00', // Wednesday (weekday 3)
        block: '031XX S SYNTH MICHIGAN AVE',
        latitude: 41.835,
        longitude: -87.618,
        locationMethod: 'source' as const,
      },
      // District 12 / Community 28 (Near West Side: 41.872, -87.668)
      {
        sourceId: CPD_SOURCE,
        rowKey: 'SYNTH-D12-TOW-1',
        recordType: 'TOW',
        occurredAt: '2026-06-12T16:00:00', // Friday (weekday 5)
        block: '012XX W SYNTH TAYLOR ST',
        latitude: 41.872,
        longitude: -87.668,
        locationMethod: 'block-centroid' as const,
      },
      // Source area 31 north component (41.978, -87.830) and south component (41.695, -87.693)
      {
        sourceId: CRIME_SOURCE,
        rowKey: 'SYNTH-A31-NORTH',
        recordType: 'STLVEH',
        occurredAt: '2026-07-01T08:00:00',
        block: '055XX N SYNTH RIVER RD',
        latitude: 41.978,
        longitude: -87.83,
        locationMethod: 'source' as const,
      },
      {
        sourceId: CPD_SOURCE,
        rowKey: 'SYNTH-A31-SOUTH',
        recordType: 'TOW',
        occurredAt: '2026-07-15T12:00:00',
        block: '115XX S SYNTH WESTERN AVE',
        latitude: 41.695,
        longitude: -87.693,
        locationMethod: 'block-centroid' as const,
      },
      // Community 1 (Rogers Park / District 24: 42.01, -87.67)
      {
        sourceId: CRIME_SOURCE,
        rowKey: 'SYNTH-COMM1-CRIME',
        recordType: 'STLVEH',
        occurredAt: '2026-08-03T18:00:00',
        block: '070XX N SYNTH SHERIDAN RD',
        latitude: 42.01,
        longitude: -87.67,
        locationMethod: 'source' as const,
      },
      // Community 6 (Lake View: 41.94, -87.65) and Community 7 (Lincoln Park: 41.92, -87.65)
      {
        sourceId: CRIME_SOURCE,
        rowKey: 'SYNTH-COMM6-CRIME',
        recordType: 'STLVEH',
        occurredAt: '2026-08-10T19:00:00',
        block: '032XX N SYNTH HALSTED ST',
        latitude: 41.94,
        longitude: -87.65,
        locationMethod: 'source' as const,
      },
      {
        sourceId: CPD_SOURCE,
        rowKey: 'SYNTH-COMM7-TOW',
        recordType: 'TOW',
        occurredAt: '2026-08-11T20:00:00',
        block: '020XX N SYNTH CLARK ST',
        latitude: 41.92,
        longitude: -87.65,
        locationMethod: 'block-centroid' as const,
      },
      // Outside Chicago mapped coordinate (42.50, -87.60)
      {
        sourceId: CRIME_SOURCE,
        rowKey: 'SYNTH-OUTSIDE-CHICAGO',
        recordType: 'STLVEH',
        occurredAt: '2026-08-12T12:00:00',
        block: '099XX N SYNTH BORDER RD',
        latitude: 42.5,
        longitude: -87.6,
        locationMethod: 'source' as const,
      },
      // Unmapped event
      {
        sourceId: CPD_SOURCE,
        rowKey: 'SYNTH-UNMAPPED-TOW',
        recordType: 'TOW',
        occurredAt: '2026-08-13T12:00:00',
        block: '005XX W SYNTH UNKNOWN ST',
        latitude: null,
        longitude: null,
        locationMethod: 'unmapped' as const,
      },
    ];

    for (const f of fixtures) {
      insertEvent(handle.db, f);
    }

    // Instrument atlas_area on the connection to track scalar calls
    const callCoords: Array<{ scheme: GeographyScheme; lat: number; lon: number }> = [];
    handle.db.function(
      'atlas_area',
      { deterministic: true },
      (scheme: unknown, lat: unknown, lon: unknown) => {
        if (
          (scheme === 'police' || scheme === 'community') &&
          typeof lat === 'number' &&
          typeof lon === 'number'
        ) {
          callCoords.push({ scheme, lat, lon });
        }
        return classifyAtlasArea(scheme, lat, lon);
      },
    );

    const baseFilter: Filters = {
      types: null,
      from: null,
      to: null,
      q: null,
      source: null,
      sources: null,
      locations: null,
      dated: 'all',
      view: 'analytics',
      bbox: null,
      weekdays: null,
      areas: null,
      areaScheme: 'police',
    };

    const filterCases: Filters[] = [
      // Omitted / null areas
      { ...baseFilter, areas: null, areaScheme: 'police' },
      // Explicit none
      { ...baseFilter, areas: [], areaScheme: 'police' },
      { ...baseFilter, areas: [], areaScheme: 'community', dated: 'unknown' },
      // Single and multi police areas
      { ...baseFilter, areas: ['1'], areaScheme: 'police' },
      { ...baseFilter, areas: ['1'], areaScheme: 'police', view: 'records' },
      { ...baseFilter, areas: ['1', '2', '12'], areaScheme: 'police' },
      { ...baseFilter, areas: ['31'], areaScheme: 'police' },
      // Community areas
      { ...baseFilter, areas: ['1'], areaScheme: 'community' },
      { ...baseFilter, areas: ['5', '6', '7'], areaScheme: 'community', types: ['STLVEH'] },
      { ...baseFilter, areas: ['32'], areaScheme: 'community' },
      // Mixed filters with areas
      {
        ...baseFilter,
        areas: ['1'],
        areaScheme: 'police',
        dated: 'unknown',
      },
      {
        ...baseFilter,
        areas: ['1'],
        areaScheme: 'police',
        locations: ['unmapped'],
      },
      {
        ...baseFilter,
        areas: ['1', '2'],
        areaScheme: 'police',
        from: '2026-03-01',
        to: '2026-05-31',
        sources: [CRIME_SOURCE],
      },
      {
        ...baseFilter,
        areas: ['1'],
        areaScheme: 'police',
        bbox: [-87.65, 41.86, -87.61, 41.9],
        weekdays: [1, 2],
        q: 'SYNTH',
      },
    ];

    const knownSources = [CRIME_SOURCE, CPD_SOURCE];
    const now = new Date('2026-09-20T12:00:00Z');
    const ctx = {
      ttlBySource: new Map<string, number | null>([
        [CRIME_SOURCE, null],
        [CPD_SOURCE, 3600],
      ]),
      nowMs: now.getTime(),
    };
    const cfg = testConfig(handle.file);

    for (const filters of filterCases) {
      const prunedWhere = buildWhere(filters, filters.view);
      const unprunedWhere = buildUnprunedWhere(filters, filters.view);

      // Verify zero scalar calls outside candidate boxes when areas is nonempty
      callCoords.length = 0;
      const prunedTotals = totals(handle.db, prunedWhere);
      if (filters.areas && filters.areas.length > 0) {
        const scheme = filters.areaScheme ?? 'police';
        const pred = buildAreaPredicate(scheme, filters.areas, getCompiledGeography(scheme));
        for (const call of callCoords) {
          expect(isInsideCandidateBounds(call.lat, call.lon, pred.bounds)).toBe(true);
        }
      } else if (filters.areas && filters.areas.length === 0) {
        expect(callCoords.length).toBe(0);
      }

      const unprunedTotals = totals(handle.db, unprunedWhere);
      expect(prunedTotals).toEqual(unprunedTotals);

      // Facets: buildFacetWhere ignores only `types`, buildSourceFacetWhere ignores only `source`/`sources`
      const prunedFacetWhere = buildFacetWhere(filters, filters.view);
      const unprunedFacetWhere = buildUnprunedWhere({ ...filters, types: null }, filters.view);
      expect(byType(handle.db, prunedFacetWhere, filters.types)).toEqual(
        byType(handle.db, unprunedFacetWhere, filters.types),
      );

      const prunedSourceFacetWhere = buildSourceFacetWhere(filters, filters.view);
      const unprunedSourceFacetWhere = buildUnprunedWhere(
        { ...filters, source: null, sources: null },
        filters.view,
      );
      expect(bySource(handle.db, prunedSourceFacetWhere, knownSources)).toEqual(
        bySource(handle.db, unprunedSourceFacetWhere, knownSources),
      );

      // Date bounds, monthly, counting/suppression, events, map points, heatmap cells, clusters
      expect(dateBounds(handle.db, prunedWhere)).toEqual(dateBounds(handle.db, unprunedWhere));
      expect(monthly(handle.db, prunedWhere, filters, now)).toEqual(
        monthly(handle.db, unprunedWhere, filters, now),
      );
      expect(counting(handle.db, filters, filters.view)).toEqual({
        view: filters.view,
        unit: 'source_records',
        suppressed:
          filters.view === 'records'
            ? 0
            : totals(handle.db, buildUnprunedWhere(filters, 'records')).total -
              unprunedTotals.total,
      });
      expect(listEvents(handle.db, prunedWhere, { limit: 25, offset: 0 }, ctx)).toEqual(
        listEvents(handle.db, unprunedWhere, { limit: 25, offset: 0 }, ctx),
      );

      const mappedCount = countMapped(handle.db, prunedWhere);
      expect(mappedCount).toBe(countMapped(handle.db, unprunedWhere));
      expect(mappedCount).toBe(prunedTotals.mapped);
      expect(listMapPoints(handle.db, prunedWhere, ctx, mappedCount)).toEqual(
        listMapPoints(handle.db, unprunedWhere, ctx, mappedCount),
      );
      expect(listMapCells(handle.db, prunedWhere, 0.01)).toEqual(
        listMapCells(handle.db, unprunedWhere, 0.01),
      );
      expect(listMapClusters(handle.db, prunedWhere, 11, mappedCount)).toEqual(
        listMapClusters(handle.db, unprunedWhere, 11, mappedCount),
      );

      // Cross-scheme and same-scheme district map aggregation
      for (const mapScheme of ['police', 'community'] as const) {
        const prunedDistricts = listMapDistricts(
          handle.db,
          prunedWhere,
          mapScheme,
          mappedCount,
          prunedTotals.unmapped,
        );
        const unprunedDistricts = listMapDistricts(
          handle.db,
          unprunedWhere,
          mapScheme,
          mappedCount,
          unprunedTotals.unmapped,
        );
        expect(prunedDistricts).toEqual(unprunedDistricts);
        expect(prunedDistricts.geography.assigned + prunedDistricts.geography.outside).toBe(
          mappedCount,
        );
        expect(prunedDistricts.geography.unmapped).toBe(prunedTotals.unmapped);
      }

      // Analysis endpoint agreement
      const analysis = buildAnalysis(handle.db, filters, knownSources, cfg, now);
      expect(analysis.total).toBe(prunedTotals.total);
      expect(analysis.mapped).toBe(prunedTotals.mapped);
      expect(analysis.unmapped).toBe(prunedTotals.unmapped);
    }
  });
});
