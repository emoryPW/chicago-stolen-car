import { describe, expect, it } from 'vitest';
import type { MapCluster, MapPoint, MapResponse } from '../types/api';
import {
  clusterPopupRows,
  clusterPopupTitle,
  clusterPrimaryType,
  describeClusterMap,
  describePointSample,
  groupPopupRows,
  groupPopupTitle,
  isMixedGroup,
  pointDateSpan,
  positionIsDrawn,
} from './mapSample';
import { mergeTypeCatalog } from './typeCatalog';

// Synthetic fixtures only.
const CATALOG = mergeTypeCatalog(null, null);
const FMC = 'cpd-find-my-car';
const CRIMES = 'chicago-crimes';
const NAMES = { [FMC]: 'Synthetic Find My Car', [CRIMES]: 'Synthetic crimes' };

function point(overrides: Partial<MapPoint> = {}): MapPoint {
  return {
    id: 'synthetic',
    latitude: 41.88,
    longitude: -87.63,
    recordType: 'TOW',
    block: '001XX W EXAMPLE ST',
    occurredAt: '2026-09-20',
    source: FMC,
    locationMethod: 'block-centroid',
    freshness: 'unknown',
    overlap: 'none',
    ...overrides,
  } as MapPoint;
}

function response(points: MapPoint[], extra: Partial<MapResponse> = {}): MapResponse {
  return {
    mode: 'points',
    total: points.length,
    truncated: false,
    points,
    cells: [],
    counting: { view: 'analytics', unit: 'source_records', suppressed: 0 },
    warnings: [],
    ...extra,
  } as MapResponse;
}

/** `count` points on distinct positions, all from one source and one date. */
function sample(count: number, f: (i: number) => Partial<MapPoint> = () => ({})): MapPoint[] {
  return Array.from({ length: count }, (_, i) => point({ latitude: 41.6 + i * 1e-4, ...f(i) }));
}

describe('describePointSample', () => {
  it('says all records are shown when nothing is truncated', () => {
    expect(describePointSample(response(sample(2)), 2)).toBe('Showing all 2 mapped matching records.');
  });

  it('words a sample from the response fields, without restating the server rule', () => {
    const points = sample(3000, (i) => ({ occurredAt: i === 0 ? '2026-09-27' : '2001-01-04T05:00:00' }));
    const text = describePointSample(response(points, { total: 9000, truncated: true }), 3000);
    expect(text).toContain('Showing 3,000 of 9,000 mapped matching records, about 1 in 3.');
    expect(text).toContain('a sample of them, not every record');
    expect(text).toContain('The drawn records are dated Jan 4, 2001 – Sep 27, 2026.');
    expect(text).toContain('Switch to the heatmap to count every mapped record.');
    expect(text).not.toMatch(/point cap|evenly|newest/i);
  });

  it('counts drawn records without an event date', () => {
    const points = sample(3000, (i) => ({ occurredAt: i >= 2998 ? null : '2026-09-20' }));
    const text = describePointSample(response(points, { total: 9000, truncated: true }), 3000);
    expect(text).toContain('The drawn records are dated Sep 20, 2026; 2 have no event date.');
  });

  it('says so when no drawn record is dated', () => {
    const points = sample(3000, () => ({ occurredAt: null }));
    const text = describePointSample(response(points, { total: 9000, truncated: true }), 3000);
    expect(text).toContain('None of the drawn records has an event date.');
  });

  it('reports shared positions and the ringed-record note on a sample', () => {
    const points = sample(3000);
    points[1] = { ...points[1], latitude: points[0].latitude, longitude: points[0].longitude };
    const text = describePointSample(response(points, { total: 9000, truncated: true }), 2999);
    expect(text).toMatch(
      /They sit on 2,999 distinct positions: .*ringed on the map even when the sample does not draw it/,
    );
  });

  it('describes grouping on an unsampled map too', () => {
    const points = [point(), point(), point({ latitude: 41.9 })];
    expect(describePointSample(response(points), 2)).toBe(
      'Showing all 3 mapped matching records. They sit on 2 distinct positions: records at one position share a marker, drawn larger the more it holds, and its popup lists them by type.',
    );
  });

  it('warns that two sources are not a ratio only when both are drawn', () => {
    const one = describePointSample(response([point()]), 1);
    expect(one).not.toMatch(/equivalent/);
    const two = describePointSample(
      response([point(), point({ source: CRIMES, latitude: 41.9 })]),
      2,
    );
    expect(two).toContain('not equivalent populations');
  });

  it('never claims more than the response holds', () => {
    expect(describePointSample(null, 0)).toBe('Showing all 0 mapped matching records.');
    expect(describePointSample(response([], { mode: 'heatmap' }), 0)).toBe(
      'Showing all 0 mapped matching records.',
    );
  });
});

describe('pointDateSpan', () => {
  it('finds the span and counts undated points', () => {
    expect(
      pointDateSpan([
        { occurredAt: '2026-09-27' },
        { occurredAt: '2001-01-04T05:00:00' },
        { occurredAt: null },
      ]),
    ).toEqual({ from: '2001-01-04', to: '2026-09-27', undated: 1 });
  });
});

describe('groupPopupTitle', () => {
  it('says sampled only on a truncated map', () => {
    expect(groupPopupTitle(72, true)).toBe('72 sampled records at this position');
    expect(groupPopupTitle(2, false)).toBe('2 records at this position');
  });
});

describe('groupPopupRows', () => {
  it('lists types by count, then dates, blocks, source and location', () => {
    const rows = groupPopupRows(
      [
        point({ recordType: 'PVTTOW', occurredAt: '2026-09-16' }),
        point({ recordType: 'PVTTOW', occurredAt: '2026-09-27' }),
        point({ recordType: 'PVTTOW', block: '001XX W EXAMPLE AVE' }),
        point({ recordType: 'TOW', occurredAt: null }),
        point({ recordType: 'TOW' }),
      ],
      CATALOG,
      NAMES,
    );
    expect(rows).toEqual([
      ['Private tow (PVTTOW)', '3'],
      ['Tow (TOW)', '2'],
      ['Event dates', 'Sep 16, 2026 – Sep 27, 2026'],
      ['No event date', '1'],
      ['Block', '001XX W EXAMPLE ST and 1 more'],
      ['Source', 'Synthetic Find My Car'],
      ['Location', 'Approximate block centroid'],
    ]);
  });

  it('orders equal counts by code', () => {
    const rows = groupPopupRows(
      [point({ recordType: 'TOW' }), point({ recordType: 'PVTTOW' })],
      CATALOG,
      NAMES,
    );
    expect(rows.slice(0, 3)).toEqual([
      ['Private tow (PVTTOW)', '1'],
      ['Tow (TOW)', '1'],
      ['Event dates', 'Sep 20, 2026'],
    ]);
  });

  it('says the date is unknown, without an undated row, when no point is dated', () => {
    const rows = groupPopupRows(
      [point({ occurredAt: null }), point({ occurredAt: null })],
      CATALOG,
      NAMES,
    );
    expect(rows).toContainEqual(['Event dates', 'Date unknown']);
    expect(rows.map((row) => row[0])).not.toContain('No event date');
  });

  it('joins distinct sources and methods', () => {
    const rows = groupPopupRows(
      [point({ source: CRIMES, locationMethod: 'source' }), point({ block: null })],
      CATALOG,
      NAMES,
    );
    expect(rows).toContainEqual(['Source', 'Synthetic crimes; Synthetic Find My Car']);
    expect(rows).toContainEqual([
      'Location',
      'Official block-level coordinates; Approximate block centroid',
    ]);
    expect(rows).toContainEqual(['Block', '001XX W EXAMPLE ST']);
  });
});

describe('isMixedGroup', () => {
  it('is true only when more than one type shares a position', () => {
    expect(isMixedGroup([{ recordType: 'TOW' }, { recordType: 'TOW' }])).toBe(false);
    expect(isMixedGroup([{ recordType: 'TOW' }, { recordType: 'PVTTOW' }])).toBe(true);
  });
});

describe('positionIsDrawn', () => {
  it('matches only an exact coordinate', () => {
    const groups = [{ latitude: 41.88, longitude: -87.63 }];
    expect(positionIsDrawn(groups, 41.88, -87.63)).toBe(true);
    expect(positionIsDrawn(groups, 41.880001, -87.63)).toBe(false);
  });
});

describe('clusters mode helpers', () => {
  const cluster: MapCluster = {
    key: 'c1',
    latitude: 41.88,
    longitude: -87.63,
    count: 100,
    byType: [
      { code: 'STLVEH', count: 75 },
      { code: 'TOW', count: 25 },
    ],
    bySource: [
      { id: CRIMES, count: 75 },
      { id: FMC, count: 25 },
    ],
  };

  it('detects pure vs mixed clusters', () => {
    expect(clusterPrimaryType(cluster)).toBeNull();
    expect(
      clusterPrimaryType({
        byType: [
          { code: 'TOW', count: 10 },
          { code: 'STLVEH', count: 0 },
        ],
      }),
    ).toBe('TOW');
  });

  it('formats cluster popup title and composition rows with coarsened disclosure', () => {
    expect(clusterPopupTitle(100)).toBe('100 mapped records in this area');
    expect(clusterPopupTitle(1)).toBe('1 mapped record in this area');

    const rows = clusterPopupRows(cluster, 0.02, 0.005, true, CATALOG, NAMES);
    expect(rows).toEqual([
      ['Stolen vehicle (STLVEH)', '75 (75.0%)'],
      ['Tow (TOW)', '25 (25.0%)'],
      ['Source: Synthetic crimes', '75 (75.0%)'],
      ['Source: Synthetic Find My Car', '25 (25.0%)'],
      ['Area centre', '41.8800, -87.6300'],
      ['Area grid size', '0.02° (coarsened from 0.005°)'],
    ]);
  });

  it('describes coarsened and uncoarsened cluster responses', () => {
    const coarsenedText = describeClusterMap({
      mode: 'clusters',
      total: 50000,
      truncated: false,
      points: [],
      cells: [],
      clusters: [cluster],
      cellSize: 0.02,
      requestedCellSize: 0.002,
      coarsened: true,
      maxClusters: 1200,
      scope: 'all_matching_mapped_records',
      counting: { view: 'analytics', unit: 'source_records', suppressed: 0 },
      warnings: [],
    });
    expect(coarsenedText).toContain('1 aggregate area covering all 50,000 mapped matching records');
    expect(coarsenedText).toContain('Resolution coarsened from 0.002° to 0.02°');
    expect(coarsenedText).toContain('Panning the map never changes the active filter scope.');
  });
});
