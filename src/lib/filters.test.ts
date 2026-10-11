import { describe, expect, it } from 'vitest';
import {
  DEFAULT_FILTERS,
  activeFilterChips,
  activeLocationPresetId,
  activePresetId,
  activeSourceTypePresetId,
  applyDateBounds,
  applyDatedFilter,
  applySourceTypePreset,
  buildFilterParams,
  countActiveFilters,
  describeEmptySelection,
  filterKey,
  isEmptyLocationSelection,
  isEmptySelection,
  isEmptySourceSelection,
  isEmptyTypeSelection,
  isLocationSelected,
  isSourceSelected,
  isTypeSelected,
  toggleLocation,
  toggleSource,
  toggleType,
  validateFilters,
} from './filters';
import type { Filters } from './filters';

const KNOWN = ['TOW', 'PVTTOW', 'STLVEH', 'REPOSS'];
const KNOWN_SOURCES = ['chicago-crimes', 'cpd-find-my-car'];

function make(patch: Partial<Filters> = {}): Filters {
  return { ...DEFAULT_FILTERS, ...patch };
}

describe('buildFilterParams', () => {
  it('omits types, sources, locations and dated when all are at default', () => {
    const params = buildFilterParams(make({ types: null }));
    expect(params.has('types')).toBe(false);
    expect(params.has('sources')).toBe(false);
    expect(params.has('source')).toBe(false);
    expect(params.has('locations')).toBe(false);
    expect(params.has('dated')).toBe(false);
    expect(params.get('view')).toBe('analytics');
  });

  it('sends explicitly empty parameters when none are selected', () => {
    const params = buildFilterParams(make({ types: [], sources: [], locations: [] }));
    expect(params.get('types')).toBe('');
    expect(params.get('sources')).toBe('');
    expect(params.get('locations')).toBe('');
    expect(params.toString()).toContain('types=&');
    expect(params.toString()).toContain('sources=&');
    expect(params.toString()).toContain('locations=&');
  });

  it('serialises type, source, location and dated selections', () => {
    const params = buildFilterParams(
      make({
        types: ['TOW', 'PVTTOW'],
        sources: ['chicago-crimes', 'cpd-find-my-car'],
        locations: ['source', 'block-centroid'],
        dated: 'known',
      }),
    );
    expect(params.get('types')).toBe('TOW,PVTTOW');
    expect(params.get('sources')).toBe('chicago-crimes,cpd-find-my-car');
    expect(params.get('locations')).toBe('source,block-centroid');
    expect(params.get('dated')).toBe('known');
  });

  it('defaults to no date bounds so undated records stay visible', () => {
    const params = buildFilterParams(make());
    expect(params.has('from')).toBe(false);
    expect(params.has('to')).toBe(false);
  });

  it('passes dates, trimmed block search and legacy source through', () => {
    const params = buildFilterParams(
      make({ from: '2023-01-01', to: '2024-01-01', q: '  001XX W MADISON  ', source: 'cpd-find-my-car' }),
    );
    expect(params.get('from')).toBe('2023-01-01');
    expect(params.get('to')).toBe('2024-01-01');
    expect(params.get('q')).toBe('001XX W MADISON');
    expect(params.get('source')).toBe('cpd-find-my-car');
    expect(params.has('sources')).toBe(false);
  });

  it('omits a blank block search', () => {
    expect(buildFilterParams(make({ q: '   ' })).has('q')).toBe(false);
  });

  it('produces a stable key for identical filters', () => {
    expect(filterKey(make({ types: ['TOW'] }))).toBe(filterKey(make({ types: ['TOW'] })));
  });
});

describe('validateFilters', () => {
  it('accepts open-ended ranges', () => {
    expect(validateFilters(make({ from: '2024-01-01' }))).toBeNull();
    expect(validateFilters(make())).toBeNull();
  });

  it('rejects an inverted range', () => {
    expect(validateFilters(make({ from: '2025-01-01', to: '2024-01-01' }))).toMatch(/after/);
  });

  it('rejects a malformed date', () => {
    expect(validateFilters(make({ from: '01/02/2024' }))).toMatch(/YYYY-MM-DD/);
  });

  it('rejects dated=unknown combined with a date bound', () => {
    expect(validateFilters(make({ dated: 'unknown', from: '2024-01-01' }))).toMatch(/no event date/i);
    expect(validateFilters(make({ dated: 'unknown', to: '2024-01-01' }))).toMatch(/no event date/i);
  });

  it('rejects combining legacy source and sources', () => {
    expect(validateFilters(make({ source: 'chicago-crimes', sources: ['chicago-crimes'] }))).toMatch(
      /combine/i,
    );
  });
});

describe('type, source and location selection', () => {
  it('treats null as everything selected', () => {
    expect(isTypeSelected(null, 'ANYNEW')).toBe(true);
    expect(isEmptyTypeSelection(null)).toBe(false);
    expect(isSourceSelected(null, 'chicago-crimes')).toBe(true);
    expect(isLocationSelected(null, 'unmapped')).toBe(true);
  });

  it('distinguishes empty selection from all', () => {
    expect(isEmptyTypeSelection([])).toBe(true);
    expect(isTypeSelected([], 'TOW')).toBe(false);
    expect(isEmptySourceSelection(make({ sources: [] }))).toBe(true);
    expect(isEmptyLocationSelection([])).toBe(true);
    expect(isEmptySelection(make({ sources: [] }))).toBe(true);
    expect(describeEmptySelection(make({ sources: [], types: [] }))).toBe(
      'No sources or record types are selected.',
    );
  });

  it('materialises the known codes when unchecking from "all"', () => {
    expect(toggleType(null, 'TOW', KNOWN)).toEqual(['PVTTOW', 'STLVEH', 'REPOSS']);
    expect(toggleSource(null, 'chicago-crimes', KNOWN_SOURCES)).toEqual(['cpd-find-my-car']);
    expect(toggleLocation(null, 'unmapped')).toEqual(['source', 'block-centroid']);
  });

  it('collapses back to null when everything known is checked again', () => {
    expect(toggleType(['PVTTOW', 'STLVEH', 'REPOSS'], 'TOW', KNOWN)).toBeNull();
    expect(toggleSource(['cpd-find-my-car'], 'chicago-crimes', KNOWN_SOURCES)).toBeNull();
    expect(toggleLocation(['source', 'block-centroid'], 'unmapped')).toBeNull();
  });

  it('keeps unknown codes selectable and preserved across toggles', () => {
    expect(toggleType([], 'NEWCODE', KNOWN)).toEqual(['NEWCODE']);
    expect(toggleType(['TOW', 'NEWCODE'], 'PVTTOW', KNOWN)).toEqual(['TOW', 'PVTTOW', 'NEWCODE']);
  });

  it('recognises presets regardless of order', () => {
    expect(activePresetId(['PVTTOW', 'TOW'])).toBe('all-tows');
    expect(activePresetId(['TOW'])).toBe('tow-only');
    expect(activePresetId(['STLVEH', 'PVTTOW', 'TOW'])).toBe('tows-stolen');
    expect(activePresetId(null)).toBe('all');
    expect(activePresetId(['TOW', 'REPOSS'])).toBeNull();
    expect(activePresetId([])).toBeNull();

    expect(activeLocationPresetId(null)).toBe('all');
    expect(activeLocationPresetId(['block-centroid', 'source'])).toBe('mapped');
    expect(activeLocationPresetId(['unmapped'])).toBe('unmapped');
    expect(activeLocationPresetId([])).toBe('none');
    expect(activeLocationPresetId(['source'])).toBeNull();
  });

  it('applies Crime reports and Find My Car tows presets without altering other filter dimensions', () => {
    const base = make({
      from: '2023-01-01',
      to: '2024-01-01',
      dated: 'known',
      locations: ['source', 'block-centroid'],
      q: '001XX W MADISON',
      view: 'records',
    });

    const crimes = applySourceTypePreset(base, 'crime-reports');
    expect(crimes.sources).toEqual(['chicago-crimes']);
    expect(crimes.types).toEqual(['STLVEH']);
    expect(crimes.from).toBe('2023-01-01');
    expect(crimes.to).toBe('2024-01-01');
    expect(crimes.dated).toBe('known');
    expect(crimes.locations).toEqual(['source', 'block-centroid']);
    expect(crimes.q).toBe('001XX W MADISON');
    expect(crimes.view).toBe('records');
    expect(activeSourceTypePresetId(crimes)).toBe('crime-reports');

    const tows = applySourceTypePreset(crimes, 'fmc-tows');
    expect(tows.sources).toEqual(['cpd-find-my-car']);
    expect(tows.types).toEqual(['TOW', 'PVTTOW']);
    expect(tows.from).toBe('2023-01-01');
    expect(tows.locations).toEqual(['source', 'block-centroid']);
    expect(activeSourceTypePresetId(tows)).toBe('fmc-tows');
  });
});

describe('datedness and date bounds coordination', () => {
  it('clears date bounds when selecting dated=unknown', () => {
    const withBounds = make({ from: '2023-01-01', to: '2024-01-01', dated: 'known' });
    const unknown = applyDatedFilter(withBounds, 'unknown');
    expect(unknown.dated).toBe('unknown');
    expect(unknown.from).toBeNull();
    expect(unknown.to).toBeNull();
  });

  it('selects dated=known when entering any date bound', () => {
    const fromUnknown = make({ dated: 'unknown' });
    const bounded = applyDateBounds(fromUnknown, { from: '2024-01-01' });
    expect(bounded.from).toBe('2024-01-01');
    expect(bounded.dated).toBe('known');
  });

  it('resets dated to all when clearing bounds via All dates preset', () => {
    const bounded = make({ from: '2024-01-01', dated: 'known' });
    const cleared = applyDateBounds(bounded, { from: null, to: null }, true);
    expect(cleared.from).toBeNull();
    expect(cleared.to).toBeNull();
    expect(cleared.dated).toBe('all');
  });
});

describe('activeFilterChips and countActiveFilters', () => {
  it('counts nothing and emits no chips for the default state', () => {
    expect(countActiveFilters(make())).toBe(0);
    expect(activeFilterChips(make())).toEqual([]);
  });

  it('counts each departure from the default', () => {
    expect(countActiveFilters(make({ types: ['TOW'], from: '2024-01-01', view: 'records' }))).toBe(3);
  });

  it('emits removable chips that preserve unknown codes on other dimensions', () => {
    const state = make({
      sources: ['chicago-crimes'],
      types: ['TOW', 'ZZSYNTH'],
      locations: ['unmapped'],
      dated: 'unknown',
    });
    const chips = activeFilterChips(state, {
      sourceNames: { 'chicago-crimes': 'Synthetic Chicago crime reports' },
    });
    expect(chips.map((c) => c.id)).toEqual(['sources', 'types', 'locations', 'dates']);
    const typesChip = chips.find((c) => c.id === 'types')!;
    expect(typesChip.label).toContain('ZZSYNTH');

    const afterRemovingSources = chips.find((c) => c.id === 'sources')!.nextFilters;
    expect(afterRemovingSources.sources).toBeNull();
    expect(afterRemovingSources.types).toEqual(['TOW', 'ZZSYNTH']);
  });

  it('emits removable chips for weekdays and bbox', () => {
    const state = make({
      weekdays: [1, 2, 3, 4, 5],
      bbox: [-87.7, 41.8, -87.6, 41.9],
    });
    const chips = activeFilterChips(state);
    expect(chips.map((c) => c.id)).toContain('weekdays');
    expect(chips.map((c) => c.id)).toContain('bbox');

    const weekdaysChip = chips.find((c) => c.id === 'weekdays')!;
    expect(weekdaysChip.label).toContain('Mon–Fri');
    expect(weekdaysChip.nextFilters.weekdays).toBeNull();

    const bboxChip = chips.find((c) => c.id === 'bbox')!;
    expect(bboxChip.label).toContain('-87.700');
    expect(bboxChip.nextFilters.bbox).toBeNull();
  });
});

describe('weekdays and bbox filters', () => {
  it('serialises weekdays and bbox correctly in buildFilterParams', () => {
    const params = buildFilterParams(
      make({
        weekdays: [5, 1, 2],
        bbox: [-87.75, 41.82, -87.62, 41.91],
      }),
    );
    expect(params.get('weekdays')).toBe('1,2,5');
    expect(params.get('bbox')).toBe('-87.75,41.82,-87.62,41.91');
  });

  it('serialises empty weekdays as empty parameter', () => {
    const params = buildFilterParams(make({ weekdays: [] }));
    expect(params.get('weekdays')).toBe('');
    expect(params.toString()).toContain('weekdays=');
  });

  it('switches dated to known when selecting specific weekdays, and clears weekdays when dated=unknown', () => {
    const base = make({ dated: 'all' });
    const withDays = applyDatedFilter(base, 'all');
    // Selecting weekdays switches dated to known
    const daysSelected = make({ ...withDays, weekdays: [1, 2, 3] });
    const validated = validateFilters(daysSelected);
    expect(validated).toBeNull();

    // Selecting dated=unknown clears weekdays
    const toUnknown = applyDatedFilter(daysSelected, 'unknown');
    expect(toUnknown.dated).toBe('unknown');
    expect(toUnknown.weekdays).toBeNull();
  });

  it('validates bbox and weekday bounds', () => {
    expect(validateFilters(make({ weekdays: [8 as any] }))).toMatch(/between 1/);
    expect(validateFilters(make({ dated: 'unknown', weekdays: [1] }))).toMatch(/no event date/);
    expect(validateFilters(make({ dated: 'unknown', weekdays: [] }))).toBeNull();

    // Malformed or inverted bbox
    expect(validateFilters(make({ bbox: [-87.6, 41.9, -87.7, 41.8] }))).toMatch(/longitude/);
    expect(validateFilters(make({ bbox: [-87.7, 41.9, -87.6, 41.8] }))).toMatch(/latitude/);
    expect(validateFilters(make({ bbox: [-87.7, 41.8, -87.6, 41.9] }))).toBeNull();
  });
});
