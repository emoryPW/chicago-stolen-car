import { describe, expect, it } from 'vitest';
import {
  DEFAULT_FILTERS,
  activePresetId,
  buildFilterParams,
  countActiveFilters,
  filterKey,
  isEmptyTypeSelection,
  isTypeSelected,
  toggleType,
  validateFilters,
} from './filters';
import type { Filters } from './filters';

const KNOWN = ['TOW', 'PVTTOW', 'STLVEH', 'REPOSS'];

function make(patch: Partial<Filters> = {}): Filters {
  return { ...DEFAULT_FILTERS, ...patch };
}

describe('buildFilterParams', () => {
  it('omits types entirely when every type is selected', () => {
    const params = buildFilterParams(make({ types: null }));
    expect(params.has('types')).toBe(false);
    expect(params.get('view')).toBe('analytics');
  });

  it('sends an explicitly empty types parameter when no types are selected', () => {
    const params = buildFilterParams(make({ types: [] }));
    expect(params.has('types')).toBe(true);
    expect(params.get('types')).toBe('');
    expect(params.toString()).toContain('types=&');
  });

  it('serialises a type selection as a comma list', () => {
    expect(buildFilterParams(make({ types: ['TOW', 'PVTTOW'] })).get('types')).toBe('TOW,PVTTOW');
  });

  it('defaults to no date bounds so undated records stay visible', () => {
    const params = buildFilterParams(make());
    expect(params.has('from')).toBe(false);
    expect(params.has('to')).toBe(false);
  });

  it('passes dates, trimmed block search and source through', () => {
    const params = buildFilterParams(
      make({ from: '2023-01-01', to: '2024-01-01', q: '  001XX W MADISON  ', source: 'cpd-find-my-car' }),
    );
    expect(params.get('from')).toBe('2023-01-01');
    expect(params.get('to')).toBe('2024-01-01');
    expect(params.get('q')).toBe('001XX W MADISON');
    expect(params.get('source')).toBe('cpd-find-my-car');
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
});

describe('type selection', () => {
  it('treats null as everything selected', () => {
    expect(isTypeSelected(null, 'ANYNEW')).toBe(true);
    expect(isEmptyTypeSelection(null)).toBe(false);
  });

  it('distinguishes empty selection from all', () => {
    expect(isEmptyTypeSelection([])).toBe(true);
    expect(isTypeSelected([], 'TOW')).toBe(false);
  });

  it('materialises the known codes when unchecking from "all"', () => {
    expect(toggleType(null, 'TOW', KNOWN)).toEqual(['PVTTOW', 'STLVEH', 'REPOSS']);
  });

  it('collapses back to null when everything known is checked again', () => {
    expect(toggleType(['PVTTOW', 'STLVEH', 'REPOSS'], 'TOW', KNOWN)).toBeNull();
  });

  it('keeps unknown codes selectable', () => {
    expect(toggleType([], 'NEWCODE', KNOWN)).toEqual(['NEWCODE']);
  });

  it('recognises presets regardless of order', () => {
    expect(activePresetId(['PVTTOW', 'TOW'])).toBe('all-tows');
    expect(activePresetId(['TOW'])).toBe('tow-only');
    expect(activePresetId(['STLVEH', 'PVTTOW', 'TOW'])).toBe('tows-stolen');
    expect(activePresetId(null)).toBe('all');
    expect(activePresetId(['TOW', 'REPOSS'])).toBeNull();
    expect(activePresetId([])).toBeNull();
  });
});

describe('countActiveFilters', () => {
  it('counts nothing for the default state', () => {
    expect(countActiveFilters(make())).toBe(0);
  });

  it('counts each departure from the default', () => {
    expect(countActiveFilters(make({ types: ['TOW'], from: '2024-01-01', view: 'records' }))).toBe(3);
  });
});
