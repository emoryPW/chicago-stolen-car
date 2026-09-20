import { afterAll, beforeAll, describe, expect, it } from 'vitest';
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

const MAPPED_ROWS = 3001;

let handle: ReturnType<typeof createTestDb>;
let server: RunningServer;

beforeAll(async () => {
  handle = createTestDb();
  handle.db.exec('BEGIN');
  for (let index = 0; index < MAPPED_ROWS; index += 1) {
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey: `SYNTH-MAP-${index}`,
      recordType: 'STLVEH',
      occurredAt: '2026-05-01T00:00:00',
      block: '011XX W GRID ST',
      // Two tight clusters so grid aggregation is checkable.
      latitude: index % 2 === 0 ? 41.9001 : 41.9101,
      longitude: -87.6501,
      locationMethod: 'source',
    });
  }
  // One unmapped record that must never appear on the map.
  insertEvent(handle.db, {
    sourceId: CPD_SOURCE,
    rowKey: 'SYNTH-MAP-UNMAPPED',
    recordType: 'TOW',
    occurredAt: '2026-05-02',
    block: '011XX W GRID ST',
  });
  handle.db.exec('COMMIT');
  server = await startServer(handle.db, testConfig(handle.file));
});

afterAll(async () => {
  await server.close();
  handle.cleanup();
});

describe('GET /api/map', () => {
  it('caps points at 3000 and reports the full mapped total', async () => {
    const { body } = await getJson(server, '/api/map');
    expect(body.mode).toBe('points');
    expect(body.total).toBe(MAPPED_ROWS);
    expect(body.truncated).toBe(true);
    expect(body.points).toHaveLength(3000);
    expect(body.cells).toEqual([]);
    for (const point of body.points) {
      expect(point.latitude).not.toBeNull();
      expect(point.longitude).not.toBeNull();
    }
  });

  it('aggregates every matching mapped row into the heatmap, beyond the points cap', async () => {
    const { body } = await getJson(server, '/api/map?mode=heatmap');
    expect(body.points).toEqual([]);
    expect(body.truncated).toBe(false);
    const summed = body.cells.reduce((total: number, cell: any) => total + cell.count, 0);
    expect(summed).toBe(MAPPED_ROWS);
    expect(summed).toBe(body.total);
  });

  it('groups into the requested cell size and returns cell centres', async () => {
    const coarse = await getJson(server, '/api/map?mode=heatmap&cell=0.05');
    expect(coarse.body.cellSize).toBe(0.05);
    expect(coarse.body.cells).toHaveLength(1);

    const fine = await getJson(server, '/api/map?mode=heatmap&cell=0.005');
    expect(fine.body.cells).toHaveLength(2);
    for (const cell of fine.body.cells) {
      expect(cell.latitude).toBeGreaterThan(41.89);
      expect(cell.latitude).toBeLessThan(41.92);
      // Negative longitudes must floor downwards, not truncate towards zero.
      expect(cell.longitude).toBeGreaterThan(-87.66);
      expect(cell.longitude).toBeLessThan(-87.65);
    }
    expect(fine.body.cells.reduce((total: number, cell: any) => total + cell.count, 0)).toBe(
      MAPPED_ROWS,
    );
  });

  it('excludes unmapped records from both modes', async () => {
    const points = await getJson(server, `/api/map?source=${CPD_SOURCE}`);
    expect(points.body.total).toBe(0);
    expect(points.body.points).toEqual([]);

    const heatmap = await getJson(server, `/api/map?mode=heatmap&source=${CPD_SOURCE}`);
    expect(heatmap.body.cells).toEqual([]);
  });

  it('keeps map totals consistent with summary mapped counts', async () => {
    const summary = await getJson(server, '/api/summary');
    const map = await getJson(server, '/api/map');
    expect(map.body.total).toBe(summary.body.mapped);
  });
});
