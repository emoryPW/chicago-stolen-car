import { describe, expect, it } from 'vitest';
import { mergeTypeCatalog, typeLabel } from './typeCatalog';

// Synthetic fixtures only — no real source payloads.
const META_TYPES = [
  { code: 'STLVEH', label: 'Stolen vehicle', description: 'Synthetic', confidence: 'confirmed', count: 12 },
  { code: 'TOW', label: 'Tow', description: null, confidence: 'confirmed', count: 7 },
  { code: 'ZZNEW', label: 'ZZNEW', description: null, confidence: 'unknown', count: 1 },
];

describe('mergeTypeCatalog', () => {
  it('always offers the six confirmed codes, even before anything is imported', () => {
    const codes = mergeTypeCatalog([], []).map((entry) => entry.code);
    expect(codes).toEqual(['TOW', 'STLVEH', 'PVTTOW', 'REPOSS', 'LSTPLT', 'STLPLT']);
  });

  it('keeps unknown codes from meta, summary, and extraCodes and flags them', () => {
    const catalog = mergeTypeCatalog(META_TYPES, [], ['CUSTOM99']);
    const entry = catalog.find((candidate) => candidate.code === 'ZZNEW');
    const extra = catalog.find((candidate) => candidate.code === 'CUSTOM99');
    expect(entry?.unknown).toBe(true);
    expect(entry?.primary).toBe(false);
    expect(extra?.unknown).toBe(true);
    expect(extra?.selectedCount).toBe(0);
  });

  it('orders the three colour-carrying types first and unknown codes last', () => {
    const codes = mergeTypeCatalog(META_TYPES, []).map((entry) => entry.code);
    expect(codes.slice(0, 3)).toEqual(['TOW', 'STLVEH', 'PVTTOW']);
    expect(codes[codes.length - 1]).toBe('ZZNEW');
  });

  it('reports database counts and filtered counts separately', () => {
    const catalog = mergeTypeCatalog(META_TYPES, [{ code: 'TOW', count: 3 }]);
    const tow = catalog.find((entry) => entry.code === 'TOW');
    const stolen = catalog.find((entry) => entry.code === 'STLVEH');
    expect(tow?.totalCount).toBe(7);
    expect(tow?.selectedCount).toBe(3);
    expect(stolen?.selectedCount).toBe(0);
  });

  it('reports an explicit zero rather than "unknown" when the summary says zero', () => {
    const catalog = mergeTypeCatalog(META_TYPES, [{ code: 'TOW', count: 0 }]);
    expect(catalog.find((entry) => entry.code === 'TOW')?.selectedCount).toBe(0);
    expect(catalog.find((entry) => entry.code === 'LSTPLT')?.selectedCount).toBe(0);
  });

  it('never invents counts for codes the API did not report', () => {
    const entry = mergeTypeCatalog(null, null).find((candidate) => candidate.code === 'REPOSS');
    expect(entry?.totalCount).toBeNull();
    expect(entry?.selectedCount).toBeNull();
    expect(mergeTypeCatalog([], undefined)[0].selectedCount).toBeNull();
  });

  it('prefers the label supplied by the API', () => {
    const catalog = mergeTypeCatalog(
      [{ code: 'TOW', label: 'Municipal tow (API label)', description: null, confidence: null, count: 0 }],
      [],
    );
    expect(typeLabel('TOW', catalog)).toBe('Municipal tow (API label)');
    expect(typeLabel('PVTTOW', catalog)).toBe('Private tow');
    expect(typeLabel('UNSEEN', catalog)).toBe('UNSEEN');
  });
});
