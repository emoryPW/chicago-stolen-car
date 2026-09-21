import type { ViewMode } from '../types/api';

/**
 * The client filter model.
 *
 * `types === null` means "every record type, including codes this build has never
 * seen". `types === []` means "no record types at all" and is sent to the API as an
 * explicitly empty `types=` parameter — per docs/API.md, omitted means all and empty
 * means none, so the two states must never collapse into one.
 *
 * `from`/`to` default to null: the Atlas shows ALL dates by default so that undated
 * CPD rows stay visible instead of silently vanishing behind a date window.
 */
export interface Filters {
  types: string[] | null;
  from: string | null;
  to: string | null;
  q: string;
  source: string | null;
  view: ViewMode;
}

export const DEFAULT_FILTERS: Filters = {
  types: null,
  from: null,
  to: null,
  q: '',
  source: null,
  view: 'analytics',
};

export interface TypePreset {
  id: string;
  label: string;
  /** null = all types (also future/unknown codes). */
  types: string[] | null;
  description: string;
}

/**
 * Presets are shortcuts over the same type model; every preset state is also
 * reachable with the individual checkboxes. REPOSS is deliberately not folded into
 * "all tows": a repossession is not automatically a police or private tow record
 * (docs/SOURCES.md).
 */
export const TYPE_PRESETS: TypePreset[] = [
  {
    id: 'tow-only',
    label: 'Municipal tow only',
    types: ['TOW'],
    description: 'City tow records (TOW) alone.',
  },
  {
    id: 'all-tows',
    label: 'All tows',
    types: ['TOW', 'PVTTOW'],
    description: 'Municipal (TOW) and private (PVTTOW) tow records.',
  },
  {
    id: 'tows-stolen',
    label: 'Tows + stolen',
    types: ['TOW', 'PVTTOW', 'STLVEH'],
    description: 'Both tow types plus stolen-vehicle records.',
  },
  {
    id: 'all',
    label: 'All record types',
    types: null,
    description: 'Every record type in the database, including codes added later.',
  },
];

function sameCodeSet(a: readonly string[], b: readonly string[]): boolean {
  if (a.length !== b.length) return false;
  const left = [...a].sort();
  const right = [...b].sort();
  return left.every((code, index) => code === right[index]);
}

/** Which preset (if any) exactly describes the current selection. */
export function activePresetId(types: string[] | null): string | null {
  for (const preset of TYPE_PRESETS) {
    if (preset.types === null) {
      if (types === null) return preset.id;
      continue;
    }
    if (types !== null && sameCodeSet(types, preset.types)) return preset.id;
  }
  return null;
}

export function isTypeSelected(types: string[] | null, code: string): boolean {
  return types === null ? true : types.includes(code);
}

/** True when the user has explicitly selected no record types (a valid, empty query). */
export function isEmptyTypeSelection(types: string[] | null): boolean {
  return types !== null && types.length === 0;
}

/**
 * Toggle one code. Expanding a selection back to "everything currently known"
 * returns null (all types) so newly discovered codes keep appearing; unchecking
 * from "all" materialises the known codes minus that one.
 */
export function toggleType(
  types: string[] | null,
  code: string,
  knownCodes: readonly string[],
): string[] | null {
  const base = types === null ? [...knownCodes] : [...types];
  const next = base.includes(code) ? base.filter((c) => c !== code) : [...base, code];
  if (knownCodes.length > 0 && sameCodeSet(next, knownCodes)) return null;
  return orderCodes(next, knownCodes);
}

function orderCodes(codes: string[], knownCodes: readonly string[]): string[] {
  const rank = new Map(knownCodes.map((code, index) => [code, index]));
  return [...new Set(codes)].sort((a, b) => {
    const ra = rank.get(a) ?? Number.MAX_SAFE_INTEGER;
    const rb = rank.get(b) ?? Number.MAX_SAFE_INTEGER;
    return ra === rb ? a.localeCompare(b) : ra - rb;
  });
}

/** Client-side guard for states the API answers with 400. */
export function validateFilters(filters: Filters): string | null {
  const { from, to } = filters;
  if (from && !/^\d{4}-\d{2}-\d{2}$/.test(from)) return 'Start date must be a YYYY-MM-DD date.';
  if (to && !/^\d{4}-\d{2}-\d{2}$/.test(to)) return 'End date must be a YYYY-MM-DD date.';
  if (from && to && from > to) return 'The start date is after the end date.';
  return null;
}

/** Serialise the filter model into the exact query parameters of docs/API.md. */
export function buildFilterParams(filters: Filters): URLSearchParams {
  const params = new URLSearchParams();
  if (filters.types !== null) params.set('types', filters.types.join(','));
  if (filters.from) params.set('from', filters.from);
  if (filters.to) params.set('to', filters.to);
  const q = filters.q.trim();
  if (q) params.set('q', q);
  if (filters.source) params.set('source', filters.source);
  params.set('view', filters.view);
  return params;
}

/** Stable string used both as the request query and as a React effect key. */
export function filterKey(filters: Filters): string {
  return buildFilterParams(filters).toString();
}

export function countActiveFilters(filters: Filters): number {
  let active = 0;
  if (filters.types !== null) active += 1;
  if (filters.from) active += 1;
  if (filters.to) active += 1;
  if (filters.q.trim()) active += 1;
  if (filters.source) active += 1;
  if (filters.view !== DEFAULT_FILTERS.view) active += 1;
  return active;
}
