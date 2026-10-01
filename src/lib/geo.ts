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
  // Not "no usable location": some unmapped rows have a block that the next matching pass
  // will place. Which case applies is not public per record, so the label states the fact.
  unmapped: 'Not mapped',
};

export function locationMethodLabel(method: string): string {
  return LOCATION_METHOD_LABELS[method] ?? method;
}

/**
 * Why a record can be off the map. True of every unmapped record without saying which case
 * applies, because the API tells only the first apart (its `block` is null). The third case
 * includes records changed since the pass because a re-read whose block changes resets the
 * stored position.
 */
export const UNMAPPED_REASONS =
  'A record stays off the map when it has no recognisable hundred-block, when no official crime report with coordinates shares its block, or when it was collected or changed after the last local matching pass.';

export interface PositionGroup<T extends LatLngLike> {
  latitude: number;
  longitude: number;
  /** Every supplied item at exactly this coordinate, in input order. */
  items: T[];
}

/**
 * Items on exactly the same coordinate, one group per position in first-seen order.
 *
 * Find My Car rows all sit on a block centroid, so every record on one block shares one
 * stored coordinate. Drawn one marker per record they stack, and a click opens only the top
 * one. Matching is exact, so nearby records are never merged and no position moves.
 */
export function groupByPosition<T extends LatLngLike>(items: readonly T[]): PositionGroup<T>[] {
  const groups = new Map<string, PositionGroup<T>>();
  for (const item of items) {
    if (!Number.isFinite(item.latitude) || !Number.isFinite(item.longitude)) continue;
    const key = `${item.latitude},${item.longitude}`;
    const group = groups.get(key);
    if (group) group.items.push(item);
    else groups.set(key, { latitude: item.latitude, longitude: item.longitude, items: [item] });
  }
  return Array.from(groups.values());
}

/** Marker radius in pixels: 5 for one record, growing with the log of the count, capped at 12. */
export function markerRadius(count: number): number {
  if (!Number.isFinite(count) || count <= 1) return 5;
  return Math.min(12, 5 + 1.5 * Math.log2(count));
}
