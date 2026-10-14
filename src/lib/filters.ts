import type {
  BoundingBox,
  DatedFilter,
  GeographyScheme,
  IsoWeekday,
  KnownLocationMethod,
  SourceFilterSelection,
  ViewMode,
} from '../types/api';
import {
  BBOX_EAST_MAX,
  BBOX_NORTH_MAX,
  BBOX_SOUTH_MIN,
  BBOX_WEST_MIN,
  ISO_WEEKDAYS,
  LOCATION_METHODS,
  MAX_SOURCES_FILTER,
  WEEKDAY_MAX,
  WEEKDAY_MIN,
} from '../types/api';
import { recentWindow } from './dates';
import { formatDateRange } from './format';
import { locationMethodLabel } from './geo';
import { sourceName } from './sources';
import type { TypeCatalogEntry } from './typeCatalog';
import { OFFICIAL_TYPE_LABELS, typeLabel } from './typeCatalog';

/**
 * The client filter model.
 *
 * `types === null`, `sources === null` and `locations === null` mean "every value in
 * that dimension, including codes this build has never seen". An empty array `[]` means
 * "explicitly none" and is sent to the API as an empty parameter (`types=`, `sources=`,
 * `locations=`, `weekdays=`) — per docs/API.md, omitted means all and empty means none, so the two
 * states never collapse into one.
 *
 * `from`/`to` default to null and `dated` defaults to `'all'`: the Atlas shows ALL
 * dates by default so that undated CPD rows stay visible instead of silently vanishing
 * behind a date window.
 */
export interface Filters {
  types: string[] | null;
  from: string | null;
  to: string | null;
  q: string;
  source: string | null;
  sources?: string[] | null;
  locations?: KnownLocationMethod[] | null;
  dated?: DatedFilter;
  view: ViewMode;
  bbox?: BoundingBox | null;
  weekdays?: IsoWeekday[] | null;
  /** Official polygon membership: omitted/null = unrestricted, [] = explicitly none. */
  areas?: string[] | null;
  areaScheme?: GeographyScheme;
}

export const DEFAULT_FILTERS: Filters = {
  types: null,
  from: null,
  to: null,
  q: '',
  source: null,
  sources: null,
  locations: null,
  dated: 'all',
  view: 'analytics',
  bbox: null,
  weekdays: null,
  areas: null,
  areaScheme: 'police',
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

export interface SourceTypePreset {
  id: 'crime-reports' | 'fmc-tows';
  label: string;
  sources: string[];
  types: string[];
  description: string;
}

/**
 * Combined source + record-type presets. Per docs/VISUALIZATION.md, these alter ONLY
 * their labeled source and record-type dimensions, never date bounds, datedness,
 * locations, block search or counting view.
 */
export const SOURCE_TYPE_PRESETS: SourceTypePreset[] = [
  {
    id: 'crime-reports',
    label: 'Crime reports',
    sources: ['chicago-crimes'],
    types: ['STLVEH'],
    description: 'Selects Chicago crime reports and Stolen vehicle (STLVEH) only.',
  },
  {
    id: 'fmc-tows',
    label: 'Find My Car tows',
    sources: ['cpd-find-my-car'],
    types: ['TOW', 'PVTTOW'],
    description: 'Selects Find My Car search and Tow + Private tow (TOW, PVTTOW) only.',
  },
];

export interface LocationPreset {
  id: 'all' | 'mapped' | 'unmapped' | 'none';
  label: string;
  locations: KnownLocationMethod[] | null;
  description: string;
}

export const LOCATION_PRESETS: LocationPreset[] = [
  {
    id: 'all',
    label: 'All locations',
    locations: null,
    description: 'Every record regardless of geography provenance, mapped or unmapped.',
  },
  {
    id: 'mapped',
    label: 'Mapped only',
    locations: ['source', 'block-centroid'],
    description: 'Records with official block-level coordinates or an approximate block centroid.',
  },
  {
    id: 'unmapped',
    label: 'Unmapped only',
    locations: ['unmapped'],
    description: 'Records with no mapped coordinates.',
  },
  {
    id: 'none',
    label: 'None',
    locations: [],
    description: 'Select no location methods. The query stays valid and returns nothing.',
  },
];

export interface DatedOption {
  value: DatedFilter;
  label: string;
  hint: string;
}

export const DATED_OPTIONS: DatedOption[] = [
  {
    value: 'all',
    label: 'All dates & undated',
    hint: 'Includes records with a known event date and records with no event date.',
  },
  {
    value: 'known',
    label: 'Known date only',
    hint: 'Excludes records that have no recorded event date.',
  },
  {
    value: 'unknown',
    label: 'No event date only',
    hint: 'Only records without an event date. Clears any start or end date bound and weekday selection.',
  },
];

export interface WeekdayPreset {
  id: 'all' | 'weekdays' | 'weekends' | 'none';
  label: string;
  weekdays: IsoWeekday[] | null;
  description: string;
}

export const WEEKDAY_PRESETS: WeekdayPreset[] = [
  {
    id: 'all',
    label: 'All',
    weekdays: null,
    description: 'Every calendar weekday, plus undated records when event-date presence allows.',
  },
  {
    id: 'weekdays',
    label: 'Weekdays',
    weekdays: [1, 2, 3, 4, 5],
    description: 'Monday through Friday only (switches to Known date only).',
  },
  {
    id: 'weekends',
    label: 'Weekends',
    weekdays: [6, 7],
    description: 'Saturday and Sunday only (switches to Known date only).',
  },
  {
    id: 'none',
    label: 'None',
    weekdays: [],
    description: 'Select no weekdays. The query stays valid and returns nothing.',
  },
];

export const WEEKDAY_SHORT_NAMES: Record<IsoWeekday, string> = {
  1: 'Mon',
  2: 'Tue',
  3: 'Wed',
  4: 'Thu',
  5: 'Fri',
  6: 'Sat',
  7: 'Sun',
};

export const WEEKDAY_LONG_NAMES: Record<IsoWeekday, string> = {
  1: 'Monday',
  2: 'Tuesday',
  3: 'Wednesday',
  4: 'Thursday',
  5: 'Friday',
  6: 'Saturday',
  7: 'Sunday',
};

function sameNumberSet(a: readonly number[], b: readonly number[]): boolean {
  if (a.length !== b.length) return false;
  const left = [...a].sort((x, y) => x - y);
  const right = [...b].sort((x, y) => x - y);
  return left.every((val, index) => val === right[index]);
}

function sameCodeSet(a: readonly string[], b: readonly string[]): boolean {
  if (a.length !== b.length) return false;
  const left = [...a].sort();
  const right = [...b].sort();
  return left.every((code, index) => code === right[index]);
}

function orderCodes<T extends string>(codes: readonly T[], knownCodes: readonly T[]): T[] {
  const rank = new Map<string, number>(knownCodes.map((code, index) => [code, index]));
  return Array.from(new Set(codes)).sort((a, b) => {
    const ra = rank.get(a) ?? Number.MAX_SAFE_INTEGER;
    const rb = rank.get(b) ?? Number.MAX_SAFE_INTEGER;
    return ra === rb ? a.localeCompare(b) : ra - rb;
  });
}

/** Which type preset (if any) exactly describes the current type selection. */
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
 * from "all" materialises the known codes minus that one. Unknown codes already in
 * `types` are always preserved.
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

/** Effective source selection list (`null` = all, `[]` = none, `[...]` = subset). */
export function effectiveSources(
  selection: SourceFilterSelection | readonly string[] | null | undefined,
): readonly string[] | null {
  if (selection === null || selection === undefined) return null;
  if (Array.isArray(selection)) return selection;
  const obj = selection as SourceFilterSelection;
  if (obj.sources !== undefined && obj.sources !== null) return obj.sources;
  if (obj.source) return [obj.source];
  return null;
}

export function isSourceSelected(
  selection: SourceFilterSelection | readonly string[] | null | undefined,
  sourceId: string,
): boolean {
  const active = effectiveSources(selection);
  return active === null ? true : active.includes(sourceId);
}

export function isEmptySourceSelection(
  selection: SourceFilterSelection | readonly string[] | null | undefined,
): boolean {
  const active = effectiveSources(selection);
  return active !== null && active.length === 0;
}

export function toggleSource(
  sources: readonly string[] | null | undefined,
  sourceId: string,
  knownSourceIds: readonly string[],
  legacySource: string | null = null,
): string[] | null {
  const base =
    sources !== undefined && sources !== null
      ? [...sources]
      : legacySource
        ? [legacySource]
        : [...knownSourceIds];
  const next = base.includes(sourceId)
    ? base.filter((id) => id !== sourceId)
    : [...base, sourceId];
  if (knownSourceIds.length > 0 && sameCodeSet(next, knownSourceIds)) return null;
  return orderCodes(next, knownSourceIds);
}

export function applySourceTypePreset(
  filters: Filters,
  presetId: SourceTypePreset['id'],
): Filters {
  const preset = SOURCE_TYPE_PRESETS.find((item) => item.id === presetId);
  if (!preset) return filters;
  return {
    ...filters,
    source: null,
    sources: [...preset.sources],
    types: [...preset.types],
  };
}

export function activeSourceTypePresetId(
  filters: Pick<Filters, 'source' | 'sources' | 'types'>,
): SourceTypePreset['id'] | null {
  const activeSources = effectiveSources(filters);
  if (activeSources === null || filters.types === null) return null;
  for (const preset of SOURCE_TYPE_PRESETS) {
    if (sameCodeSet(activeSources, preset.sources) && sameCodeSet(filters.types, preset.types)) {
      return preset.id;
    }
  }
  return null;
}

export function isLocationSelected(
  locations: readonly KnownLocationMethod[] | null | undefined,
  method: KnownLocationMethod,
): boolean {
  return locations === null || locations === undefined ? true : locations.includes(method);
}

export function isEmptyLocationSelection(
  locations: readonly KnownLocationMethod[] | null | undefined,
): boolean {
  return Array.isArray(locations) && locations.length === 0;
}

export function toggleLocation(
  locations: readonly KnownLocationMethod[] | null | undefined,
  method: KnownLocationMethod,
  knownMethods: readonly KnownLocationMethod[] = LOCATION_METHODS,
): KnownLocationMethod[] | null {
  const base =
    locations === null || locations === undefined ? [...knownMethods] : [...locations];
  const next = base.includes(method)
    ? base.filter((item) => item !== method)
    : [...base, method];
  if (knownMethods.length > 0 && sameCodeSet(next, knownMethods)) return null;
  return orderCodes(next, knownMethods);
}

export function activeLocationPresetId(
  locations: readonly KnownLocationMethod[] | null | undefined,
): LocationPreset['id'] | null {
  if (locations === null || locations === undefined) return 'all';
  if (locations.length === 0) return 'none';
  if (sameCodeSet(locations, ['source', 'block-centroid'])) return 'mapped';
  if (sameCodeSet(locations, ['unmapped'])) return 'unmapped';
  return null;
}

export function isWeekdaySelected(
  weekdays: readonly IsoWeekday[] | null | undefined,
  day: IsoWeekday,
): boolean {
  return weekdays === null || weekdays === undefined ? true : weekdays.includes(day);
}

export function isEmptyWeekdaySelection(
  weekdays: readonly IsoWeekday[] | null | undefined,
): boolean {
  return Array.isArray(weekdays) && weekdays.length === 0;
}

export function toggleWeekday(
  weekdays: readonly IsoWeekday[] | null | undefined,
  day: IsoWeekday,
): IsoWeekday[] | null {
  const base =
    weekdays === null || weekdays === undefined ? [...ISO_WEEKDAYS] : [...weekdays];
  const next = base.includes(day) ? base.filter((item) => item !== day) : [...base, day];
  if (sameNumberSet(next, ISO_WEEKDAYS)) return null;
  return Array.from(new Set(next)).sort((a, b) => a - b) as IsoWeekday[];
}

export function activeWeekdayPresetId(
  weekdays: readonly IsoWeekday[] | null | undefined,
): WeekdayPreset['id'] | null {
  if (weekdays === null || weekdays === undefined) return 'all';
  if (weekdays.length === 0) return 'none';
  if (sameNumberSet(weekdays, [1, 2, 3, 4, 5])) return 'weekdays';
  if (sameNumberSet(weekdays, [6, 7])) return 'weekends';
  return null;
}

/**
 * Selecting weekdays switches dated to 'known' when specific days are selected.
 * Clearing weekday selection (null or empty) leaves dated intact.
 */
export function applyWeekdaysFilter(
  filters: Filters,
  weekdays: readonly IsoWeekday[] | null,
): Filters {
  let nextDated = filters.dated ?? 'all';
  if (weekdays !== null && weekdays.length > 0) {
    nextDated = 'known';
  }
  return {
    ...filters,
    weekdays: weekdays === null ? null : [...weekdays].sort((a, b) => a - b) as IsoWeekday[],
    dated: nextDated,
  };
}

/**
 * Apply or clear an explicit geographic bounding box [west, south, east, north].
 */
export function applyBboxFilter(
  filters: Filters,
  bbox: BoundingBox | null,
): Filters {
  return {
    ...filters,
    bbox: bbox ? ([...bbox] as BoundingBox) : null,
  };
}

/**
 * Canonicalize area IDs as deduplicated, numeric-sorted decimal strings.
 */
export function canonicalizeAreaIds(ids: readonly string[]): string[] {
  const unique = new Set<string>();
  for (const raw of ids) {
    const trimmed = String(raw).trim();
    if (!trimmed) continue;
    const num = Number(trimmed);
    if (Number.isInteger(num) && num > 0) {
      unique.add(String(num));
    } else {
      unique.add(trimmed);
    }
  }
  return Array.from(unique).sort((a, b) => {
    const na = Number(a);
    const nb = Number(b);
    if (Number.isFinite(na) && Number.isFinite(nb) && na !== nb) return na - nb;
    return a.localeCompare(b);
  });
}

export function isAreaSelected(
  areas: readonly string[] | null | undefined,
  areaId: string,
): boolean {
  if (areas === null || areas === undefined) return true;
  const canonical = String(Number(areaId));
  return areas.includes(areaId) || areas.includes(canonical);
}

export function isEmptyAreaSelection(
  areas: readonly string[] | null | undefined,
): boolean {
  return Array.isArray(areas) && areas.length === 0;
}

export function toggleAreaId(
  areas: readonly string[] | null | undefined,
  areaId: string,
  knownAreaIds: readonly string[] = [],
): string[] | null {
  const canonicalId = Number.isInteger(Number(areaId)) && Number(areaId) > 0
    ? String(Number(areaId))
    : areaId.trim();
  const canonicalKnown = canonicalizeAreaIds(knownAreaIds);
  const base =
    areas === null || areas === undefined
      ? canonicalKnown.length > 0
        ? [...canonicalKnown]
        : []
      : canonicalizeAreaIds(areas);
  const next = base.includes(canonicalId)
    ? base.filter((id) => id !== canonicalId)
    : [...base, canonicalId];
  if (canonicalKnown.length > 0 && sameCodeSet(next, canonicalKnown)) return null;
  return canonicalizeAreaIds(next);
}

export function applyAreasFilter(
  filters: Filters,
  areas: readonly string[] | null,
  scheme?: GeographyScheme,
): Filters {
  const nextScheme = scheme ?? filters.areaScheme ?? 'police';
  return {
    ...filters,
    areas: areas === null ? null : canonicalizeAreaIds(areas),
    areaScheme: nextScheme,
  };
}

/**
 * Switching boundary scheme clears incompatible area selections while preserving all other filters.
 */
export function applyAreaScheme(
  filters: Filters,
  nextScheme: GeographyScheme,
  validIdsForNextScheme?: readonly string[],
): Filters {
  const currentScheme = filters.areaScheme ?? 'police';
  if (currentScheme === nextScheme) {
    return { ...filters, areaScheme: nextScheme };
  }
  let nextAreas: string[] | null = null;
  if (
    validIdsForNextScheme &&
    Array.isArray(filters.areas) &&
    filters.areas.length > 0
  ) {
    const validSet = new Set(canonicalizeAreaIds(validIdsForNextScheme));
    const kept = canonicalizeAreaIds(filters.areas).filter((id) => validSet.has(id));
    nextAreas = kept.length > 0 ? kept : null;
  }
  return {
    ...filters,
    areaScheme: nextScheme,
    areas: nextAreas,
  };
}

/**
 * Selecting `dated = 'unknown'` clears any date bounds and clears any weekday selection;
 * otherwise sets `dated` while preserving existing bounds.
 */
export function applyDatedFilter(filters: Filters, dated: DatedFilter): Filters {
  if (dated === 'unknown') {
    return {
      ...filters,
      dated: 'unknown',
      from: null,
      to: null,
      weekdays: null,
    };
  }
  return {
    ...filters,
    dated,
  };
}

/**
 * Entering any date bound selects `dated = 'known'` so `dated=unknown` never conflicts
 * with a date bound. Clearing bounds via the "All dates" preset resets `dated` to `'all'`.
 */
export function applyDateBounds(
  filters: Filters,
  bounds: { from?: string | null; to?: string | null },
  resetDatedWhenCleared = false,
): Filters {
  const nextFrom = bounds.from !== undefined ? bounds.from || null : filters.from;
  const nextTo = bounds.to !== undefined ? bounds.to || null : filters.to;
  let nextDated: DatedFilter = filters.dated ?? 'all';
  if (nextFrom || nextTo) {
    nextDated = 'known';
  } else if (resetDatedWhenCleared || nextDated === 'unknown') {
    nextDated = 'all';
  }
  return {
    ...filters,
    from: nextFrom,
    to: nextTo,
    dated: nextDated,
  };
}

/** Source id of the Chicago Police Find My Car copy; the only source rolling windows cover. */
export const CPD_SOURCE_ID = 'cpd-find-my-car';

/** True when the selection is exactly the CPD Find My Car source (new `sources` or legacy `source`). */
export function isCpdOnlySelection(filters: Filters): boolean {
  const active = effectiveSources(filters);
  return active !== null && active.length === 1 && active[0] === CPD_SOURCE_ID;
}

/**
 * Select a rolling CPD window: dates become the last `days` calendar days including today
 * (America/Chicago), the source scope becomes CPD only and `dated` becomes `known`. Every
 * other dimension (record types, locations, block search, bbox, weekdays, areas, counting
 * view) is preserved; record types are never reset.
 */
export function applyRecentWindow(
  filters: Filters,
  days: number,
  today: Date | string,
): Filters {
  return {
    ...applyDateBounds(filters, recentWindow(days, today)),
    source: null,
    sources: [CPD_SOURCE_ID],
  };
}

/**
 * Whether `filters` still express the active rolling window for `today`: CPD only, known
 * dates, and exactly the window's bounds. Used to keep or clear the explicit rolling intent
 * after an edit, and to roll the window forward when the Chicago day changes.
 */
export function matchesRecentWindow(
  filters: Filters,
  days: number,
  today: Date | string,
): boolean {
  const window = recentWindow(days, today);
  return (
    isCpdOnlySelection(filters) &&
    (filters.dated ?? 'all') === 'known' &&
    filters.from === window.from &&
    filters.to === window.to
  );
}

/**
 * Roll an active rolling window to a new Chicago day without touching anything else.
 * Returns the same object when nothing changes, and null when the filters are no longer
 * CPD-only (the rolling intent has ended and manual ranges must not be overwritten).
 */
export function rollRecentWindow(
  filters: Filters,
  days: number,
  today: Date | string,
): Filters | null {
  if (!isCpdOnlySelection(filters)) return null;
  if (matchesRecentWindow(filters, days, today)) return filters;
  return { ...filters, ...recentWindow(days, today), dated: 'known' };
}

/** True when any combinable dimension (`types`, `sources`, `locations`, `weekdays`, `areas`) is explicitly empty. */
export function isEmptySelection(filters: Filters): boolean {
  return (
    isEmptyTypeSelection(filters.types) ||
    isEmptySourceSelection(filters) ||
    isEmptyLocationSelection(filters.locations) ||
    isEmptyWeekdaySelection(filters.weekdays) ||
    isEmptyAreaSelection(filters.areas)
  );
}

export function describeEmptySelection(filters: Filters): string | null {
  const emptyDimensions: string[] = [];
  if (isEmptySourceSelection(filters)) emptyDimensions.push('sources');
  if (isEmptyTypeSelection(filters.types)) emptyDimensions.push('record types');
  if (isEmptyLocationSelection(filters.locations)) emptyDimensions.push('location methods');
  if (isEmptyWeekdaySelection(filters.weekdays)) emptyDimensions.push('calendar weekdays');
  if (isEmptyAreaSelection(filters.areas)) emptyDimensions.push('administrative areas');
  if (emptyDimensions.length === 0) return null;
  if (emptyDimensions.length === 1) {
    return `No ${emptyDimensions[0]} are selected.`;
  }
  return `No ${emptyDimensions.slice(0, -1).join(', ')} or ${emptyDimensions[emptyDimensions.length - 1]} are selected.`;
}

export interface ActiveFilterChip {
  id: string;
  label: string;
  removeLabel: string;
  nextFilters: Filters;
}

/**
 * Removable scope chips for active filter constraints. Preserves unknown record-type
 * codes and leaves unrelated filter dimensions intact when removing a chip.
 */
export function activeFilterChips(
  filters: Filters,
  options: {
    catalog?: readonly TypeCatalogEntry[];
    sourceNames?: Record<string, string>;
    areaNames?: Record<string, string>;
  } = {},
): ActiveFilterChip[] {
  const { catalog = [], sourceNames = {}, areaNames = {} } = options;
  const chips: ActiveFilterChip[] = [];

  const activeSources = effectiveSources(filters);
  if (activeSources !== null) {
    const valueText =
      activeSources.length === 0
        ? 'None'
        : activeSources.map((id) => sourceName(id, sourceNames)).join(', ');
    chips.push({
      id: 'sources',
      label: `Sources: ${valueText}`,
      removeLabel: 'Remove source filter',
      nextFilters: { ...filters, source: null, sources: null },
    });
  }

  if (filters.types !== null) {
    const valueText =
      filters.types.length === 0
        ? 'None'
        : filters.types
            .map((code) => {
              const label = typeLabel(code, [...catalog]);
              return label === code ? code : `${label} (${code})`;
            })
            .join(', ');
    chips.push({
      id: 'types',
      label: `Types: ${valueText}`,
      removeLabel: 'Remove record type filter',
      nextFilters: { ...filters, types: null },
    });
  }

  if (filters.locations !== undefined && filters.locations !== null) {
    const locPreset = activeLocationPresetId(filters.locations);
    const valueText =
      filters.locations.length === 0
        ? 'None'
        : locPreset === 'mapped'
          ? 'Mapped only'
          : locPreset === 'unmapped'
            ? 'Unmapped only'
            : filters.locations.map((method) => locationMethodLabel(method)).join(', ');
    chips.push({
      id: 'locations',
      label: `Geography: ${valueText}`,
      removeLabel: 'Remove geography filter',
      nextFilters: { ...filters, locations: null },
    });
  }

  if (filters.areas !== undefined && filters.areas !== null) {
    const scheme = filters.areaScheme ?? 'police';
    const schemeTitle = scheme === 'community' ? 'Community areas' : 'Police districts';
    const canonicalAreas = canonicalizeAreaIds(filters.areas);
    const valueText =
      canonicalAreas.length === 0
        ? 'None'
        : canonicalAreas
            .map((id) => {
              const name = areaNames[id];
              return name ? `${name} (${id})` : scheme === 'community' ? `Area ${id}` : `District ${id}`;
            })
            .join(', ');
    chips.push({
      id: 'areas',
      label: `${schemeTitle}: ${valueText}`,
      removeLabel: 'Remove administrative area filter',
      nextFilters: { ...filters, areas: null },
    });
  }

  if (filters.weekdays !== undefined && filters.weekdays !== null) {
    const preset = activeWeekdayPresetId(filters.weekdays);
    const valueText =
      filters.weekdays.length === 0
        ? 'None'
        : preset === 'weekdays'
          ? 'Mon–Fri'
          : preset === 'weekends'
            ? 'Sat–Sun'
            : filters.weekdays.map((day) => WEEKDAY_SHORT_NAMES[day]).join(', ');
    chips.push({
      id: 'weekdays',
      label: `Weekdays: ${valueText}`,
      removeLabel: 'Remove weekday filter',
      nextFilters: { ...filters, weekdays: null },
    });
  }

  if (filters.bbox !== undefined && filters.bbox !== null) {
    const [west, south, east, north] = filters.bbox;
    chips.push({
      id: 'bbox',
      label: `Area bounds: ${west.toFixed(3)}, ${south.toFixed(3)} to ${east.toFixed(3)}, ${north.toFixed(3)}`,
      removeLabel: 'Remove area bounds filter',
      nextFilters: { ...filters, bbox: null },
    });
  }

  const dated = filters.dated ?? 'all';
  if (filters.from || filters.to) {
    chips.push({
      id: 'dates',
      label: `Event date: ${formatDateRange(filters.from, filters.to)}`,
      removeLabel: 'Remove event date filter',
      nextFilters: { ...filters, from: null, to: null, dated: 'all' },
    });
  } else if (dated === 'known') {
    chips.push({
      id: 'dates',
      label: 'Event date: Known date only',
      removeLabel: 'Remove event date filter',
      nextFilters: { ...filters, dated: 'all' },
    });
  } else if (dated === 'unknown') {
    chips.push({
      id: 'dates',
      label: 'Event date: No event date only',
      removeLabel: 'Remove event date filter',
      nextFilters: { ...filters, dated: 'all' },
    });
  }

  const trimmedQuery = filters.q.trim();
  if (trimmedQuery) {
    chips.push({
      id: 'q',
      label: `Block: ${trimmedQuery}`,
      removeLabel: 'Remove block search filter',
      nextFilters: { ...filters, q: '' },
    });
  }

  if (filters.view !== DEFAULT_FILTERS.view) {
    chips.push({
      id: 'view',
      label: 'View: All source rows',
      removeLabel: 'Reset counting view to Analytics',
      nextFilters: { ...filters, view: 'analytics' },
    });
  }

  return chips;
}

/** Client-side guard for states the API answers with 400. */
export function validateFilters(filters: Filters): string | null {
  const { from, to } = filters;
  if (from && !/^\d{4}-\d{2}-\d{2}$/.test(from)) return 'Start date must be a YYYY-MM-DD date.';
  if (to && !/^\d{4}-\d{2}-\d{2}$/.test(to)) return 'End date must be a YYYY-MM-DD date.';
  if (from && to && from > to) return 'The start date is after the end date.';
  if (filters.dated === 'unknown' && (from || to)) {
    return 'Records with no event date cannot be combined with a start or end date.';
  }
  if (
    filters.dated === 'unknown' &&
    Array.isArray(filters.weekdays) &&
    filters.weekdays.length > 0
  ) {
    return 'Records with no event date cannot be combined with a weekday selection.';
  }
  if (Array.isArray(filters.weekdays)) {
    for (const day of filters.weekdays) {
      if (!Number.isInteger(day) || day < WEEKDAY_MIN || day > WEEKDAY_MAX) {
        return `Weekdays must be integers between ${WEEKDAY_MIN} (Monday) and ${WEEKDAY_MAX} (Sunday).`;
      }
    }
  }
  if (
    filters.areaScheme !== undefined &&
    filters.areaScheme !== 'police' &&
    filters.areaScheme !== 'community'
  ) {
    return 'Boundary scheme must be police or community.';
  }
  if (Array.isArray(filters.areas)) {
    if (filters.areas.length > 100) {
      return 'At most 100 administrative areas may be selected.';
    }
    for (const id of filters.areas) {
      if (!/^[1-9]\d*$/.test(String(id).trim())) {
        return 'Administrative area IDs must be canonical positive integers.';
      }
    }
  }
  if (filters.bbox !== undefined && filters.bbox !== null) {
    if (!Array.isArray(filters.bbox) || filters.bbox.length !== 4) {
      return 'Geographic bounds must contain four coordinates.';
    }
    const [west, south, east, north] = filters.bbox;
    if (
      !Number.isFinite(west) ||
      !Number.isFinite(south) ||
      !Number.isFinite(east) ||
      !Number.isFinite(north)
    ) {
      return 'Geographic bounds coordinates must be finite numbers.';
    }
    if (west < BBOX_WEST_MIN || east > BBOX_EAST_MAX || west >= east) {
      return `Geographic longitude bounds must satisfy ${BBOX_WEST_MIN} <= west < east <= ${BBOX_EAST_MAX}.`;
    }
    if (south < BBOX_SOUTH_MIN || north > BBOX_NORTH_MAX || south >= north) {
      return `Geographic latitude bounds must satisfy ${BBOX_SOUTH_MIN} <= south < north <= ${BBOX_NORTH_MAX}.`;
    }
  }
  if (filters.source && filters.sources !== undefined && filters.sources !== null) {
    return 'Cannot combine single-source and multi-source parameters.';
  }
  if (Array.isArray(filters.sources) && filters.sources.length > MAX_SOURCES_FILTER) {
    return `At most ${MAX_SOURCES_FILTER} sources may be selected.`;
  }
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
  if (filters.sources !== undefined && filters.sources !== null) {
    params.set('sources', filters.sources.join(','));
  } else if (filters.source) {
    params.set('source', filters.source);
  }
  if (filters.locations !== undefined && filters.locations !== null) {
    params.set('locations', filters.locations.join(','));
  }
  if (filters.dated && filters.dated !== 'all') {
    params.set('dated', filters.dated);
  }
  if (filters.weekdays !== undefined && filters.weekdays !== null) {
    const sorted = Array.from(new Set(filters.weekdays)).sort((a, b) => a - b);
    params.set('weekdays', sorted.join(','));
  }
  if (filters.areas !== undefined && filters.areas !== null) {
    const canonical = canonicalizeAreaIds(filters.areas);
    params.set('areas', canonical.join(','));
    if (filters.areaScheme && filters.areaScheme !== 'police') {
      params.set('areaScheme', filters.areaScheme);
    }
  } else if (filters.areaScheme && filters.areaScheme !== 'police') {
    params.set('areaScheme', filters.areaScheme);
  }
  if (filters.bbox !== undefined && filters.bbox !== null) {
    params.set('bbox', filters.bbox.join(','));
  }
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
  if (!filters.from && !filters.to && filters.dated && filters.dated !== 'all') {
    active += 1;
  }
  if (filters.q.trim()) active += 1;
  if ((filters.sources !== undefined && filters.sources !== null) || Boolean(filters.source)) {
    active += 1;
  }
  if (filters.locations !== undefined && filters.locations !== null) {
    active += 1;
  }
  if (filters.weekdays !== undefined && filters.weekdays !== null) {
    active += 1;
  }
  if (filters.areas !== undefined && filters.areas !== null) {
    active += 1;
  }
  if (filters.bbox !== undefined && filters.bbox !== null) {
    active += 1;
  }
  if (filters.view !== DEFAULT_FILTERS.view) active += 1;
  return active;
}

export { OFFICIAL_TYPE_LABELS };
