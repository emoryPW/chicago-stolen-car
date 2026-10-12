import fs from 'node:fs';
import path from 'node:path';
import type { DatabaseSync } from 'node:sqlite';
import type {
  BoundingBox,
  GeographyFeature,
  GeographyResponse,
  GeographyScheme,
} from '../shared/api';
import { projectRoot } from './config';

export const GEOGRAPHY_SCHEMES: readonly GeographyScheme[] = ['police', 'community'];
export const DEFAULT_GEOGRAPHY_SCHEME: GeographyScheme = 'police';
export const MAX_AREAS_FILTER = 77;
export const MAX_CLASSIFICATION_CACHE_ENTRIES = 65_536;
export const BOUNDARY_EPSILON = 1e-12;

const SLAB_COUNT = 64;
const CANONICAL_ID_PATTERN = /^[1-9]\d{0,2}$/;

const EXPECTED_FEATURE_COUNTS: Record<GeographyScheme, number> = {
  police: 23,
  community: 77,
};

const EXPECTED_POLICE_IDS = Object.freeze([
  '1',
  '2',
  '3',
  '4',
  '5',
  '6',
  '7',
  '8',
  '9',
  '10',
  '11',
  '12',
  '14',
  '15',
  '16',
  '17',
  '18',
  '19',
  '20',
  '22',
  '24',
  '25',
  '31',
]);

const EXPECTED_COMMUNITY_IDS = Object.freeze(
  Array.from({ length: 77 }, (_, index) => String(index + 1)),
);

export interface CompiledRing {
  readonly xs: Float64Array;
  readonly ys: Float64Array;
  readonly n: number;
  readonly west: number;
  readonly south: number;
  readonly east: number;
  readonly north: number;
  readonly dy: number;
  readonly slabs: readonly Int32Array[];
}

export interface CompiledFeature {
  readonly id: string;
  readonly numId: number;
  readonly name: string;
  readonly sourceLabel: string;
  readonly west: number;
  readonly south: number;
  readonly east: number;
  readonly north: number;
  readonly polygons: readonly (readonly CompiledRing[])[];
}

export interface CompiledCatalog {
  readonly response: GeographyResponse;
  readonly features: readonly CompiledFeature[];
  readonly knownIds: ReadonlySet<string>;
  readonly orderedIds: readonly string[];
}

export interface CandidateAreaBounds {
  readonly featureId: string;
  readonly polygonIndex: number;
  readonly south: number;
  readonly north: number;
  readonly west: number;
  readonly east: number;
}

function deepFreeze<T>(value: T): T {
  if (value !== null && typeof value === 'object' && !Object.isFrozen(value)) {
    Object.freeze(value);
    for (const child of Object.values(value as Record<string, unknown>)) {
      deepFreeze(child);
    }
  }
  return value;
}

function assertNonEmptyString(value: unknown, label: string): string {
  if (typeof value !== 'string' || value.trim() === '') {
    throw new Error(`Invalid geography asset: ${label} must be a non-empty string`);
  }
  return value;
}

function compileRing(rawRing: unknown, context: string): CompiledRing {
  if (!Array.isArray(rawRing) || rawRing.length < 4) {
    throw new Error(`Invalid geography asset: ${context} must be a closed ring with >= 4 positions`);
  }

  const n = rawRing.length;
  const xs = new Float64Array(n);
  const ys = new Float64Array(n);
  let west = Number.POSITIVE_INFINITY;
  let south = Number.POSITIVE_INFINITY;
  let east = Number.NEGATIVE_INFINITY;
  let north = Number.NEGATIVE_INFINITY;

  for (let i = 0; i < n; i += 1) {
    const pos = rawRing[i];
    if (!Array.isArray(pos) || pos.length < 2) {
      throw new Error(`Invalid geography asset: ${context}[${i}] must be a [lon, lat] pair`);
    }
    const lon = pos[0];
    const lat = pos[1];
    if (
      typeof lon !== 'number' ||
      typeof lat !== 'number' ||
      !Number.isFinite(lon) ||
      !Number.isFinite(lat) ||
      lon < -180 ||
      lon > 180 ||
      lat < -90 ||
      lat > 90
    ) {
      throw new Error(`Invalid geography asset: ${context}[${i}] has non-finite or out-of-range coordinates`);
    }
    xs[i] = lon;
    ys[i] = lat;
    if (lon < west) west = lon;
    if (lon > east) east = lon;
    if (lat < south) south = lat;
    if (lat > north) north = lat;
  }

  if (xs[0] !== xs[n - 1] || ys[0] !== ys[n - 1]) {
    throw new Error(`Invalid geography asset: ${context} is not closed (first and last positions differ)`);
  }

  let area2 = 0;
  for (let i = 0; i < n - 1; i += 1) {
    area2 += xs[i] * ys[i + 1] - xs[i + 1] * ys[i];
  }
  if (Math.abs(area2) <= BOUNDARY_EPSILON) {
    throw new Error(`Invalid geography asset: ${context} has zero planar area`);
  }

  const dy = north - south || 1;
  const bucketLists: number[][] = Array.from({ length: SLAB_COUNT }, () => []);
  for (let i = 0; i < n - 1; i += 1) {
    const y1 = ys[i];
    const y2 = ys[i + 1];
    const minY = y1 <= y2 ? y1 : y2;
    const maxY = y1 <= y2 ? y2 : y1;
    let s0 = Math.floor(((minY - BOUNDARY_EPSILON - south) / dy) * SLAB_COUNT);
    let s1 = Math.floor(((maxY + BOUNDARY_EPSILON - south) / dy) * SLAB_COUNT);
    if (s0 < 0) s0 = 0;
    if (s0 >= SLAB_COUNT) s0 = SLAB_COUNT - 1;
    if (s1 < 0) s1 = 0;
    if (s1 >= SLAB_COUNT) s1 = SLAB_COUNT - 1;
    for (let s = s0; s <= s1; s += 1) {
      bucketLists[s].push(i);
    }
  }

  return {
    xs,
    ys,
    n,
    west,
    south,
    east,
    north,
    dy,
    slabs: bucketLists.map((list) => new Int32Array(list)),
  };
}

/**
 * Validates and compiles a geography catalog payload into a fast, immutable structure.
 * Exported so unit tests can exercise both synthetic polygons and fail-visible validation.
 */
export function validateAndCompileCatalog(
  raw: unknown,
  expectedScheme?: GeographyScheme,
  options: { enforceOfficialIds?: boolean } = {},
): CompiledCatalog {
  if (raw === null || typeof raw !== 'object' || Array.isArray(raw)) {
    throw new Error('Invalid geography asset: top-level payload must be an object');
  }
  const obj = raw as Record<string, unknown>;
  const scheme = obj.scheme;
  if (scheme !== 'police' && scheme !== 'community') {
    throw new Error('Invalid geography asset: scheme must be police or community');
  }
  if (expectedScheme !== undefined && scheme !== expectedScheme) {
    throw new Error(`Invalid geography asset: expected scheme ${expectedScheme}, got ${scheme}`);
  }

  const version = assertNonEmptyString(obj.version, 'version');
  const snapshotDate = assertNonEmptyString(obj.snapshotDate, 'snapshotDate');
  const geometryUpdatedAt = assertNonEmptyString(obj.geometryUpdatedAt, 'geometryUpdatedAt');

  if (obj.source === null || typeof obj.source !== 'object' || Array.isArray(obj.source)) {
    throw new Error('Invalid geography asset: source must be an object');
  }
  const srcObj = obj.source as Record<string, unknown>;
  const source = {
    name: assertNonEmptyString(srcObj.name, 'source.name'),
    url: assertNonEmptyString(srcObj.url, 'source.url'),
    dataUrl: assertNonEmptyString(srcObj.dataUrl, 'source.dataUrl'),
    attribution: assertNonEmptyString(srcObj.attribution, 'source.attribution'),
    note: assertNonEmptyString(srcObj.note, 'source.note'),
  };

  if (!Array.isArray(obj.features) || obj.features.length === 0) {
    throw new Error('Invalid geography asset: features must be a non-empty array');
  }

  const enforceOfficial = options.enforceOfficialIds ?? false;
  if (enforceOfficial) {
    const expectedCount = EXPECTED_FEATURE_COUNTS[scheme];
    if (obj.features.length !== expectedCount) {
      throw new Error(
        `Invalid geography asset: expected ${expectedCount} features for ${scheme}, got ${obj.features.length}`,
      );
    }
  }

  const seenIds = new Set<string>();
  const compiledFeatures: CompiledFeature[] = [];
  const publicFeatures: GeographyFeature[] = [];

  for (let fi = 0; fi < obj.features.length; fi += 1) {
    const rawFeat = obj.features[fi];
    if (rawFeat === null || typeof rawFeat !== 'object' || Array.isArray(rawFeat)) {
      throw new Error(`Invalid geography asset: features[${fi}] must be an object`);
    }
    const feat = rawFeat as Record<string, unknown>;
    const id = assertNonEmptyString(feat.id, `features[${fi}].id`);
    if (!CANONICAL_ID_PATTERN.test(id)) {
      throw new Error(`Invalid geography asset: features[${fi}].id "${id}" is not a canonical decimal string`);
    }
    const numId = Number(id);
    if (!Number.isSafeInteger(numId) || numId <= 0 || String(numId) !== id) {
      throw new Error(`Invalid geography asset: features[${fi}].id "${id}" is not a positive canonical integer`);
    }
    if (seenIds.has(id)) {
      throw new Error(`Invalid geography asset: duplicate feature id "${id}"`);
    }
    seenIds.add(id);

    const name = assertNonEmptyString(feat.name, `features[${fi}].name`);
    const sourceLabel = assertNonEmptyString(feat.sourceLabel, `features[${fi}].sourceLabel`);

    if (!Array.isArray(feat.bbox) || feat.bbox.length !== 4) {
      throw new Error(`Invalid geography asset: features[${fi}].bbox must be a 4-number tuple`);
    }
    const [bWest, bSouth, bEast, bNorth] = feat.bbox;
    if (
      typeof bWest !== 'number' ||
      typeof bSouth !== 'number' ||
      typeof bEast !== 'number' ||
      typeof bNorth !== 'number' ||
      !Number.isFinite(bWest) ||
      !Number.isFinite(bSouth) ||
      !Number.isFinite(bEast) ||
      !Number.isFinite(bNorth) ||
      bWest >= bEast ||
      bSouth >= bNorth
    ) {
      throw new Error(`Invalid geography asset: features[${fi}].bbox is malformed`);
    }

    if (feat.geometry === null || typeof feat.geometry !== 'object' || Array.isArray(feat.geometry)) {
      throw new Error(`Invalid geography asset: features[${fi}].geometry must be an object`);
    }
    const geom = feat.geometry as Record<string, unknown>;
    if (geom.type !== 'MultiPolygon') {
      throw new Error(`Invalid geography asset: features[${fi}].geometry.type must be MultiPolygon`);
    }
    if (!Array.isArray(geom.coordinates) || geom.coordinates.length === 0) {
      throw new Error(`Invalid geography asset: features[${fi}].geometry.coordinates must be non-empty`);
    }

    let cWest = Number.POSITIVE_INFINITY;
    let cSouth = Number.POSITIVE_INFINITY;
    let cEast = Number.NEGATIVE_INFINITY;
    let cNorth = Number.NEGATIVE_INFINITY;

    const compiledPolys: CompiledRing[][] = [];
    const cleanCoordinates: number[][][][] = [];

    for (let pi = 0; pi < geom.coordinates.length; pi += 1) {
      const rawPoly = geom.coordinates[pi];
      if (!Array.isArray(rawPoly) || rawPoly.length === 0) {
        throw new Error(
          `Invalid geography asset: features[${fi}].geometry.coordinates[${pi}] must be a non-empty polygon`,
        );
      }
      const compiledRings: CompiledRing[] = [];
      const cleanRings: number[][][] = [];
      for (let ri = 0; ri < rawPoly.length; ri += 1) {
        const ring = compileRing(
          rawPoly[ri],
          `features[${fi}](id=${id}).polygon[${pi}].ring[${ri}]`,
        );
        compiledRings.push(ring);
        if (ring.west < cWest) cWest = ring.west;
        if (ring.east > cEast) cEast = ring.east;
        if (ring.south < cSouth) cSouth = ring.south;
        if (ring.north > cNorth) cNorth = ring.north;

        const cleanPositions: number[][] = new Array(ring.n);
        for (let vi = 0; vi < ring.n; vi += 1) {
          cleanPositions[vi] = [ring.xs[vi], ring.ys[vi]];
        }
        cleanRings.push(cleanPositions);
      }
      compiledPolys.push(compiledRings);
      cleanCoordinates.push(cleanRings);
    }

    const bbox: BoundingBox = [cWest, cSouth, cEast, cNorth];

    compiledFeatures.push({
      id,
      numId,
      name,
      sourceLabel,
      west: cWest,
      south: cSouth,
      east: cEast,
      north: cNorth,
      polygons: compiledPolys,
    });

    publicFeatures.push({
      id,
      name,
      sourceLabel,
      bbox,
      geometry: {
        type: 'MultiPolygon',
        coordinates: cleanCoordinates,
      },
    });
  }

  // Deterministic numeric ordering by ID so lowest numeric tie-break is structural.
  compiledFeatures.sort((a, b) => a.numId - b.numId);
  publicFeatures.sort((a, b) => Number(a.id) - Number(b.id));

  const orderedIds = compiledFeatures.map((f) => f.id);
  if (enforceOfficial) {
    const expectedIds = scheme === 'police' ? EXPECTED_POLICE_IDS : EXPECTED_COMMUNITY_IDS;
    if (
      orderedIds.length !== expectedIds.length ||
      orderedIds.some((id, index) => id !== expectedIds[index])
    ) {
      throw new Error(`Invalid geography asset: feature IDs for ${scheme} do not match official catalog`);
    }
  }

  const response: GeographyResponse = deepFreeze({
    scheme,
    version,
    snapshotDate,
    geometryUpdatedAt,
    source,
    features: publicFeatures,
  });

  return {
    response,
    features: Object.freeze(compiledFeatures),
    knownIds: new Set(orderedIds),
    orderedIds: Object.freeze(orderedIds),
  };
}

/**
 * Evaluates point (px=lon, py=lat) against a compiled closed ring:
 *   0  -> on ring boundary (vertex or segment, inclusive)
 *   1  -> strictly inside ring interior
 *  -1  -> strictly outside ring
 */
export function ringContainment(px: number, py: number, ring: CompiledRing): -1 | 0 | 1 {
  if (
    px < ring.west - BOUNDARY_EPSILON ||
    px > ring.east + BOUNDARY_EPSILON ||
    py < ring.south - BOUNDARY_EPSILON ||
    py > ring.north + BOUNDARY_EPSILON
  ) {
    return -1;
  }

  let slabIdx = Math.floor(((py - ring.south) / ring.dy) * SLAB_COUNT);
  if (slabIdx < 0) slabIdx = 0;
  else if (slabIdx >= SLAB_COUNT) slabIdx = SLAB_COUNT - 1;

  const segs = ring.slabs[slabIdx];
  const { xs, ys } = ring;
  let inside = false;

  for (let k = 0; k < segs.length; k += 1) {
    const i = segs[k];
    const x1 = xs[i];
    const y1 = ys[i];
    const x2 = xs[i + 1];
    const y2 = ys[i + 1];

    const minX = x1 <= x2 ? x1 : x2;
    const maxX = x1 <= x2 ? x2 : x1;
    const minY = y1 <= y2 ? y1 : y2;
    const maxY = y1 <= y2 ? y2 : y1;

    if (
      px >= minX - BOUNDARY_EPSILON &&
      px <= maxX + BOUNDARY_EPSILON &&
      py >= minY - BOUNDARY_EPSILON &&
      py <= maxY + BOUNDARY_EPSILON
    ) {
      const dx = x2 - x1;
      const dy = y2 - y1;
      const cross = dx * (py - y1) - dy * (px - x1);
      const scale = Math.abs(dx) + Math.abs(dy);
      if (Math.abs(cross) <= BOUNDARY_EPSILON * (scale > 1.0 ? scale : 1.0)) {
        return 0;
      }
    }

    if (y1 > py !== y2 > py) {
      const xInt = x1 + ((py - y1) * (x2 - x1)) / (y2 - y1);
      if (px === xInt) return 0;
      if (px < xInt) inside = !inside;
    }
  }

  return inside ? 1 : -1;
}

/**
 * Evaluates point (px=lon, py=lat) against a polygon (exterior ring + 0..k hole rings):
 * - Exterior ring boundary -> included (true)
 * - Exterior ring outside -> excluded (false)
 * - Hole ring boundary -> included (true)
 * - Hole ring interior -> excluded (false)
 */
export function polygonContainsPoint(
  px: number,
  py: number,
  polygon: readonly CompiledRing[],
): boolean {
  const ext = ringContainment(px, py, polygon[0]);
  if (ext === 0) return true;
  if (ext === -1) return false;

  for (let i = 1; i < polygon.length; i += 1) {
    const hole = ringContainment(px, py, polygon[i]);
    if (hole === 0) return true;
    if (hole === 1) return false;
  }

  return true;
}

/**
 * Classifies (latitude, longitude) against a compiled catalog.
 * Features are pre-sorted by ascending numeric ID, so the first matching feature
 * deterministically wins any shared boundary or overlapping polygon tie.
 */
export function classifyPointInCatalog(
  catalog: CompiledCatalog,
  latitude: unknown,
  longitude: unknown,
): string | null {
  if (typeof latitude !== 'number' || typeof longitude !== 'number') return null;
  if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) return null;
  if (latitude < -90 || latitude > 90 || longitude < -180 || longitude > 180) return null;

  const features = catalog.features;
  for (let i = 0; i < features.length; i += 1) {
    const feat = features[i];
    if (
      longitude < feat.west - BOUNDARY_EPSILON ||
      longitude > feat.east + BOUNDARY_EPSILON ||
      latitude < feat.south - BOUNDARY_EPSILON ||
      latitude > feat.north + BOUNDARY_EPSILON
    ) {
      continue;
    }
    const polys = feat.polygons;
    for (let j = 0; j < polys.length; j += 1) {
      if (polygonContainsPoint(longitude, latitude, polys[j])) {
        return feat.id;
      }
    }
  }

  return null;
}

/**
 * Bounded LRU cache for coordinate-to-area classification.
 */
export class CoordinateClassificationCache {
  private readonly map = new Map<string, string | null>();
  private hits = 0;
  private misses = 0;
  private evictions = 0;

  constructor(private readonly maxEntries: number = MAX_CLASSIFICATION_CACHE_ENTRIES) {
    if (!Number.isInteger(maxEntries) || maxEntries < 1) {
      throw new Error('CoordinateClassificationCache maxEntries must be a positive integer');
    }
  }

  getOrCompute(key: string, compute: () => string | null): string | null {
    if (this.map.has(key)) {
      const value = this.map.get(key) ?? null;
      this.hits += 1;
      this.map.delete(key);
      this.map.set(key, value);
      return value;
    }

    this.misses += 1;
    const value = compute();
    this.map.set(key, value);
    while (this.map.size > this.maxEntries) {
      const oldest = this.map.keys().next().value;
      if (oldest === undefined) break;
      this.map.delete(oldest);
      this.evictions += 1;
    }
    return value;
  }

  stats(): { size: number; hits: number; misses: number; evictions: number; maxEntries: number } {
    return {
      size: this.map.size,
      hits: this.hits,
      misses: this.misses,
      evictions: this.evictions,
      maxEntries: this.maxEntries,
    };
  }
}

let cachedCatalogs: Readonly<Record<GeographyScheme, CompiledCatalog>> | null = null;
const processClassificationCache = new CoordinateClassificationCache(MAX_CLASSIFICATION_CACHE_ENTRIES);

function loadOfficialCatalog(scheme: GeographyScheme): CompiledCatalog {
  const assetPath = path.join(projectRoot, 'shared', 'geography', `${scheme}.json`);
  const rawText = fs.readFileSync(assetPath, 'utf8');
  const parsed: unknown = JSON.parse(rawText);
  return validateAndCompileCatalog(parsed, scheme, { enforceOfficialIds: true });
}

/**
 * Loads and validates both official geography catalogs once per process.
 * Static geometry and versions remain immutable for the lifetime of the process so
 * SQLite's ReadCache can never serve stale area memberships across an asset edit.
 */
export function ensureGeographyCatalogs(): Readonly<Record<GeographyScheme, CompiledCatalog>> {
  if (!cachedCatalogs) {
    cachedCatalogs = Object.freeze({
      police: loadOfficialCatalog('police'),
      community: loadOfficialCatalog('community'),
    });
  }
  return cachedCatalogs;
}

export function getCompiledGeography(scheme: GeographyScheme): CompiledCatalog {
  const catalogs = ensureGeographyCatalogs();
  return catalogs[scheme];
}

export function getGeographyResponse(scheme: GeographyScheme): GeographyResponse {
  return getCompiledGeography(scheme).response;
}

export function knownAreaIdsForScheme(scheme: GeographyScheme): ReadonlySet<string> {
  return getCompiledGeography(scheme).knownIds;
}

export function orderedAreaIdsForScheme(scheme: GeographyScheme): readonly string[] {
  return getCompiledGeography(scheme).orderedIds;
}

/**
 * Pure helper returning each selected polygon exterior's coordinate bounds expanded by
 * BOUNDARY_EPSILON, in canonical ascending numeric feature order.
 *
 * Bounds are derived strictly from the compiled exterior ring coordinates (never from the
 * supplied asset `bbox` metadata), matching the exact rejection guard inside `ringContainment`.
 */
export function selectedAreaComponentBounds(
  catalog: CompiledCatalog,
  selectedIds: Iterable<string>,
): readonly CandidateAreaBounds[] {
  const selected = new Set<string>();
  for (const id of selectedIds) {
    if (typeof id === 'string' && catalog.knownIds.has(id)) {
      selected.add(id);
    }
  }
  if (selected.size === 0) {
    return Object.freeze([]);
  }

  const bounds: CandidateAreaBounds[] = [];
  for (let fi = 0; fi < catalog.features.length; fi += 1) {
    const feat = catalog.features[fi];
    if (!selected.has(feat.id)) continue;
    for (let pi = 0; pi < feat.polygons.length; pi += 1) {
      const exterior = feat.polygons[pi][0];
      bounds.push(
        Object.freeze({
          featureId: feat.id,
          polygonIndex: pi,
          south: exterior.south - BOUNDARY_EPSILON,
          north: exterior.north + BOUNDARY_EPSILON,
          west: exterior.west - BOUNDARY_EPSILON,
          east: exterior.east + BOUNDARY_EPSILON,
        }),
      );
    }
  }

  return Object.freeze(bounds);
}

/**
 * Deterministic coordinate classification backed by the bounded process-wide LRU cache.
 */
export function classifyAtlasArea(
  scheme: unknown,
  latitude: unknown,
  longitude: unknown,
): string | null {
  if (scheme !== 'police' && scheme !== 'community') return null;
  if (typeof latitude !== 'number' || typeof longitude !== 'number') return null;
  if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) return null;
  if (latitude < -90 || latitude > 90 || longitude < -180 || longitude > 180) return null;

  const catalog = getCompiledGeography(scheme);
  const normLat = latitude === 0 ? 0 : latitude;
  const normLon = longitude === 0 ? 0 : longitude;
  const key = `${scheme}:${normLat}:${normLon}`;

  return processClassificationCache.getOrCompute(key, () =>
    classifyPointInCatalog(catalog, normLat, normLon),
  );
}

/**
 * Registers the deterministic `atlas_area(scheme, latitude, longitude)` scalar on a
 * SQLite database connection without modifying any tables or rows.
 */
export function registerGeographyFunctions(db: DatabaseSync): void {
  // Eagerly validate vendored geography assets so invalid assets fail visibly on connection setup.
  ensureGeographyCatalogs();
  db.function(
    'atlas_area',
    { deterministic: true },
    (scheme: unknown, latitude: unknown, longitude: unknown) =>
      classifyAtlasArea(scheme, latitude, longitude),
  );
}

export function pointOnSegment(
  px: number,
  py: number,
  x1: number,
  y1: number,
  x2: number,
  y2: number,
): boolean {
  const minX = Math.min(x1, x2);
  const maxX = Math.max(x1, x2);
  const minY = Math.min(y1, y2);
  const maxY = Math.max(y1, y2);
  if (px < minX - BOUNDARY_EPSILON || px > maxX + BOUNDARY_EPSILON || py < minY - BOUNDARY_EPSILON || py > maxY + BOUNDARY_EPSILON) {
    return false;
  }
  const dx = x2 - x1;
  const dy = y2 - y1;
  const cross = dx * (py - y1) - dy * (px - x1);
  const scale = Math.abs(dx) + Math.abs(dy);
  return Math.abs(cross) <= BOUNDARY_EPSILON * (scale > 1.0 ? scale : 1.0);
}

export function pointOnRingBoundary(px: number, py: number, ring: [number, number][]): boolean {
  for (let i = 0; i < ring.length - 1; i++) {
    const [x1, y1] = ring[i];
    const [x2, y2] = ring[i + 1];
    if (pointOnSegment(px, py, x1, y1, x2, y2)) {
      return true;
    }
  }
  return false;
}

export function pointInPolygonRings(
  lon: number,
  lat: number,
  poly: { exterior: [number, number][]; holes: [number, number][][]; bbox: [number, number, number, number] },
): boolean {
  const compiledPoly = [
    compileRing(poly.exterior, 'poly exterior'),
    ...poly.holes.map((h, i) => compileRing(h, `poly hole ${i}`)),
  ];
  return polygonContainsPoint(lon, lat, compiledPoly);
}

export function classifyCoordinateDirect(
  scheme: GeographyScheme,
  latitude: number,
  longitude: number,
): string | null {
  const cat = getCompiledGeography(scheme);
  return classifyPointInCatalog(cat, latitude, longitude);
}

export function classificationCacheStats() {
  return processClassificationCache.stats();
}

export function clearClassificationCache(): void {
  // No-op or reset for tests
}

export const registerAtlasAreaFunction = registerGeographyFunctions;
export const classifyArea = classifyAtlasArea;

export function getGeographyCatalog(scheme: GeographyScheme) {
  const compiled = getCompiledGeography(scheme);
  const featuresById = new Map<string, GeographyFeature>();
  for (const f of compiled.response.features) {
    featuresById.set(f.id, f);
  }
  return {
    response: compiled.response,
    orderedFeatures: compiled.response.features,
    featuresById,
    indexedFeatures: compiled.features,
  };
}
