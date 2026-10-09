import { describe, expect, it } from 'vitest';
import type { MetaSource, SourceBackfill } from '../types/api';
import {
  DATED_TYPES_NOTE,
  UNDATED_TAIL_COUNT_NOTE,
  UNDATED_TAIL_TYPE_NOTE,
  undatedTailExplanation,
  undatedTailTypes,
  unreadUndatedTail,
} from './undated';

// Synthetic fixtures only.
const NO_BACKFILL: SourceBackfill = {
  inProgress: false,
  order: null,
  frontierDate: null,
  coveredTypes: [],
};
const ASCENDING: SourceBackfill = {
  inProgress: true,
  order: 'oldest_first',
  frontierDate: '2026-09-27',
  stage: 'undated',
  coveredTypes: ['TOW'],
};

function source(id: string, backfill: SourceBackfill | undefined): MetaSource {
  return {
    id,
    name: `Source ${id}`,
    url: null,
    status: 'partial',
    backfill,
    count: 10,
    analyticsCount: 10,
    lastUpdated: null,
    lastCompletedAt: null,
    loadedDateRange: { from: null, to: null },
    undated: 0,
    mapped: 0,
    unmapped: 0,
    coverage: null,
    freshnessTtlSeconds: null,
    staleCount: 0,
    latestRun: null,
  } as unknown as MetaSource;
}

const TAIL = source('cpd', ASCENDING);
const CRIMES = source('crimes', NO_BACKFILL);
const CODES = ['TOW', 'PVTTOW', 'STLVEH', 'REPOSS', 'CTYTAG'];

describe('unreadUndatedTail', () => {
  it('returns the traversing source for every source and for its own filter (string or sources array)', () => {
    expect(unreadUndatedTail([CRIMES, TAIL], null)).toBe(TAIL);
    expect(unreadUndatedTail([CRIMES, TAIL], 'cpd')).toBe(TAIL);
    expect(unreadUndatedTail([CRIMES, TAIL], { sources: ['cpd'] })).toBe(TAIL);
    expect(unreadUndatedTail([CRIMES, TAIL], { sources: ['crimes', 'cpd'] })).toBe(TAIL);
  });

  it('is gated on stage, so a failed or finished run status still warns', () => {
    const done = source('cpd', { ...ASCENDING, inProgress: false });
    expect(unreadUndatedTail([done], null)).toBe(done);
    const dated = source('cpd', { ...ASCENDING, stage: 'dated' });
    expect(unreadUndatedTail([dated], null)).toBe(dated);
  });

  it('warns for a failed or partial run at stage undated, and is silent once the traversal completed', () => {
    const withRun = (status: string, reason: string | null) =>
      ({ ...source('cpd', ASCENDING), coverageRun: { id: 'r', status, reason } }) as unknown as MetaSource;
    for (const [status, reason] of [
      ['failed', 'error'],
      ['partial', 'page_budget'],
      ['running', null],
    ] as const) {
      const s = withRun(status, reason);
      expect(unreadUndatedTail([s], null)).toBe(s);
    }
    const complete = withRun('complete', 'traversal_complete');
    expect(
      unreadUndatedTail(
        [{ ...complete, backfill: { ...ASCENDING, inProgress: false } } as MetaSource],
        null,
      ),
    ).toBeNull();
    expect(unreadUndatedTail([complete], null)).toBeNull();
  });

  it('says nothing when the stage is unknown, even while a run is in progress', () => {
    expect(unreadUndatedTail([source('cpd', { ...ASCENDING, stage: null })], null)).toBeNull();
    expect(unreadUndatedTail([source('cpd', { ...ASCENDING, stage: undefined })], null)).toBeNull();
  });

  it('says nothing for another order, no backfill, another source, empty sources[] or a missing block', () => {
    expect(unreadUndatedTail([source('cpd', { ...ASCENDING, order: 'newest_first' })], null)).toBeNull();
    expect(unreadUndatedTail([source('cpd', { ...ASCENDING, order: null })], null)).toBeNull();
    expect(unreadUndatedTail([CRIMES, TAIL], 'crimes')).toBeNull();
    expect(unreadUndatedTail([CRIMES, TAIL], { sources: ['crimes'] })).toBeNull();
    expect(unreadUndatedTail([CRIMES, TAIL], { sources: [] })).toBeNull();
    expect(unreadUndatedTail([source('cpd', undefined)], null)).toBeNull();
  });
});

describe('undatedTailTypes', () => {
  it('marks the undated types, and STLVEH only when the source filter is that source alone', () => {
    expect(undatedTailTypes(CODES, TAIL, null)).toEqual(['REPOSS', 'CTYTAG']);
    expect(undatedTailTypes(CODES, TAIL, 'cpd')).toEqual(['STLVEH', 'REPOSS', 'CTYTAG']);
    expect(undatedTailTypes(CODES, TAIL, { sources: ['cpd'] })).toEqual([
      'STLVEH',
      'REPOSS',
      'CTYTAG',
    ]);
    expect(undatedTailTypes(CODES, TAIL, { sources: ['crimes', 'cpd'] })).toEqual([
      'REPOSS',
      'CTYTAG',
    ]);
    expect(undatedTailTypes(CODES, null, null)).toEqual([]);
  });
});

describe('wording', () => {
  it('dates its one fixed figure and sets it beside the live loaded count', () => {
    const text = undatedTailExplanation([{ code: 'REPOSS', count: 1234 } as never]);
    expect(text).toContain(
      "On 21 September 2026 the source's own search advertised 72,224 repossession records; 1,234 are loaded here.",
    );
    expect(undatedTailExplanation([])).not.toContain('72,224');
  });

  it('uses no quantifier a tail pass would make false', () => {
    for (const text of [
      undatedTailExplanation([]),
      UNDATED_TAIL_TYPE_NOTE,
      UNDATED_TAIL_COUNT_NOTE,
      DATED_TYPES_NOTE,
    ]) {
      expect(text).not.toMatch(/\b(most|many|few)\b/i);
    }
  });

  it('keeps the stolen-vehicle note, which is true of the source, and calls it no misattribution', () => {
    expect(DATED_TYPES_NOTE).toContain('TOW, PVTTOW');
    expect(DATED_TYPES_NOTE).toContain('stolen-vehicle rows usually have none');
    expect(DATED_TYPES_NOTE).not.toMatch(/misattribut|wrong/i);
  });

  it('says a count is what was loaded, not what the source holds', () => {
    expect(UNDATED_TAIL_TYPE_NOTE).toContain('“not yet fully collected”');
    expect(UNDATED_TAIL_TYPE_NOTE).toContain('what was collected, not what the source holds');
    expect(undatedTailExplanation([])).toContain('what was loaded, not what the source holds');
  });
});
