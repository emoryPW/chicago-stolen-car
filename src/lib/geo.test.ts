import { describe, expect, it } from 'vitest';
import {
  boundsOf,
  cellBounds,
  cellCenter,
  cellSizeMeters,
  describeCellSize,
  groupByPosition,
  isMappable,
  locationMethodLabel,
  markerRadius,
  UNMAPPED_REASONS,
} from './geo';

const CELL = { latitude: 41.88, longitude: -87.63, count: 25 };

describe('cellBounds', () => {
  // server/query.ts publishes (gridIndex + 0.5) * cell, i.e. the cell centre.
  it('spans the published centre plus and minus half a cell', () => {
    const [[south, west], [north, east]] = cellBounds(CELL, 0.005);
    expect(south).toBeCloseTo(41.8775, 9);
    expect(west).toBeCloseTo(-87.6325, 9);
    expect(north).toBeCloseTo(41.8825, 9);
    expect(east).toBeCloseTo(-87.6275, 9);
  });

  it('stays centred on the published coordinate', () => {
    const [[south, west], [north, east]] = cellBounds(CELL, 0.02);
    expect((south + north) / 2).toBeCloseTo(CELL.latitude, 9);
    expect((west + east) / 2).toBeCloseTo(CELL.longitude, 9);
    expect(north - south).toBeCloseTo(0.02, 9);
  });

  it('falls back to the default cell size for nonsense input', () => {
    expect(cellBounds(CELL, 0)[1][0]).toBeCloseTo(41.8825, 6);
    expect(cellBounds(CELL, Number.NaN)[0][0]).toBeCloseTo(41.8775, 6);
  });
});

describe('cellCenter', () => {
  it('returns the published coordinate unchanged', () => {
    expect(cellCenter(CELL)).toEqual([41.88, -87.63]);
  });
});

describe('cellSizeMeters', () => {
  it('reports a plausible approximate size at Chicago latitude', () => {
    const { northSouth, eastWest } = cellSizeMeters(0.005);
    expect(northSouth).toBe(557);
    expect(eastWest).toBeGreaterThan(380);
    expect(eastWest).toBeLessThan(northSouth);
  });

  it('describes the cell in words for the legend', () => {
    expect(describeCellSize(0.005)).toContain('0.005°');
    expect(describeCellSize(0.005)).toContain('north–south');
  });
});

describe('boundsOf', () => {
  it('returns null when nothing is mappable', () => {
    expect(boundsOf([])).toBeNull();
    expect(boundsOf([{ latitude: Number.NaN, longitude: 0 }])).toBeNull();
  });

  it('covers every supplied coordinate', () => {
    expect(
      boundsOf([
        { latitude: 41.9, longitude: -87.7 },
        { latitude: 41.7, longitude: -87.5 },
      ]),
    ).toEqual([
      [41.7, -87.7],
      [41.9, -87.5],
    ]);
  });
});

describe('isMappable', () => {
  it('requires both coordinates', () => {
    expect(isMappable(41.88, -87.63)).toBe(true);
    expect(isMappable(41.88, null)).toBe(false);
    expect(isMappable(null, null)).toBe(false);
  });
});

describe('locationMethodLabel', () => {
  it('spells out that block centroids are approximate', () => {
    expect(locationMethodLabel('block-centroid')).toBe('Approximate block centroid');
    expect(locationMethodLabel('unmapped')).toBe('Not mapped');
  });

  it('passes unknown methods through unchanged', () => {
    expect(locationMethodLabel('future-method')).toBe('future-method');
  });
});

describe('UNMAPPED_REASONS', () => {
  it('names all three cases without claiming which applies', () => {
    expect(UNMAPPED_REASONS).toMatch(/no recognisable hundred-block/);
    expect(UNMAPPED_REASONS).toMatch(/no official crime report with coordinates shares its block/);
    expect(UNMAPPED_REASONS).toMatch(/after the last local matching pass/);
    expect(UNMAPPED_REASONS).not.toMatch(/usable/);
  });
});

describe('groupByPosition', () => {
  it('groups items on one exact coordinate, in first-seen order', () => {
    const a = { latitude: 41.88, longitude: -87.63 };
    const b = { latitude: 41.9, longitude: -87.7 };
    const c = { latitude: 41.88, longitude: -87.63 };
    const groups = groupByPosition([a, b, c]);
    expect(groups).toHaveLength(2);
    expect(groups[0]).toMatchObject({ latitude: 41.88, longitude: -87.63 });
    expect(groups[0].items).toEqual([a, c]);
    expect(groups[1].items).toEqual([b]);
  });
  it('never merges nearby coordinates', () => {
    const groups = groupByPosition([
      { latitude: 41.88, longitude: -87.63 },
      { latitude: 41.880000001, longitude: -87.63 },
    ]);
    expect(groups).toHaveLength(2);
  });
  it('skips a non-finite coordinate', () => {
    expect(groupByPosition([{ latitude: Number.NaN, longitude: -87.63 }])).toEqual([]);
  });
});

describe('markerRadius', () => {
  it('is 5 for one record or none', () => {
    expect(markerRadius(1)).toBe(5);
    expect(markerRadius(0)).toBe(5);
  });
  it('grows with the log of the count, capped at 12, never shrinking', () => {
    expect(markerRadius(2)).toBeCloseTo(6.5, 5);
    expect(markerRadius(4)).toBeCloseTo(8, 5);
    expect(markerRadius(1000)).toBe(12);
    for (let n = 1; n < 200; n += 1) expect(markerRadius(n + 1)).toBeGreaterThanOrEqual(markerRadius(n));
  });
});
