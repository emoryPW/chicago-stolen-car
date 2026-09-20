/**
 * Strict query validation. Every rejected input returns a sanitized 400 message that never
 * echoes source data or private identifiers. Accepted values are still bound as SQL
 * parameters downstream; validation is defence in depth, not the only protection.
 */

export class HttpError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
    this.name = 'HttpError';
  }
}

export type View = 'analytics' | 'records';
export type MapMode = 'points' | 'heatmap';

export interface Filters {
  /** null = all types, [] = explicitly none. */
  types: string[] | null;
  from: string | null;
  to: string | null;
  q: string | null;
  source: string | null;
  view: View;
}

export interface Paging {
  limit: number;
  offset: number;
}

export interface MapParams {
  mode: MapMode;
  cell: number;
}

export const MAP_POINT_LIMIT = 3000;
const MAX_Q_LENGTH = 120;
const TYPE_PATTERN = /^[A-Z0-9_-]{1,16}$/;
const SOURCE_PATTERN = /^[a-z0-9-]{1,40}$/;
const Q_PATTERN = /^[A-Za-z0-9 .,'/#&-]*$/;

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
  if (typeof value === 'string') return value;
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
): Filters {
  const rawTypes = single(query, 'types');
  let types: string[] | null = null;
  if (rawTypes !== undefined) {
    const trimmed = rawTypes.trim();
    if (trimmed === '') {
      // Explicit "no record types selected": a valid, empty selection.
      types = [];
    } else {
      const codes = trimmed.split(',').map((part) => part.trim().toUpperCase());
      for (const code of codes) {
        if (!TYPE_PATTERN.test(code)) {
          throw new HttpError(400, 'Invalid types: use comma-separated short record type codes');
        }
      }
      types = Array.from(new Set(codes));
    }
  }

  const from = parseDate(query, 'from');
  const to = parseDate(query, 'to');
  if (from && to && from > to) {
    throw new HttpError(400, 'Invalid date range: from must not be later than to');
  }

  const rawQ = single(query, 'q');
  let q: string | null = null;
  if (rawQ !== undefined && rawQ.trim() !== '') {
    const value = rawQ.trim();
    if (value.length > MAX_Q_LENGTH) {
      throw new HttpError(400, `Invalid q: maximum ${MAX_Q_LENGTH} characters`);
    }
    if (!Q_PATTERN.test(value)) {
      throw new HttpError(400, 'Invalid q: only letters, digits, spaces and . , \' / # & - are allowed');
    }
    q = value.toUpperCase();
  }

  const rawSource = single(query, 'source');
  let source: string | null = null;
  if (rawSource !== undefined && rawSource.trim() !== '') {
    const value = rawSource.trim();
    if (!SOURCE_PATTERN.test(value) || !knownSourceIds.includes(value)) {
      throw new HttpError(400, 'Invalid source: unknown source id');
    }
    source = value;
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

  return { types, from, to, q, source, view };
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

export function parseMapParams(query: Record<string, QueryValue>): MapParams {
  const rawMode = single(query, 'mode');
  let mode: MapMode = 'points';
  if (rawMode !== undefined && rawMode.trim() !== '') {
    const value = rawMode.trim();
    if (value !== 'points' && value !== 'heatmap') {
      throw new HttpError(400, 'Invalid mode: expected points or heatmap');
    }
    mode = value;
  }

  const rawCell = single(query, 'cell');
  let cell = 0.005;
  if (rawCell !== undefined && rawCell.trim() !== '') {
    const value = rawCell.trim();
    if (!/^\d*(\.\d+)?$/.test(value) || value === '.') {
      throw new HttpError(400, 'Invalid cell: expected a decimal degree value');
    }
    const parsed = Number.parseFloat(value);
    if (!Number.isFinite(parsed) || parsed < 0.002 || parsed > 0.05) {
      throw new HttpError(400, 'Invalid cell: expected a value between 0.002 and 0.05 degrees');
    }
    cell = parsed;
  }

  return { mode, cell };
}

/** Escapes LIKE wildcards so a user query cannot widen its own match. */
export function likePattern(value: string): string {
  return `%${value.replace(/[\\%_]/g, (match) => `\\${match}`)}%`;
}
