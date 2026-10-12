/**
 * Strict query validation. Every rejected input returns a sanitized 400 message that never
 * echoes source data or private identifiers. Accepted values are still bound as SQL
 * parameters downstream; validation is defence in depth, not the only protection.
 */

import {
  BBOX_EAST_MAX,
  BBOX_NORTH_MAX,
  BBOX_SOUTH_MIN,
  BBOX_WEST_MIN,
  DATED_FILTERS,
  LOCATION_METHODS,
  MAP_CELL_MAX,
  MAP_CELL_MIN,
  MAP_DEFAULT_CELL_SIZE,
  MAP_DEFAULT_ZOOM,
  MAP_POINT_LIMIT,
  MAP_ZOOM_MAX,
  MAP_ZOOM_MIN,
  MAX_SOURCES_FILTER,
  WEEKDAY_MAX,
  WEEKDAY_MIN,
  type BoundingBox,
  type DatedFilter,
  type Filters,
  type GeographyScheme,
  type IsoWeekday,
  type KnownLocationMethod,
  type MapMode,
  type MapParams,
  type NormalizedFilters,
  type Paging,
  type View,
  type ViewMode,
} from '../shared/api';
import { getGeographyCatalog } from './geography';

export {
  BBOX_EAST_MAX,
  BBOX_NORTH_MAX,
  BBOX_SOUTH_MIN,
  BBOX_WEST_MIN,
  DATED_FILTERS,
  LOCATION_METHODS,
  MAP_CELL_MAX,
  MAP_CELL_MIN,
  MAP_DEFAULT_CELL_SIZE,
  MAP_DEFAULT_ZOOM,
  MAP_POINT_LIMIT,
  MAP_ZOOM_MAX,
  MAP_ZOOM_MIN,
  MAX_SOURCES_FILTER,
  WEEKDAY_MAX,
  WEEKDAY_MIN,
  type BoundingBox,
  type DatedFilter,
  type Filters,
  type GeographyScheme,
  type IsoWeekday,
  type KnownLocationMethod,
  type MapMode,
  type MapParams,
  type NormalizedFilters,
  type Paging,
  type View,
  type ViewMode,
};

export class HttpError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
    this.name = 'HttpError';
  }
}

export const MAX_Q_LENGTH = 120;
export const MAX_TYPES_FILTER = 32;
export const MAX_LOCATIONS_FILTER = 16;
export const MAX_WEEKDAYS_FILTER = 7;
export const MAX_AREAS_FILTER = 77;
const MAX_PARAM_LENGTH = 1024;
const TYPE_PATTERN = /^[A-Z0-9_-]{1,16}$/;
const SOURCE_PATTERN = /^[a-z0-9-]{1,40}$/;
const Q_PATTERN = /^[A-Za-z0-9 .,'/#&-]*$/;
const DECIMAL_NUMBER_PATTERN = /^[+-]?(?:\d+\.?\d*|\.\d+)$/;
const CANONICAL_DECIMAL_ID_PATTERN = /^[1-9]\d*$/;

export type QueryValue = undefined | string | string[] | Record<string, unknown>;
export type QueryLike = Record<string, QueryValue>;

/** Express query objects carry nested types this module deliberately rejects. */
export function asQuery(query: unknown): QueryLike {
  return (query ?? {}) as QueryLike;
}

/** Repeated or structured query parameters are rejected rather than silently coerced. */
function single(query: Record<string, QueryValue>, name: string): string | undefined {
  const value = query[name];
  if (value === undefined) return undefined;
  if (typeof value === 'string') {
    if (value.length > MAX_PARAM_LENGTH) {
      throw new HttpError(400, `Invalid ${name}: parameter value exceeds maximum length`);
    }
    return value;
  }
  throw new HttpError(400, `Invalid ${name}: provide the parameter at most once`);
}

export function isValidDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const year = Number(value.slice(0, 4));
  const month = Number(value.slice(5, 7));
  const day = Number(value.slice(8, 10));
  if (year < 1900 || year > 2999 || month < 1 || month > 12 || day < 1) return false;
  const leap = (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
  const lengths = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  return day <= lengths[month - 1];
}

function parseDate(query: Record<string, QueryValue>, name: string): string | null {
  const raw = single(query, name);
  if (raw === undefined || raw.trim() === '') return null;
  const value = raw.trim();
  if (!isValidDate(value)) {
    throw new HttpError(400, `Invalid ${name}: expected a real calendar date as YYYY-MM-DD`);
  }
  return value;
}

export function parseFilters(
  query: Record<string, QueryValue>,
  knownSourceIds: readonly string[],
): NormalizedFilters {
  const rawTypes = single(query, 'types');
  let types: string[] | null = null;
  if (rawTypes !== undefined) {
    const trimmed = rawTypes.trim();
    if (trimmed === '') {
      // Explicit "no record types selected": a valid, empty selection.
      types = [];
    } else {
      const codes = trimmed.split(',').map((part) => part.trim().toUpperCase());
      if (codes.length > MAX_TYPES_FILTER) {
        throw new HttpError(400, `Invalid types: maximum ${MAX_TYPES_FILTER} record types`);
      }
      for (const code of codes) {
        if (!TYPE_PATTERN.test(code)) {
          throw new HttpError(400, 'Invalid types: use comma-separated short record type codes');
        }
      }
      types = Array.from(new Set(codes)).sort();
    }
  }

  const from = parseDate(query, 'from');
  const to = parseDate(query, 'to');
  if (from && to && from > to) {
    throw new HttpError(400, 'Invalid date range: from must not be later than to');
  }

  const rawDated = single(query, 'dated');
  let dated: DatedFilter = 'all';
  if (rawDated !== undefined) {
    const value = rawDated.trim();
    if (value !== 'all' && value !== 'known' && value !== 'unknown') {
      throw new HttpError(400, 'Invalid dated: expected all, known or unknown');
    }
    dated = value;
  }
  if (dated === 'unknown' && (from !== null || to !== null)) {
    throw new HttpError(
      400,
      'Invalid dated: dated=unknown cannot be combined with from or to date bounds',
    );
  }

  const rawQ = single(query, 'q');
  let q: string | null = null;
  if (rawQ !== undefined && rawQ.trim() !== '') {
    const value = rawQ.trim();
    if (value.length > MAX_Q_LENGTH) {
      throw new HttpError(400, `Invalid q: maximum ${MAX_Q_LENGTH} characters`);
    }
    if (!Q_PATTERN.test(value)) {
      throw new HttpError(
        400,
        "Invalid q: only letters, digits, spaces and . , ' / # & - are allowed",
      );
    }
    q = value.toUpperCase();
  }

  const rawSource = single(query, 'source');
  const rawSources = single(query, 'sources');
  if (rawSource !== undefined && rawSources !== undefined) {
    throw new HttpError(400, 'Invalid sources: do not combine source and sources parameters');
  }

  let source: string | null = null;
  let sources: string[] | null = null;
  if (rawSource !== undefined && rawSource.trim() !== '') {
    const value = rawSource.trim();
    if (!SOURCE_PATTERN.test(value) || !knownSourceIds.includes(value)) {
      throw new HttpError(400, 'Invalid source: unknown source id');
    }
    source = value;
    sources = [value];
  }

  if (rawSources !== undefined) {
    const trimmed = rawSources.trim();
    if (trimmed === '') {
      // Explicit "no sources selected": a valid, empty selection.
      sources = [];
    } else {
      const parts = trimmed.split(',').map((part) => part.trim());
      if (parts.length > MAX_SOURCES_FILTER) {
        throw new HttpError(400, `Invalid sources: maximum ${MAX_SOURCES_FILTER} source ids`);
      }
      for (const part of parts) {
        if (!SOURCE_PATTERN.test(part) || !knownSourceIds.includes(part)) {
          throw new HttpError(400, 'Invalid sources: unknown source id');
        }
      }
      const unique = new Set(parts);
      sources = knownSourceIds.filter((id) => unique.has(id));
      if (sources.length === 1) {
        source = sources[0];
      }
    }
  }

  const rawLocations = single(query, 'locations');
  let locations: KnownLocationMethod[] | null = null;
  if (rawLocations !== undefined) {
    const trimmed = rawLocations.trim();
    if (trimmed === '') {
      // Explicit "no location methods selected": a valid, empty selection.
      locations = [];
    } else {
      const parts = trimmed.split(',').map((part) => part.trim());
      if (parts.length > MAX_LOCATIONS_FILTER) {
        throw new HttpError(400, `Invalid locations: maximum ${MAX_LOCATIONS_FILTER} location methods`);
      }
      for (const part of parts) {
        if (!(LOCATION_METHODS as readonly string[]).includes(part)) {
          throw new HttpError(
            400,
            'Invalid locations: expected comma-separated values from source, block-centroid, unmapped',
          );
        }
      }
      const unique = new Set(parts as KnownLocationMethod[]);
      locations = LOCATION_METHODS.filter((method) => unique.has(method));
    }
  }

  const rawBbox = single(query, 'bbox');
  let bbox: BoundingBox | null = null;
  if (rawBbox !== undefined) {
    const trimmed = rawBbox.trim();
    if (trimmed === '') {
      throw new HttpError(
        400,
        'Invalid bbox: expected west,south,east,north with -180 <= west < east <= 180 and -90 <= south < north <= 90',
      );
    }
    const parts = trimmed.split(',').map((part) => part.trim());
    if (parts.length !== 4 || parts.some((part) => part === '' || !DECIMAL_NUMBER_PATTERN.test(part))) {
      throw new HttpError(
        400,
        'Invalid bbox: expected west,south,east,north with -180 <= west < east <= 180 and -90 <= south < north <= 90',
      );
    }
    const [west, south, east, north] = parts.map(Number);
    if (
      !Number.isFinite(west) ||
      !Number.isFinite(south) ||
      !Number.isFinite(east) ||
      !Number.isFinite(north) ||
      west < BBOX_WEST_MIN ||
      east > BBOX_EAST_MAX ||
      south < BBOX_SOUTH_MIN ||
      north > BBOX_NORTH_MAX ||
      west >= east ||
      south >= north
    ) {
      throw new HttpError(
        400,
        'Invalid bbox: expected west,south,east,north with -180 <= west < east <= 180 and -90 <= south < north <= 90',
      );
    }
    bbox = [west, south, east, north];
  }

  const rawWeekdays = single(query, 'weekdays');
  let weekdays: IsoWeekday[] | null = null;
  if (rawWeekdays !== undefined) {
    const trimmed = rawWeekdays.trim();
    if (trimmed === '') {
      // Explicit "no weekdays selected": a valid, empty selection.
      weekdays = [];
    } else {
      const parts = trimmed.split(',').map((part) => part.trim());
      if (parts.length > MAX_WEEKDAYS_FILTER) {
        throw new HttpError(400, `Invalid weekdays: maximum ${MAX_WEEKDAYS_FILTER} weekdays`);
      }
      for (const part of parts) {
        if (!/^[1-7]$/.test(part)) {
          throw new HttpError(
            400,
            'Invalid weekdays: expected comma-separated integers from 1 (Monday) to 7 (Sunday)',
          );
        }
      }
      const unique = Array.from(new Set(parts.map((part) => Number(part) as IsoWeekday))).sort(
        (a, b) => a - b,
      );
      weekdays = unique;
    }
  }
  if (weekdays !== null && weekdays.length > 0 && dated === 'unknown') {
    throw new HttpError(
      400,
      'Invalid weekdays: nonempty weekdays cannot be combined with dated=unknown',
    );
  }

  const rawAreaScheme = single(query, 'areaScheme');
  let areaScheme: GeographyScheme = 'police';
  if (rawAreaScheme !== undefined) {
    const trimmed = rawAreaScheme.trim();
    if (trimmed !== 'police' && trimmed !== 'community') {
      throw new HttpError(400, 'Invalid areaScheme: expected police or community');
    }
    areaScheme = trimmed;
  }

  const rawAreas = single(query, 'areas');
  let areas: string[] | null = null;
  if (rawAreas !== undefined) {
    const trimmed = rawAreas.trim();
    if (trimmed === '') {
      // Explicit "no areas selected": a valid, empty selection.
      areas = [];
    } else {
      const parts = trimmed.split(',').map((part) => part.trim());
      if (parts.length > MAX_AREAS_FILTER) {
        throw new HttpError(400, `Invalid areas: maximum ${MAX_AREAS_FILTER} area ids`);
      }
      const catalog = getGeographyCatalog(areaScheme);
      for (const part of parts) {
        if (!CANONICAL_DECIMAL_ID_PATTERN.test(part) || !catalog.featuresById.has(part)) {
          throw new HttpError(400, `Invalid areas: unknown or malformed area id for ${areaScheme}`);
        }
      }
      areas = Array.from(new Set(parts)).sort((a, b) => Number(a) - Number(b));
    }
  }

  const rawView = single(query, 'view');
  let view: View = 'analytics';
  if (rawView !== undefined && rawView.trim() !== '') {
    const value = rawView.trim();
    if (value !== 'analytics' && value !== 'records') {
      throw new HttpError(400, 'Invalid view: expected analytics or records');
    }
    view = value;
  }

  return { types, from, to, q, source, sources, locations, dated, view, bbox, weekdays, areas, areaScheme };
}

/** Resolves the effective list of selected source IDs in registered-source order. */
export function selectedSourceIds(
  filters: Filters,
  knownSourceIds: readonly string[],
): string[] {
  if (filters.sources !== undefined && filters.sources !== null) {
    if (filters.sources.length === 0) return [];
    const allowed = new Set(filters.sources);
    return knownSourceIds.filter((id) => allowed.has(id));
  }
  if (filters.source !== null) {
    return knownSourceIds.filter((id) => id === filters.source);
  }
  return [...knownSourceIds];
}

function parseNonNegativeInt(
  query: Record<string, QueryValue>,
  name: string,
  fallback: number,
  max: number | null,
): number {
  const raw = single(query, name);
  if (raw === undefined || raw.trim() === '') return fallback;
  const value = raw.trim();
  if (!/^\d{1,9}$/.test(value)) {
    throw new HttpError(400, `Invalid ${name}: expected a nonnegative integer`);
  }
  const parsed = Number.parseInt(value, 10);
  if (!Number.isSafeInteger(parsed)) {
    throw new HttpError(400, `Invalid ${name}: expected a safe integer`);
  }
  if (max !== null && parsed > max) {
    throw new HttpError(400, `Invalid ${name}: maximum ${max}`);
  }
  return parsed;
}

export function parsePaging(query: Record<string, QueryValue>): Paging {
  return {
    limit: parseNonNegativeInt(query, 'limit', 25, 100),
    offset: parseNonNegativeInt(query, 'offset', 0, null),
  };
}

export function parseGeographyScheme(
  query: Record<string, QueryValue>,
  paramName = 'scheme',
): GeographyScheme {
  const raw = single(query, paramName);
  if (raw === undefined) return 'police';
  const value = raw.trim();
  if (value !== 'police' && value !== 'community') {
    throw new HttpError(400, `Invalid ${paramName}: expected police or community`);
  }
  return value;
}

export function parseMapParams(query: Record<string, QueryValue>): MapParams {
  const rawMode = single(query, 'mode');
  const rawCell = single(query, 'cell');
  const rawZoom = single(query, 'zoom');
  const scheme = parseGeographyScheme(query, 'scheme');

  let mode: MapMode = 'points';
  if (rawMode !== undefined && rawMode.trim() !== '') {
    const value = rawMode.trim();
    if (value !== 'points' && value !== 'heatmap' && value !== 'clusters' && value !== 'districts') {
      throw new HttpError(400, 'Invalid mode: expected points, heatmap, clusters or districts');
    }
    mode = value;
  }

  if ((mode === 'clusters' || mode === 'districts') && rawCell !== undefined) {
    throw new HttpError(400, `Invalid cell: cell parameter is not supported when mode=${mode}`);
  }

  let cell = MAP_DEFAULT_CELL_SIZE;
  if (rawCell !== undefined && rawCell.trim() !== '') {
    const value = rawCell.trim();
    if (!/^\d*(\.\d+)?$/.test(value) || value === '.') {
      throw new HttpError(400, 'Invalid cell: expected a decimal degree value');
    }
    const parsed = Number.parseFloat(value);
    if (!Number.isFinite(parsed) || parsed < MAP_CELL_MIN || parsed > MAP_CELL_MAX) {
      throw new HttpError(400, 'Invalid cell: expected a value between 0.002 and 0.05 degrees');
    }
    cell = parsed;
  }

  let zoom = MAP_DEFAULT_ZOOM;
  if (rawZoom !== undefined) {
    const value = rawZoom.trim();
    if (!/^\d{1,2}$/.test(value)) {
      throw new HttpError(
        400,
        `Invalid zoom: expected an integer between ${MAP_ZOOM_MIN} and ${MAP_ZOOM_MAX}`,
      );
    }
    const parsed = Number.parseInt(value, 10);
    if (parsed < MAP_ZOOM_MIN || parsed > MAP_ZOOM_MAX) {
      throw new HttpError(
        400,
        `Invalid zoom: expected an integer between ${MAP_ZOOM_MIN} and ${MAP_ZOOM_MAX}`,
      );
    }
    zoom = parsed;
  }

  return { mode, cell, zoom, scheme };
}

/** Escapes LIKE wildcards so a user query cannot widen its own match. */
export function likePattern(value: string): string {
  return `%${value.replace(/[\\%_]/g, (match) => `\\${match}`)}%`;
}
