import type { DatabaseSync } from 'node:sqlite';
import {
  MAP_CLUSTER_MAX_CELLS,
  MAP_CLUSTER_RESOLUTION_LADDER,
  type MapCluster,
  type MapClusterScope,
} from '../shared/api';
import { all, get, num } from './db';
import { floorDiv, MAPPED_SQL, type WhereClause } from './query';

export interface ClusterGridSelection {
  requestedCellSize: number;
  cellSize: number;
  coarsened: boolean;
}

export interface ClusterAggregationResult extends ClusterGridSelection {
  clusters: MapCluster[];
  maxClusters: number;
  scope: MapClusterScope;
}

/**
 * Base requested grid resolution in degrees for a Leaflet zoom level (0–19):
 * zoom 0–8 = 0.05, 9–10 = 0.02, 11–12 = 0.01, 13–14 = 0.005, 15–19 = 0.002.
 */
export function requestedCellSizeForZoom(zoom: number): number {
  if (zoom <= 8) return 0.05;
  if (zoom <= 10) return 0.02;
  if (zoom <= 12) return 0.01;
  if (zoom <= 14) return 0.005;
  return 0.002;
}

/**
 * Selects the finest grid resolution on the fixed ladder (>= requestedCellSize) whose
 * coordinate bounding grid guarantees at most MAP_CLUSTER_MAX_CELLS (1,200) cells.
 */
export function selectClusterCellSize(
  requestedCellSize: number,
  bounds: { minLat: number; maxLat: number; minLon: number; maxLon: number } | null,
): ClusterGridSelection {
  if (bounds === null) {
    return {
      requestedCellSize,
      cellSize: requestedCellSize,
      coarsened: false,
    };
  }

  const { minLat, maxLat, minLon, maxLon } = bounds;
  if (
    !Number.isFinite(minLat) ||
    !Number.isFinite(maxLat) ||
    !Number.isFinite(minLon) ||
    !Number.isFinite(maxLon)
  ) {
    throw new Error('Invalid coordinate bounds for cluster aggregation');
  }

  for (const step of MAP_CLUSTER_RESOLUTION_LADDER) {
    if (step < requestedCellSize) continue;
    const minGy = Math.floor(minLat / step);
    const maxGy = Math.floor(maxLat / step);
    const minGx = Math.floor(minLon / step);
    const maxGx = Math.floor(maxLon / step);
    const rows = maxGy - minGy + 1;
    const cols = maxGx - minGx + 1;
    if (rows * cols <= MAP_CLUSTER_MAX_CELLS) {
      return {
        requestedCellSize,
        cellSize: step,
        coarsened: step > requestedCellSize,
      };
    }
  }

  throw new Error('Unable to coarsen cluster grid within maxClusters bound');
}

function roundCoord(value: number): number {
  return Number(value.toFixed(6));
}

interface MutableCell {
  gy: number;
  gx: number;
  count: number;
  byType: Map<string, number>;
  bySource: Map<string, number>;
}

/**
 * Full-population area-bubble aggregation over all matching mapped rows.
 * Never samples rows and never truncates cells; coarsens on the fixed resolution ladder
 * when the coordinate extent requires it.
 */
export function listMapClusters(
  db: DatabaseSync,
  where: WhereClause,
  zoom: number,
  total: number,
): ClusterAggregationResult {
  const requestedCellSize = requestedCellSizeForZoom(zoom);
  if (total === 0) {
    return {
      clusters: [],
      cellSize: requestedCellSize,
      requestedCellSize,
      coarsened: false,
      maxClusters: MAP_CLUSTER_MAX_CELLS,
      scope: 'all_matching_mapped_records',
    };
  }

  const boundsRow = get(
    db,
    `SELECT MIN(e.latitude) AS minLat,
            MAX(e.latitude) AS maxLat,
            MIN(e.longitude) AS minLon,
            MAX(e.longitude) AS maxLon
       FROM events e
      WHERE ${where.sql} AND ${MAPPED_SQL}`,
    where.params,
  );

  if (
    !boundsRow ||
    boundsRow.minLat === null ||
    boundsRow.maxLat === null ||
    boundsRow.minLon === null ||
    boundsRow.maxLon === null
  ) {
    throw new Error('Missing coordinate bounds for non-empty mapped selection');
  }

  const selection = selectClusterCellSize(requestedCellSize, {
    minLat: Number(boundsRow.minLat),
    maxLat: Number(boundsRow.maxLat),
    minLon: Number(boundsRow.minLon),
    maxLon: Number(boundsRow.maxLon),
  });
  const { cellSize, coarsened } = selection;

  const rows = all(
    db,
    `SELECT ${floorDiv('e.latitude')} AS gy,
            ${floorDiv('e.longitude')} AS gx,
            e.record_type AS recordType,
            e.source_id AS source,
            COUNT(*) AS count
       FROM events e
      WHERE ${where.sql} AND ${MAPPED_SQL}
      GROUP BY gy, gx, e.record_type, e.source_id
      ORDER BY gy ASC, gx ASC, e.record_type ASC, e.source_id ASC`,
    [cellSize, cellSize, cellSize, cellSize, cellSize, cellSize, ...where.params],
  );

  const cellMap = new Map<string, MutableCell>();
  let summedTotal = 0;

  for (const row of rows) {
    const gy = num(row.gy);
    const gx = num(row.gx);
    const recordType = String(row.recordType);
    const source = String(row.source);
    const count = num(row.count);
    const cellId = `${gy}:${gx}`;

    let cell = cellMap.get(cellId);
    if (!cell) {
      cell = {
        gy,
        gx,
        count: 0,
        byType: new Map<string, number>(),
        bySource: new Map<string, number>(),
      };
      cellMap.set(cellId, cell);
    }

    cell.count += count;
    cell.byType.set(recordType, (cell.byType.get(recordType) ?? 0) + count);
    cell.bySource.set(source, (cell.bySource.get(source) ?? 0) + count);
    summedTotal += count;
  }

  if (cellMap.size > MAP_CLUSTER_MAX_CELLS || summedTotal !== total) {
    throw new Error('Cluster aggregation failed completeness or cell-cap invariant');
  }

  const orderedCells = Array.from(cellMap.values()).sort(
    (a, b) => b.count - a.count || a.gy - b.gy || a.gx - b.gx,
  );

  const clusters: MapCluster[] = orderedCells.map((cell) => ({
    key: `grid:${cellSize}:${cell.gy}:${cell.gx}`,
    latitude: roundCoord((cell.gy + 0.5) * cellSize),
    longitude: roundCoord((cell.gx + 0.5) * cellSize),
    count: cell.count,
    byType: Array.from(cell.byType.entries())
      .map(([code, count]) => ({ code, count }))
      .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code)),
    bySource: Array.from(cell.bySource.entries())
      .map(([id, count]) => ({ id, count }))
      .sort((a, b) => b.count - a.count || a.id.localeCompare(b.id)),
  }));

  return {
    clusters,
    cellSize,
    requestedCellSize,
    coarsened,
    maxClusters: MAP_CLUSTER_MAX_CELLS,
    scope: 'all_matching_mapped_records',
  };
}
