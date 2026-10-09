import { describe, expect, it } from 'vitest';
import {
  boundsOf,
  canFitClusterLabel,
  cellBounds,
  cellCenter,
  cellSizeMeters,
  clampMapZoom,
  clusterBubbleRadius,
  clusterHaloRadius,
  clusterHitRadius,
  clusterSizeLegend,
  createZoomReporter,
  describeCellSize,
  groupByPosition,
  isMappable,
  locationMethodLabel,
  markerRadius,
  UNMAPPED_REASONS,
  zoomRequestedCellSize,
} from './geo';

const CELL = { latitude: 41.88, longitude: -87.63, count: 25 };

describe('cellBounds', () => {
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

describe('cluster zoom bands and quantitative bubble geometry', () => {
  it('clamps zoom to integer 0..19 and maps zoom bands to requested grid sizes', () => {
    expect(clampMapZoom(-3)).toBe(0);
    expect(clampMapZoom(25)).toBe(19);
    expect(clampMapZoom(11.4)).toBe(11);
    expect(clampMapZoom(Number.NaN)).toBe(11);

    expect(zoomRequestedCellSize(0)).toBe(0.05);
    expect(zoomRequestedCellSize(8)).toBe(0.05);
    expect(zoomRequestedCellSize(9)).toBe(0.02);
    expect(zoomRequestedCellSize(10)).toBe(0.02);
    expect(zoomRequestedCellSize(11)).toBe(0.01);
    expect(zoomRequestedCellSize(12)).toBe(0.01);
    expect(zoomRequestedCellSize(13)).toBe(0.005);
    expect(zoomRequestedCellSize(14)).toBe(0.005);
    expect(zoomRequestedCellSize(15)).toBe(0.002);
    expect(zoomRequestedCellSize(19)).toBe(0.002);
  });

  it('preserves exact area proportionality r = 28 * sqrt(count / maxCount) separately from hit targets', () => {
    const maxCount = 400;
    const rMax = clusterBubbleRadius(400, maxCount);
    const rQuarter = clusterBubbleRadius(100, maxCount);
    const rOne = clusterBubbleRadius(1, maxCount);

    expect(rMax).toBe(28);
    expect(rQuarter).toBe(14);
    expect(rOne).toBeCloseTo(1.4, 6);
    expect((rQuarter ** 2) / (rMax ** 2)).toBeCloseTo(100 / 400, 9);
    expect((rOne ** 2) / (rMax ** 2)).toBeCloseTo(1 / 400, 9);
    expect(clusterBubbleRadius(0, maxCount)).toBe(0);

    // Hit target is kept separate and guarantees >= 24px diameter (radius >= 12).
    expect(clusterHitRadius(rOne) * 2).toBeGreaterThanOrEqual(24);
    expect(clusterHitRadius(rMax)).toBeGreaterThan(rMax);
    expect(clusterHaloRadius(rOne)).toBeGreaterThan(rOne);
  });

  it('checks whether an exact count label fits inside the visible bubble', () => {
    expect(canFitClusterLabel(1.4, '1')).toBe(false);
    expect(canFitClusterLabel(14, '100')).toBe(true);
    expect(canFitClusterLabel(14, '123,456')).toBe(false);
    expect(canFitClusterLabel(28, '1,420')).toBe(true);
  });

  it('produces ascending size legend stops', () => {
    expect(clusterSizeLegend(0)).toEqual([]);
    const stops = clusterSizeLegend(400);
    expect(stops.map((s) => s.count)).toEqual([1, 100, 400]);
    expect(stops[2].radius).toBe(28);
  });

  it('clamps observed zoom, deduplicates synchronous and re-entrant fallback reports, and reports delayed animated zoom completion', () => {
    const reported: number[] = [];
    const reporter = createZoomReporter((z) => {
      reported.push(z);
      // Simulate a synchronous re-entrant read during zoom notification.
      reporter.report(z);
    }, 11);

    expect(reporter.lastZoom()).toBe(11);

    // Unchanged zoom (including fractional rounding to 11 or NaN fallback to 11) never notifies.
    expect(reporter.report(11)).toBe(11);
    expect(reporter.report(11.3)).toBe(11);
    expect(reporter.report(Number.NaN)).toBe(11);
    expect(reported).toEqual([]);

    // Synchronous zoomend + immediate fallback read after fitBounds/setView notifies once.
    expect(reporter.report(14.8)).toBe(15);
    expect(reporter.report(15)).toBe(15);
    expect(reported).toEqual([15]);

    // Clamping at boundaries 0..19.
    expect(reporter.report(-4)).toBe(0);
    expect(reporter.report(0)).toBe(0);
    expect(reporter.report(24)).toBe(19);
    expect(reporter.report(19)).toBe(19);
    expect(reported).toEqual([15, 0, 19]);

    // Resetting to 11 for a new map lifecycle, then simulating animated setView (11 -> 14):
    // immediate read during animation still observes 11, then zoomend observes 14.
    reporter.reset(11);
    expect(reporter.lastZoom()).toBe(11);
    expect(reporter.report(11)).toBe(11);
    expect(reported).toEqual([15, 0, 19]);

    expect(reporter.report(14)).toBe(14);
    expect(reporter.report(14)).toBe(14);
    expect(reported).toEqual([15, 0, 19, 14]);
  });
});
