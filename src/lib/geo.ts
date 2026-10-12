import type { MapCell } from '../types/api';
import { formatCount } from './format';

export const CHICAGO_CENTER: [number, number] = [41.8781, -87.6298];
export const DEFAULT_ZOOM = 11;
export const MAX_CLUSTER_BUBBLE_RADIUS = 28;
export const MIN_CLUSTER_HIT_RADIUS = 12;

export type LatLngBoundsTuple = [[number, number], [number, number]];

/**
 * A grid cell's published latitude/longitude is its **centre**, not its south-west
 * anchor: `server/query.ts` emits `(gridIndex + 0.5) * cell` and docs/API.md § GET
 * /api/map states "coordinates denote the cell center … render bounds at
 * center ± cellSize/2".
 */
export function cellBounds(cell: LatLngLike, cellSize: number): LatLngBoundsTuple {
  const size = Number.isFinite(cellSize) && cellSize > 0 ? cellSize : 0.005;
  const half = size / 2;
  return [
    [cell.latitude - half, cell.longitude - half],
    [cell.latitude + half, cell.longitude + half],
  ];
}

/** The published coordinate already is the centre, so it is returned unchanged. */
export function cellCenter(cell: MapCell | LatLngLike): [number, number] {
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
  unmapped: 'Not mapped',
};

export function locationMethodLabel(method: string): string {
  return LOCATION_METHOD_LABELS[method] ?? method;
}

/**
 * Why a record can be off the map.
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

/** Marker radius in pixels for legacy points mode: 5 for one record, growing with log2, capped at 12. */
export function markerRadius(count: number): number {
  if (!Number.isFinite(count) || count <= 1) return 5;
  return Math.min(12, 5 + 1.5 * Math.log2(count));
}

/** Clamp a Leaflet zoom value to the integer 0–19 contract range. */
export function clampMapZoom(zoom: number): number {
  if (!Number.isFinite(zoom)) return DEFAULT_ZOOM;
  return Math.max(0, Math.min(19, Math.round(zoom)));
}

export interface ZoomReporter {
  /** Clamp observed zoom and notify only when the integer zoom level changed. */
  report: (observedZoom: number) => number;
  /** Reset remembered zoom without notifying. */
  reset: (initialZoom?: number) => void;
  /** Last remembered integer zoom level. */
  lastZoom: () => number;
}

/**
 * Deduplicating zoom reporter for a Leaflet map instance.
 * Clamps observed zoom to 0..19, compares against the last remembered value,
 * updates the remembered value before invoking `onZoomChange`, and ignores duplicates.
 */
export function createZoomReporter(
  onZoomChange: (zoom: number) => void,
  initialZoom = DEFAULT_ZOOM,
): ZoomReporter {
  let remembered = clampMapZoom(initialZoom);
  return {
    report(observedZoom: number): number {
      const clamped = clampMapZoom(observedZoom);
      if (clamped === remembered) return remembered;
      remembered = clamped;
      onZoomChange(clamped);
      return clamped;
    },
    reset(nextInitialZoom = DEFAULT_ZOOM): void {
      remembered = clampMapZoom(nextInitialZoom);
    },
    lastZoom(): number {
      return remembered;
    },
  };
}

/**
 * Base grid cell size in degrees requested for a zoom integer (docs/API.md § clusters):
 * zoom 0–8 = .05; 9–10 = .02; 11–12 = .01; 13–14 = .005; 15–19 = .002.
 */
export function zoomRequestedCellSize(zoom: number): number {
  const z = clampMapZoom(zoom);
  if (z <= 8) return 0.05;
  if (z <= 10) return 0.02;
  if (z <= 12) return 0.01;
  if (z <= 14) return 0.005;
  return 0.002;
}

/**
 * Responsive maximum circle radius for area clusters: 18px on compact/phone viewports,
 * 22px on desktop, avoiding excessive bubble overlap while keeping a shared scale.
 */
export function responsiveClusterMaxRadius(width?: number): number {
  if (typeof width === 'number' && Number.isFinite(width) && width > 0) {
    return width < 720 ? 18 : 22;
  }
  return 22;
}

/**
 * Responsive upper cap on area-bubble radius (in CSS pixels) so bubbles never overwhelm
 * narrow phone viewports.
 */
export function clusterResponsiveRadiusCap(viewportWidth = 1280): number {
  if (!Number.isFinite(viewportWidth)) return MAX_CLUSTER_BUBBLE_RADIUS;
  if (viewportWidth < 400) return 18;
  if (viewportWidth < 720) return 22;
  return MAX_CLUSTER_BUBBLE_RADIUS;
}

/**
 * Minimum projected screen-pixel spacing between adjacent grid-cell centres of `cellSize`
 * degrees at `zoom` and `latitude` (Web Mercator).
 */
export function projectedAdjacentCellSpacingPx(
  cellSize: number,
  zoom: number,
  latitude = CHICAGO_CENTER[0],
): number {
  const z = clampMapZoom(zoom);
  const size = Number.isFinite(cellSize) && cellSize > 0 ? cellSize : 0.01;
  const worldPx = 256 * Math.pow(2, z);
  const dx = size * (worldPx / 360);
  const cosLat = Math.max(0.1, Math.cos((latitude * Math.PI) / 180));
  const dy = dx / cosLat;
  return Math.min(dx, dy);
}

export interface ClusterRadiusOptions {
  cellSize: number;
  zoom: number;
  viewportWidth?: number;
  latitude?: number;
}

/**
 * Compute one maximum radius `Rmax` for the entire response: the smaller of a responsive
 * viewport cap and 40% of minimum projected adjacent-cell spacing.
 * Every mark and size-legend stop then uses `r = Rmax * sqrt(count / maxCount)`.
 */
export function computeClusterMaxRadius({
  cellSize,
  zoom,
  viewportWidth = 1280,
  latitude = CHICAGO_CENTER[0],
}: ClusterRadiusOptions): number {
  const cap = clusterResponsiveRadiusCap(viewportWidth);
  const spacing = projectedAdjacentCellSpacingPx(cellSize, zoom, latitude);
  const spacingBound = Math.max(3, Math.round(spacing * 0.4 * 100) / 100);
  return Math.min(cap, spacingBound);
}

/**
 * Resolve a remembered public coordinate `(anchorLat, anchorLng)` into the current
 * returned cell for the same filter scope across resolution changes.
 */
export function resolveClusterForAnchor<T extends LatLngLike>(
  clusters: readonly T[],
  anchorLat: number,
  anchorLng: number,
  cellSize: number,
  anchorCellSize?: number,
): T | null {
  if (!clusters.length || !Number.isFinite(anchorLat) || !Number.isFinite(anchorLng)) {
    return null;
  }
  const size = Number.isFinite(cellSize) && cellSize > 0 ? cellSize : 0.01;
  const prevSize =
    anchorCellSize !== undefined && Number.isFinite(anchorCellSize) && anchorCellSize > 0
      ? anchorCellSize
      : size;
  const eps = 1e-6;
  const fineHalf = size / 2 + eps;
  const coarseHalf = Math.max(size, prevSize) / 2 + eps;

  let bestFine: T | null = null;
  let bestFineDistSq = Number.POSITIVE_INFINITY;
  let bestCoarse: T | null = null;
  let bestCoarseDistSq = Number.POSITIVE_INFINITY;

  for (const cluster of clusters) {
    if (!Number.isFinite(cluster.latitude) || !Number.isFinite(cluster.longitude)) continue;
    const dLat = Math.abs(cluster.latitude - anchorLat);
    const dLng = Math.abs(cluster.longitude - anchorLng);
    const distSq = dLat * dLat + dLng * dLng;

    if (dLat <= fineHalf && dLng <= fineHalf && distSq < bestFineDistSq) {
      bestFineDistSq = distSq;
      bestFine = cluster;
    }
    if (dLat <= coarseHalf && dLng <= coarseHalf && distSq < bestCoarseDistSq) {
      bestCoarseDistSq = distSq;
      bestCoarse = cluster;
    }
  }

  return bestFine ?? bestCoarse;
}

/**
 * Quantitative area-bubble radius: `maxRadius * sqrt(count / maxCount)`.
 * No floor is clamped onto the visible data circle so its area (`π r²`) is strictly
 * proportional to `count`. Hit targets and halos are sized separately.
 */
export function clusterBubbleRadius(
  count: number,
  maxCount: number,
  maxRadius: number = MAX_CLUSTER_BUBBLE_RADIUS,
): number {
  if (!Number.isFinite(count) || !Number.isFinite(maxCount) || count <= 0 || maxCount <= 0) {
    return 0;
  }
  const ratio = Math.min(1, count / maxCount);
  return maxRadius * Math.sqrt(ratio);
}

/**
 * Separate interactive hit-target radius: guarantees at least a 24px diameter (`radius >= 12`)
 * without distorting the visible bubble's quantitative area scale.
 */
export function clusterHitRadius(visibleRadius: number): number {
  if (!Number.isFinite(visibleRadius) || visibleRadius <= 0) return MIN_CLUSTER_HIT_RADIUS;
  return Math.max(MIN_CLUSTER_HIT_RADIUS, Math.ceil(visibleRadius + 3));
}

/** Quiet separate halo radius drawn behind an area bubble. */
export function clusterHaloRadius(visibleRadius: number): number {
  if (!Number.isFinite(visibleRadius) || visibleRadius <= 0) return 0;
  return visibleRadius + 2;
}

/**
 * True only when the visible bubble has enough room to fit its exact count text inside
 * without colliding with the bubble border.
 */
export function canFitClusterLabel(visibleRadius: number, labelText: string): boolean {
  if (!Number.isFinite(visibleRadius) || visibleRadius < 13 || !labelText) return false;
  const availableWidth = visibleRadius * 2 - 8;
  const neededWidth = labelText.length * 6.5;
  return availableWidth >= neededWidth;
}

export interface ScreenPoint {
  x: number;
  y: number;
}

/**
 * Checks whether placing a label at screen pixel coordinate `point`
 * collides with any already-placed label in screen pixel coordinates.
 */
export function hasScreenCollision(
  point: ScreenPoint,
  placed: readonly ScreenPoint[],
  minSeparationX = 36,
  minSeparationY = 16,
): boolean {
  for (const other of placed) {
    if (
      Math.abs(point.x - other.x) < minSeparationX &&
      Math.abs(point.y - other.y) < minSeparationY
    ) {
      return true;
    }
  }
  return false;
}

export interface ClusterSizeStop {
  count: number;
  radius: number;
  label: string;
}

/**
 * Reference bubble sizes for the Areas size legend, using the exact `maxRadius * sqrt(count / max)`
 * scale, identical to the marks.
 */
export function clusterSizeLegend(
  maxCount: number,
  maxRadius: number = MAX_CLUSTER_BUBBLE_RADIUS,
): ClusterSizeStop[] {
  if (!Number.isFinite(maxCount) || maxCount < 1) return [];
  const ceiling = Math.floor(maxCount);
  const candidates = [
    1,
    Math.max(1, Math.round(ceiling * 0.25)),
    ceiling,
  ];
  const unique = Array.from(new Set(candidates)).sort((a, b) => a - b);
  return unique.map((count) => ({
    count,
    radius: clusterBubbleRadius(count, ceiling, maxRadius),
    label: formatCount(count),
  }));
}

/**
 * Format an official administrative area name without inventing meanings for Source area 31.
 */
export function formatAdministrativeAreaName(
  id: string,
  name: string | undefined,
  scheme: 'police' | 'community',
): string {
  const canonicalId = String(Number(id) || id);
  if (scheme === 'police') {
    if (canonicalId === '31') {
      return 'Source area 31';
    }
    if (name && name.trim() && !name.toLowerCase().startsWith('district')) {
      return `District ${canonicalId} (${name.trim()})`;
    }
    return name && name.trim() ? name.trim() : `District ${canonicalId}`;
  }
  if (name && name.trim()) {
    return `${name.trim()} (#${canonicalId})`;
  }
  return `Community Area ${canonicalId}`;
}

/**
 * Convert a feature bbox `[west, south, east, north]` into a Leaflet bounds tuple `[[south, west], [north, east]]`.
 */
export function boundsFromFeatureBbox(
  bbox: readonly [number, number, number, number],
): LatLngBoundsTuple {
  const [west, south, east, north] = bbox;
  return [
    [south, west],
    [north, east],
  ];
}

/**
 * Center `[latitude, longitude]` of a feature bbox `[west, south, east, north]`.
 */
export function centerFromFeatureBbox(
  bbox: readonly [number, number, number, number],
): [number, number] {
  const [west, south, east, north] = bbox;
  return [(south + north) / 2, (west + east) / 2];
}

/**
 * Overall Leaflet bounds covering a list of features with `bbox: [west, south, east, north]`.
 */
export function boundsOfFeatures(
  features: readonly { bbox: readonly [number, number, number, number] }[],
): LatLngBoundsTuple | null {
  let south = Number.POSITIVE_INFINITY;
  let west = Number.POSITIVE_INFINITY;
  let north = Number.NEGATIVE_INFINITY;
  let east = Number.NEGATIVE_INFINITY;
  let seen = 0;

  for (const feat of features) {
    if (!feat.bbox || feat.bbox.length !== 4) continue;
    const [w, s, e, n] = feat.bbox;
    if (!Number.isFinite(w) || !Number.isFinite(s) || !Number.isFinite(e) || !Number.isFinite(n)) {
      continue;
    }
    seen += 1;
    south = Math.min(south, s);
    west = Math.min(west, w);
    north = Math.max(north, n);
    east = Math.max(east, e);
  }

  if (seen === 0) return null;
  return [
    [south, west],
    [north, east],
  ];
}
