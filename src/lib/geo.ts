import type { MapCell } from '../types/api';

export const CHICAGO_CENTER: [number, number] = [41.8781, -87.6298];
export const DEFAULT_ZOOM = 11;

export type LatLngBoundsTuple = [[number, number], [number, number]];

/**
 * A grid cell's published latitude/longitude is its **centre**, not its south-west
 * anchor: `server/query.ts` emits `(gridIndex + 0.5) * cell` and docs/API.md § GET
 * /api/map states "coordinates denote the cell center … render bounds at
 * center ± cellSize/2". Treating the coordinate as the anchor drew every cell half a
 * cell north-east of its real footprint.
 */
export function cellBounds(cell: MapCell, cellSize: number): LatLngBoundsTuple {
  const size = Number.isFinite(cellSize) && cellSize > 0 ? cellSize : 0.005;
  const half = size / 2;
  return [
    [cell.latitude - half, cell.longitude - half],
    [cell.latitude + half, cell.longitude + half],
  ];
}

/** The published coordinate already is the centre, so it is returned unchanged. */
export function cellCenter(cell: MapCell): [number, number] {
  return [cell.latitude, cell.longitude];
}

/** Approximate metres covered by a degree cell at a latitude (spherical earth). */
export function cellSizeMeters(
  cellSize: number,
  latitude = CHICAGO_CENTER[0],
): { northSouth: number; eastWest: number } {
  const metersPerDegreeLat = 111_320;
  const northSouth = cellSize * metersPerDegreeLat;
  const eastWest = cellSize * metersPerDegreeLat * Math.cos((latitude * Math.PI) / 180);
  return { northSouth: Math.round(northSouth), eastWest: Math.round(eastWest) };
}

export function describeCellSize(cellSize: number, latitude = CHICAGO_CENTER[0]): string {
  const { northSouth, eastWest } = cellSizeMeters(cellSize, latitude);
  return `${cellSize}° cells — roughly ${northSouth} m north–south by ${eastWest} m east–west at this latitude`;
}

export interface LatLngLike {
  latitude: number;
  longitude: number;
}

/** Bounds covering every supplied coordinate, or null when there is nothing to fit. */
export function boundsOf(items: readonly LatLngLike[]): LatLngBoundsTuple | null {
  let south = Number.POSITIVE_INFINITY;
  let west = Number.POSITIVE_INFINITY;
  let north = Number.NEGATIVE_INFINITY;
  let east = Number.NEGATIVE_INFINITY;
  let seen = 0;

  for (const item of items) {
    if (!Number.isFinite(item.latitude) || !Number.isFinite(item.longitude)) continue;
    seen += 1;
    south = Math.min(south, item.latitude);
    north = Math.max(north, item.latitude);
    west = Math.min(west, item.longitude);
    east = Math.max(east, item.longitude);
  }

  if (seen === 0) return null;
  return [
    [south, west],
    [north, east],
  ];
}

export function isMappable(latitude: number | null, longitude: number | null): boolean {
  return (
    latitude !== null &&
    longitude !== null &&
    Number.isFinite(latitude) &&
    Number.isFinite(longitude)
  );
}

export const LOCATION_METHOD_LABELS: Record<string, string> = {
  source: 'Official block-level coordinates',
  'block-centroid': 'Approximate block centroid',
  unmapped: 'No usable location',
};

export function locationMethodLabel(method: string): string {
  return LOCATION_METHOD_LABELS[method] ?? method;
}
