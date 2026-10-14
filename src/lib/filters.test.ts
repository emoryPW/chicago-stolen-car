import { describe, expect, it } from 'vitest';
import {
  DEFAULT_FILTERS,
  activeFilterChips,
  activeLocationPresetId,
  activePresetId,
  activeSourceTypePresetId,
  applyAreaScheme,
  applyAreasFilter,
  applyDateBounds,
  applyDatedFilter,
  applyRecentWindow,
  applySourceTypePreset,
  buildFilterParams,
  canonicalizeAreaIds,
  countActiveFilters,
  describeEmptySelection,
  filterKey,
  isAreaSelected,
  isEmptyAreaSelection,
  isEmptyLocationSelection,
  isEmptySelection,
  isEmptySourceSelection,
  isCpdOnlySelection,
  isEmptyTypeSelection,
  isLocationSelected,
  isSourceSelected,
  isTypeSelected,
  matchesRecentWindow,
  rollRecentWindow,
  toggleAreaId,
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

describe('administrative areas and boundary schemes', () => {
  it('canonicalizes, deduplicates and numeric-sorts area IDs', () => {
    expect(canonicalizeAreaIds(['12', '01', '3', '1', '31'])).toEqual(['1', '3', '12', '31']);
  });

  it('serializes areas and areaScheme in buildFilterParams', () => {
    const defaultParams = buildFilterParams(make());
    expect(defaultParams.has('areas')).toBe(false);
    expect(defaultParams.has('areaScheme')).toBe(false);

    const policeParams = buildFilterParams(make({ areas: ['12', '1'], areaScheme: 'police' }));
    expect(policeParams.get('areas')).toBe('1,12');
    expect(policeParams.has('areaScheme')).toBe(false);

    const communityParams = buildFilterParams(make({ areas: ['32', '8'], areaScheme: 'community' }));
    expect(communityParams.get('areas')).toBe('8,32');
    expect(communityParams.get('areaScheme')).toBe('community');

    const emptyAreas = buildFilterParams(make({ areas: [] }));
    expect(emptyAreas.get('areas')).toBe('');
    expect(emptyAreas.toString()).toContain('areas=');
  });

  it('clears incompatible areas when switching boundary scheme', () => {
    const withPolice = applyAreasFilter(make({ types: ['STLVEH'] }), ['1', '12'], 'police');
    expect(withPolice.areas).toEqual(['1', '12']);
    expect(withPolice.areaScheme).toBe('police');

    const switched = applyAreaScheme(withPolice, 'community');
    expect(switched.areaScheme).toBe('community');
    expect(switched.areas).toBeNull();
    expect(switched.types).toEqual(['STLVEH']);
  });

  it('emits removable chips for active area selections and counts them', () => {
    const state = make({ areas: ['1', '31'], areaScheme: 'police' });
    expect(countActiveFilters(state)).toBe(1);
    const chips = activeFilterChips(state, {
      areaNames: { '1': 'District 1', '31': 'Source area 31' },
    });
    expect(chips.map((c) => c.id)).toContain('areas');
    const areaChip = chips.find((c) => c.id === 'areas')!;
    expect(areaChip.label).toContain('Police districts: District 1 (1), Source area 31 (31)');
    expect(areaChip.nextFilters.areas).toBeNull();
  });

  it('handles empty area selection and toggles', () => {
    expect(isEmptyAreaSelection([])).toBe(true);
    expect(isEmptySelection(make({ areas: [] }))).toBe(true);
    expect(describeEmptySelection(make({ areas: [] }))).toBe(
      'No administrative areas are selected.',
    );

    const known = ['1', '2', '3'];
    expect(isAreaSelected(null, '1')).toBe(true);
    expect(toggleAreaId(null, '2', known)).toEqual(['1', '3']);
    expect(toggleAreaId(['1', '3'], '2', known)).toBeNull();
  });

  it('validates area IDs and scheme', () => {
    expect(validateFilters(make({ areas: ['1', '31'] }))).toBeNull();
    expect(validateFilters(make({ areas: ['0'] }))).toMatch(/positive integers/i);
    expect(validateFilters(make({ areas: ['abc'] }))).toMatch(/positive integers/i);
    expect(validateFilters(make({ areaScheme: 'invalid' as any }))).toMatch(/police or community/i);
  });
});

describe('rolling CPD windows', () => {
  const TODAY = '2026-10-14';

  it('sets dates, CPD-only scope and known dates', () => {
    const next = applyRecentWindow(make({ source: 'chicago-crimes', dated: 'unknown' }), 7, TODAY);
    expect(next.from).toBe('2026-10-08');
    expect(next.to).toBe('2026-10-14');
    expect(next.source).toBeNull();
    expect(next.sources).toEqual(['cpd-find-my-car']);
    expect(next.dated).toBe('known');
    const params = buildFilterParams(next);
    expect(params.get('sources')).toBe('cpd-find-my-car');
    expect(params.has('source')).toBe(false);
  });

  it('preserves record types and every unrelated filter', () => {
    const base = make({
      types: ['STLVEH'],
      q: 'MADISON',
      locations: ['source'],
      weekdays: [6, 7],
      areas: ['4'],
      areaScheme: 'community',
      view: 'records',
      bbox: [-87.7, 41.8, -87.6, 41.9],
    });
    const next = applyRecentWindow(base, 30, TODAY);
    expect(next.types).toEqual(['STLVEH']);
    expect(next.q).toBe('MADISON');
    expect(next.locations).toEqual(['source']);
    expect(next.weekdays).toEqual([6, 7]);
    expect(next.areas).toEqual(['4']);
    expect(next.areaScheme).toBe('community');
    expect(next.view).toBe('records');
    expect(next.bbox).toEqual(base.bbox);
    expect(applyRecentWindow(make({ types: null }), 60, TODAY).types).toBeNull();
  });

  it('recognizes the active window and ends the intent on any scope or date change', () => {
    const active = applyRecentWindow(make(), 7, TODAY);
    expect(matchesRecentWindow(active, 7, TODAY)).toBe(true);
    // Same dates, unrelated edit: intent survives.
    expect(matchesRecentWindow({ ...active, q: 'x', types: ['TOW'] }, 7, TODAY)).toBe(true);
    // Year, season or manual dates clear it.
    expect(matchesRecentWindow({ ...active, from: '2026-10-07' }, 7, TODAY)).toBe(false);
    expect(matchesRecentWindow({ ...active, to: null }, 7, TODAY)).toBe(false);
    expect(matchesRecentWindow({ ...active, from: '2026-09-01', to: '2026-11-30' }, 7, TODAY)).toBe(false);
    // Leaving CPD-only or dropping known dates clears it.
    expect(matchesRecentWindow({ ...active, sources: null }, 7, TODAY)).toBe(false);
    expect(matchesRecentWindow({ ...active, sources: ['chicago-crimes'] }, 7, TODAY)).toBe(false);
    expect(matchesRecentWindow({ ...active, sources: ['cpd-find-my-car', 'chicago-crimes'] }, 7, TODAY)).toBe(false);
    expect(matchesRecentWindow({ ...active, dated: 'all' }, 7, TODAY)).toBe(false);
    // A different length is a different window.
    expect(matchesRecentWindow(active, 30, TODAY)).toBe(false);
  });

  it('isCpdOnlySelection reads the legacy single source too', () => {
    expect(isCpdOnlySelection(make({ source: 'cpd-find-my-car' }))).toBe(true);
    expect(isCpdOnlySelection(make())).toBe(false);
    expect(isCpdOnlySelection(make({ sources: [] }))).toBe(false);
  });

  it('rolls forward at Chicago midnight without touching other filters', () => {
    const active = applyRecentWindow(make({ q: 'A', types: ['TOW'] }), 7, TODAY);
    const rolled = rollRecentWindow(active, 7, '2026-10-15');
    expect(rolled).not.toBeNull();
    expect(rolled?.from).toBe('2026-10-09');
    expect(rolled?.to).toBe('2026-10-15');
    expect(rolled?.q).toBe('A');
    expect(rolled?.types).toEqual(['TOW']);
    // No day change: same object, so no re-render or refetch.
    expect(rollRecentWindow(active, 7, TODAY)).toBe(active);
  });

  it('never overwrites a manual range once sources left CPD-only', () => {
    const manual = make({ from: '2025-01-01', to: '2025-12-31', dated: 'known', sources: null });
    expect(rollRecentWindow(manual, 7, '2026-10-15')).toBeNull();
  });
});
