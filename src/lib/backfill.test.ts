import { describe, expect, it } from 'vitest';
import type { MetaSource, SourceBackfill } from '../types/api';
import {
  activeBackfills,
  backfillDetail,
  backfillRunNote,
  pendingFront,
  runScopeLabel,
  typeLabelList,
  uncollectedMonths,
} from './backfill';

// Synthetic fixtures only — invented source ids, no real meta payloads.
const NO_BACKFILL: SourceBackfill = {
  inProgress: false,
  order: null,
  frontierDate: null,
  coveredTypes: [],
};

function source(
  id: string,
  backfill: Partial<SourceBackfill> = {},
  extra: Partial<MetaSource> = {},
): MetaSource {
  return {
    id,
    name: `Source ${id}`,
    url: null,
    status: 'importing',
    count: 10,
    analyticsCount: 10,
    lastUpdated: null,
    lastCompletedAt: null,
    loadedDateRange: { from: null, to: null },
    undated: 0,
    mapped: 0,
    unmapped: 0,
    coverage: 'synthetic',
    freshnessTtlSeconds: null,
    staleCount: 0,
    latestRun: null,
    backfill: { ...NO_BACKFILL, ...backfill },
    ...extra,
  } as MetaSource;
}

/** An ascending traversal whose front sits mid-January 2024. */
function towSource(overrides: Partial<SourceBackfill> = {}): MetaSource {
  return source('synthetic-vehicle-search', {
    inProgress: true,
    order: 'oldest_first',
    frontierDate: '2024-01-17',
    coveredTypes: [],
    ...overrides,
  });
}

/** `months('2023-11', 5)` → Nov 2023 … Mar 2024. */
function months(start: string, count: number): string[] {
  const [year, month] = start.split('-').map(Number);
  return Array.from({ length: count }, (_, offset) => {
    const absolute = month - 1 + offset;
    return `${year + Math.floor(absolute / 12)}-${String((absolute % 12) + 1).padStart(2, '0')}`;
  });
}

const ALL_TYPES = { source: null, types: null };

describe('uncollectedMonths', () => {
  it('shades every month after the front', () => {
    const band = uncollectedMonths(months('2023-11', 5), [towSource()], ALL_TYPES);
    // Nov 23, Dec 23, Jan 24 | Feb 24, Mar 24
    expect(band).not.toBeNull();
    expect(band?.fromIndex).toBe(3);
    expect(band?.frontierMonth).toBe('2024-01');
    expect(band?.frontierDate).toBe('2024-01-17');
    expect(band?.types).toEqual(['TOW', 'PVTTOW']);
  });

  it('leaves the front\'s own month unshaded because it is partly collected', () => {
    // The front is 17 January; the rest of January is not collected, but the month
    // already holds real rows, so shading it would overstate the gap. The marker sits
    // on the boundary instead.
    const band = uncollectedMonths(['2024-01', '2024-02'], [towSource()], ALL_TYPES);
    expect(band?.fromIndex).toBe(1);
  });

  it('is not applicable when no backfill is in flight', () => {
    expect(uncollectedMonths(months('2023-11', 5), [source('quiet')], ALL_TYPES)).toBeNull();
    expect(
      uncollectedMonths(months('2023-11', 5), [towSource({ inProgress: false })], ALL_TYPES),
    ).toBeNull();
  });

  it('says nothing about a descending traversal', () => {
    // "Months after the front are uncollected" is only true ascending; descending it is
    // exactly backwards, so the band is withheld rather than drawn upside down.
    expect(
      uncollectedMonths(months('2023-11', 5), [towSource({ order: 'newest_first' })], ALL_TYPES),
    ).toBeNull();
  });

  it('returns null when the front is at or past the end of the plotted range', () => {
    expect(uncollectedMonths(months('2020-01', 6), [towSource()], ALL_TYPES)).toBeNull();
    expect(uncollectedMonths(['2024-01'], [towSource()], ALL_TYPES)).toBeNull();
  });

  it('returns null when meta reports no front yet', () => {
    expect(
      uncollectedMonths(months('2023-11', 5), [towSource({ frontierDate: null })], ALL_TYPES),
    ).toBeNull();
  });

  it('refuses a frontier date that is not a real calendar date', () => {
    for (const bad of ['2026-02-30', '2024-13-01', '2024-01-17 (approx)', '2024-1-7', '']) {
      expect(
        uncollectedMonths(months('2023-11', 5), [towSource({ frontierDate: bad })], ALL_TYPES),
      ).toBeNull();
    }
    expect(
      uncollectedMonths(months('2023-11', 5), [towSource({ frontierDate: '2024-02-29' })], ALL_TYPES)
        ?.frontierMonth,
    ).toBe('2024-02');
  });

  it('is not applicable when the selection is a different source', () => {
    const sources = [source('synthetic-crimes'), towSource()];
    expect(
      uncollectedMonths(months('2023-11', 5), sources, { source: 'synthetic-crimes', types: null }),
    ).toBeNull();
    expect(
      uncollectedMonths(months('2023-11', 5), sources, {
        source: 'synthetic-vehicle-search',
        types: null,
      }),
    ).not.toBeNull();
  });

  it('is not applicable to stolen-vehicle records, which the backfill does not govern', () => {
    // STLVEH comes overwhelmingly from the bulk crimes dataset, not from this traversal.
    expect(
      uncollectedMonths(months('2023-11', 5), [towSource()], { source: null, types: ['STLVEH'] }),
    ).toBeNull();
  });

  it('is not applicable when no record type is selected at all', () => {
    expect(
      uncollectedMonths(months('2023-11', 5), [towSource()], { source: null, types: [] }),
    ).toBeNull();
  });

  it('drops a type a separate scoped pass has already collected', () => {
    const covered = towSource({ coveredTypes: ['TOW'] });
    expect(
      uncollectedMonths(months('2023-11', 5), [covered], { source: null, types: ['TOW'] }),
    ).toBeNull();
  });

  it('still shades for the types the separate pass did not cover', () => {
    const covered = towSource({ coveredTypes: ['TOW'] });
    const band = uncollectedMonths(months('2023-11', 5), [covered], ALL_TYPES);
    expect(band?.fromIndex).toBe(3);
    expect(band?.types).toEqual(['PVTTOW']);
  });

  it('handles an empty series and legacy meta without a backfill block', () => {
    expect(uncollectedMonths([], [towSource()], ALL_TYPES)).toBeNull();
    const legacy = source('legacy');
    delete (legacy as { backfill?: unknown }).backfill;
    expect(uncollectedMonths(months('2023-11', 5), [legacy], ALL_TYPES)).toBeNull();
  });
});

describe('activeBackfills', () => {
  it('reports only in-flight ascending traversals', () => {
    const fronts = activeBackfills([
      source('quiet'),
      towSource({ order: 'newest_first' }),
      towSource(),
    ]);
    expect(fronts).toHaveLength(1);
    expect(fronts[0].frontierMonth).toBe('2024-01');
    expect(fronts[0].pendingTypes).toEqual(['TOW', 'PVTTOW']);
  });
});

describe('pendingFront', () => {
  it('finds the in-flight front that has not collected the type yet', () => {
    const front = pendingFront([source('quiet'), towSource()], 'TOW');
    expect(front?.frontierDate).toBe('2024-01-17');
  });

  it('reports nothing once a separate pass has read that type across every date', () => {
    // The methodology note's "the collection has not reached them yet" bullet rests on this:
    // a finished TOW-only pass makes that sentence false while the traversal runs on.
    expect(pendingFront([towSource({ coveredTypes: ['TOW'] })], 'TOW')).toBeNull();
    expect(pendingFront([towSource({ coveredTypes: ['TOW'] })], 'PVTTOW')).not.toBeNull();
  });

  it('reports nothing when the traversal has finished, or never ran', () => {
    expect(pendingFront([towSource({ inProgress: false })], 'TOW')).toBeNull();
    expect(pendingFront([source('quiet')], 'TOW')).toBeNull();
    expect(pendingFront([], 'TOW')).toBeNull();
  });

  it('still reports a front whose position is unknown', () => {
    // No frontier date is not "not running": the bullet must still say the traversal has
    // not arrived, it just cannot say how far it has got.
    expect(pendingFront([towSource({ frontierDate: null })], 'TOW')).not.toBeNull();
  });

  it('says nothing about a descending traversal, which reaches recent tows first', () => {
    expect(pendingFront([towSource({ order: 'newest_first' })], 'TOW')).toBeNull();
  });
});

describe('backfillDetail', () => {
  it('states the order and the front', () => {
    expect(backfillDetail([towSource()])).toBe(
      'Collected oldest first, up to Jan 17, 2024; later Find My Car records are not yet collected.',
    );
  });

  it('drops the date when meta reports no front', () => {
    expect(backfillDetail([towSource({ frontierDate: null })])).toBe(
      'Collected oldest first; later Find My Car records are not yet collected.',
    );
  });

  it('credits a separate scoped pass', () => {
    expect(backfillDetail([towSource({ coveredTypes: ['TOW'] })])).toMatch(
      /Tow collected across every date by a separate pass\.$/,
    );
  });

  it('says nothing when no backfill is in flight', () => {
    expect(backfillDetail([source('quiet')])).toBeNull();
  });
});

describe('backfillRunNote', () => {
  it('names the order, the front and any separately collected type', () => {
    expect(backfillRunNote(towSource({ coveredTypes: ['TOW'] }))).toBe(
      'Traversal order: oldest records first · reached Jan 17, 2024 · Tow collected across every date by a separate pass.',
    );
  });

  it('reports a finished traversal that still carries an order and a front', () => {
    expect(backfillRunNote(towSource({ inProgress: false }))).toBe(
      'Traversal order: oldest records first · reached Jan 17, 2024.',
    );
  });

  it('leaves an unknown position unstated rather than implying none', () => {
    expect(backfillRunNote(source('quiet'))).toBeNull();
    const legacy = source('legacy');
    delete (legacy as { backfill?: unknown }).backfill;
    expect(backfillRunNote(legacy)).toBeNull();
  });
});

describe('typeLabelList', () => {
  it('reads as a sentence and keeps unknown codes raw', () => {
    expect(typeLabelList([])).toBe('');
    expect(typeLabelList(['TOW'])).toBe('Tow');
    expect(typeLabelList(['TOW', 'PVTTOW'])).toBe('Tow and Private tow');
    expect(typeLabelList(['TOW', 'PVTTOW', 'ZZTEST'])).toBe('Tow, Private tow and ZZTEST');
  });
});

/** A traversal that has passed the source's dated records; `loadedTo` is the loaded range end. */
function pastSource(overrides: Partial<SourceBackfill> = {}, loadedTo: string | null = null): MetaSource {
  return source(
    'synthetic-vehicle-search',
    { inProgress: true, order: 'oldest_first', frontierDate: '2024-01-17', stage: 'undated', ...overrides },
    { loadedDateRange: { from: null, to: loadedTo } },
  );
}

describe('a traversal past the dated records', () => {
  it('has nothing pending', () => {
    expect(activeBackfills([pastSource()])[0]).toMatchObject({ pastDated: true, pendingTypes: [] });
    expect(activeBackfills([towSource({ stage: 'dated' })])[0]).toMatchObject({
      pastDated: false,
      pendingTypes: ['TOW', 'PVTTOW'],
    });
    expect(pendingFront([pastSource()], 'TOW')).toBeNull();
    expect(pendingFront([pastSource()], 'PVTTOW')).toBeNull();
  });

  it('shades months after the front as not collected, never as rising', () => {
    const band = uncollectedMonths(months('2023-11', 5), [pastSource({ coveredTypes: ['TOW'] })], ALL_TYPES);
    expect(band).toMatchObject({ fromIndex: 3, frontierMonth: '2024-01', pastDated: true });
    expect(band?.types).toEqual(['TOW', 'PVTTOW']);
  });

  it('moves the shading past dated rows a separate read loaded beyond the front', () => {
    const band = uncollectedMonths(months('2023-11', 5), [pastSource({}, '2024-02-20')], ALL_TYPES);
    expect(band).toMatchObject({ fromIndex: 4, frontierMonth: '2024-02', frontierDate: '2024-02-20', pastDated: true });
  });

  it('ignores a loaded range that ends before the front', () => {
    const band = uncollectedMonths(months('2023-11', 5), [pastSource({}, '2023-12-01')], ALL_TYPES);
    expect(band?.frontierMonth).toBe('2024-01');
  });

  it('shades from the loaded range alone when there is no frontier', () => {
    const band = uncollectedMonths(months('2023-11', 5), [pastSource({ frontierDate: null }, '2024-01-05')], ALL_TYPES);
    expect(band).toMatchObject({ fromIndex: 3, frontierMonth: '2024-01' });
    expect(uncollectedMonths(months('2023-11', 5), [pastSource({ frontierDate: null })], ALL_TYPES)).toBeNull();
  });

  it('shades nothing when the plotted range ends inside the collected months, or for other types', () => {
    expect(uncollectedMonths(months('2023-11', 3), [pastSource()], ALL_TYPES)).toBeNull();
    expect(uncollectedMonths(months('2023-11', 5), [pastSource()], { source: null, types: ['STLVEH'] })).toBeNull();
    expect(uncollectedMonths(months('2023-11', 5), [pastSource()], { source: 'elsewhere', types: null })).toBeNull();
  });

  it('words the strip from what the traversal did', () => {
    expect(backfillDetail([pastSource({ coveredTypes: ['TOW'] })])).toBe(
      'This traversal read dated Find My Car records oldest first, up to Jan 17, 2024; undated records are still only partly collected. Records dated later have not been collected.',
    );
    expect(backfillDetail([pastSource({}, '2024-02-20')])).toBe(
      'This traversal read dated Find My Car records oldest first, up to Jan 17, 2024; undated records are still only partly collected. Records dated after that came from separate reads, through Feb 20, 2024, and the newest day is incomplete.',
    );
    expect(backfillDetail([pastSource({ frontierDate: null })])).not.toContain(', up to');
  });

  it('words the run note from the stage', () => {
    expect(backfillRunNote(pastSource({ coveredTypes: ['TOW'] }))).toBe(
      'Traversal order: oldest records first · dated records read up to Jan 17, 2024 · undated records still loading.',
    );
    expect(backfillRunNote(pastSource({ inProgress: false }))).toBe(
      'Traversal order: oldest records first · dated records read up to Jan 17, 2024.',
    );
    expect(backfillRunNote(pastSource({ frontierDate: null }))).toBe(
      'Traversal order: oldest records first · past the last dated record · undated records still loading.',
    );
  });

  it('keeps the old wording when the API sends no stage', () => {
    expect(activeBackfills([towSource()])[0].pastDated).toBe(false);
  });
});

describe('runScopeLabel', () => {
  const run = (extra: Record<string, unknown>) =>
    ({ id: 'SYNTH', status: 'complete', startedAt: null, finishedAt: null, requestedDateRange: null, pageBudget: null, pagesCommitted: null, rowsSeen: null, reason: null, ...extra }) as never;

  it('labels each scope', () => {
    expect(runScopeLabel(run({ scope: 'broad', order: 'oldest_first' }))).toBe('whole source, oldest first');
    expect(runScopeLabel(run({ scope: 'typed', recordType: 'TOW', order: 'newest_first' }))).toBe('Tow only, newest first');
    expect(runScopeLabel(run({ scope: 'typed', recordType: null, order: null }))).toBe('one record type');
    expect(runScopeLabel(run({ scope: 'typed', recordType: 'ZZTEST' }))).toBe('ZZTEST only');
    expect(runScopeLabel(run({ scope: 'broad', order: null }))).toBe('whole source');
  });

  it('says nothing from an API without a scope', () => {
    expect(runScopeLabel(run({}))).toBeNull();
    expect(runScopeLabel(null)).toBeNull();
  });
});
