import { describe, expect, it } from 'vitest';
import type { MetaSource, SourceBackfill } from '../types/api';
import {
  coverageDetail,
  describeSourceCoverage,
  incompleteSources,
  statusPresentation,
  sumStale,
  sumUndated,
  summarizeSourcesCoverage,
} from './sources';

const NO_BACKFILL: SourceBackfill = {
  inProgress: false,
  order: null,
  frontierDate: null,
  coveredTypes: [],
};

/** An in-flight oldest-first traversal with its front in mid-January 2024. */
function backfilling(overrides: Partial<SourceBackfill> = {}): SourceBackfill {
  return {
    inProgress: true,
    order: 'oldest_first',
    frontierDate: '2024-01-17',
    coveredTypes: [],
    ...overrides,
  };
}

// Synthetic fixtures only — no real source payloads.
function source(id: string, status: string, extra: Partial<MetaSource> = {}): MetaSource {
  return {
    id,
    name: `Source ${id}`,
    url: null,
    status,
    backfill: NO_BACKFILL,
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
    ...extra,
  } as MetaSource;
}

describe('coverageDetail', () => {
  it('claims nothing more than a finished scope when every source is ready', () => {
    const detail = coverageDetail([source('a', 'ready'), source('b', 'ready')]);
    expect(detail).toMatch(/not proof of complete history/i);
    expect(detail).not.toMatch(/partial|importing/i);
  });

  it('says an in-flight run is still rising, never that it is partial', () => {
    const detail = coverageDetail([source('cpd', 'importing')]);
    expect(detail).toMatch(/still importing/i);
    expect(detail).toMatch(/still rising/i);
    // "Partial" means a run stopped short of its scope. Saying it of a live traversal would
    // read as a finished, gappy import instead of a total that is still climbing.
    expect(detail).not.toMatch(/partial/i);
  });

  it('warns that per-type counts are provisional while a run is in flight', () => {
    // The concrete confusion this sentence exists to prevent: comparing a loaded type against
    // one the traversal has not reached yet and reading the gap as a real-world difference.
    expect(coverageDetail([source('cpd', 'importing')])).toMatch(/per-type counts are provisional/i);
  });

  it('reports an importing and a genuinely partial source separately', () => {
    const detail = coverageDetail([source('cpd', 'importing'), source('crimes', 'failed')]);
    expect(detail).toMatch(/Still importing: Source cpd/);
    expect(detail).toMatch(/Partial import: Source crimes — coverage run failed\./);
    expect(detail.indexOf('Still importing')).toBeLessThan(detail.indexOf('Partial import'));
  });

  it('lists several sources of the same kind in one clause', () => {
    const detail = coverageDetail([source('a', 'partial'), source('b', 'unavailable')]);
    expect(detail).toBe('Partial import: Source a — partial; Source b — unavailable.');
  });

  it('treats a not_imported source as incomplete rather than silently omitting it', () => {
    expect(coverageDetail([source('a', 'ready'), source('b', 'not_imported')])).toMatch(
      /Partial import: Source b — not imported\./,
    );
  });
});

describe('coverageDetail and the backfill front', () => {
  it('says how far the oldest-first traversal has got, after the importing clause', () => {
    const detail = coverageDetail([source('cpd', 'importing', { backfill: backfilling() })]);
    expect(detail).toMatch(/still rising/i);
    expect(detail).toContain(
      'Collected oldest first, up to Jan 17, 2024; later Find My Car records are not yet collected.',
    );
    expect(detail.indexOf('Still importing')).toBeLessThan(detail.indexOf('Collected oldest first'));
  });

  it('keeps explaining the backfill when the latest chunk ended failed', () => {
    // The defect this pins: the explanation used to be keyed on a healthy status, so it
    // vanished exactly when a chunk failed or the heartbeat went stale — the moment the
    // type counts look strangest and need it most.
    const detail = coverageDetail([source('cpd', 'failed', { backfill: backfilling() })]);
    expect(detail).toMatch(/Partial import: Source cpd — coverage run failed\./);
    expect(detail).toContain('Collected oldest first, up to Jan 17, 2024');
  });

  it('drops the date but keeps the order when meta reports no front', () => {
    const detail = coverageDetail([
      source('cpd', 'importing', { backfill: backfilling({ frontierDate: null }) }),
    ]);
    expect(detail).toContain(
      'Collected oldest first; later Find My Car records are not yet collected.',
    );
    expect(detail).not.toMatch(/up to/);
  });

  it('credits a type a separate pass read across every date', () => {
    const detail = coverageDetail([
      source('cpd', 'importing', { backfill: backfilling({ coveredTypes: ['TOW'] }) }),
    ]);
    expect(detail).toContain('Tow collected across every date by a separate pass.');
  });

  it('adds nothing when no backfill is in flight', () => {
    const detail = coverageDetail([source('cpd', 'importing')]);
    expect(detail).not.toMatch(/oldest first/i);
  });
});

describe('source helpers', () => {
  it('counts every status except ready as incomplete', () => {
    const sources = [
      source('a', 'ready'),
      source('b', 'importing'),
      source('c', 'partial'),
      source('d', 'not_imported'),
    ];
    expect(incompleteSources(sources).map((entry) => entry.id)).toEqual(['b', 'c', 'd']);
  });

  it('names the coverage run rather than the last run, which may be a newer scoped pass', () => {
    // `status` is derived from the source-wide coverage run while `latestRun` is the latest
    // run of any scope. During a TOW-only pass between blank chunks the two legitimately
    // disagree, and the old wording put "Last run failed" on the badge beside "Latest
    // attempt: running" on the same card.
    for (const status of ['ready', 'failed', 'unavailable'] as const) {
      const presentation = statusPresentation(status);
      expect(`${presentation.label} ${presentation.meaning}`).not.toMatch(
        /last run|most recent attempt|last attempt/i,
      );
    }
    expect(statusPresentation('failed').label).toBe('Coverage run failed');
    expect(statusPresentation('ready').label).toBe('Coverage run complete');
  });

  it('describes an unknown status without inventing meaning', () => {
    const presentation = statusPresentation('something_new');
    expect(presentation.label).toBe('something_new');
    expect(presentation.tone).toBe('neutral');
  });

  it('sums undated and stale counts across sources, tolerating missing values', () => {
    const sources = [
      source('a', 'ready', { undated: 4, staleCount: 2 }),
      source('b', 'ready', { undated: undefined as unknown as number, staleCount: 3 }),
    ];
    expect(sumUndated(sources)).toBe(4);
    expect(sumStale(sources)).toBe(5);
  });

  it('derives source-specific loaded-through, completion, unmapped and observation-expiry details', () => {
    const crimes = source('synth-crimes', 'ready', {
      name: 'Synthetic crime reports',
      count: 1200,
      analyticsCount: 1200,
      mapped: 1188,
      unmapped: 12,
      undated: 0,
      loadedDateRange: { from: '2001-01-01', to: '2026-09-21' },
      lastCompletedAt: '2026-10-01T04:39:00Z',
      lastCompletedRun: {
        id: 'run-1',
        status: 'complete',
        startedAt: '2026-10-01T04:22:00Z',
        finishedAt: '2026-10-01T04:39:00Z',
        requestedDateRange: null,
        pageBudget: 100,
        pagesCommitted: 90,
        rowsSeen: 1200,
        reason: 'traversal_complete',
        scope: 'broad',
        order: null,
      },
      freshnessTtlSeconds: null,
      staleCount: 0,
    });

    const fmc = source('synth-fmc', 'partial', {
      name: 'Synthetic vehicle search',
      count: 850,
      analyticsCount: 830,
      mapped: 790,
      unmapped: 40,
      undated: 15,
      loadedDateRange: { from: '1991-08-29', to: '2026-09-27' },
      lastCompletedAt: '2026-09-24T14:50:00Z',
      lastCompletedRun: {
        id: 'run-2',
        status: 'complete',
        startedAt: '2026-09-24T04:07:00Z',
        finishedAt: '2026-09-24T14:50:00Z',
        requestedDateRange: null,
        pageBudget: 3000,
        pagesCommitted: 2947,
        rowsSeen: 58806,
        reason: 'traversal_complete',
        scope: 'typed',
        recordType: 'TOW',
        order: 'newest_first',
      },
      freshnessTtlSeconds: 172800,
      staleCount: 810,
      backfill: backfilling({ frontierDate: '2026-09-27', stage: 'undated' }),
    });

    const items = summarizeSourcesCoverage([crimes, fmc]);
    expect(items).toHaveLength(2);

    const [crimeItem, fmcItem] = items;
    expect(crimeItem.loadedThrough).toContain('Loaded through Sep 21, 2026');
    expect(crimeItem.completion).toContain('Coverage run complete');
    expect(crimeItem.completion).toContain('whole source');
    expect(crimeItem.unmapped).toBe('12 unmapped of 1,200 in analytics (1,188 mapped)');
    expect(crimeItem.observationExpiry).toMatch(/stale count of zero does not mean current coverage/i);

    expect(fmcItem.loadedThrough).toContain('Loaded through Sep 27, 2026');
    expect(fmcItem.loadedThrough).toContain('15 without an event date');
    expect(fmcItem.completion).toContain('Partial');
    expect(fmcItem.completion).toContain('Tow only, newest first');
    expect(fmcItem.completion).toContain('dated records read up to Sep 27, 2026');
    expect(fmcItem.unmapped).toBe(
      '40 unmapped of 830 in analytics (790 mapped, 850 stored raw)',
    );
    expect(fmcItem.observationExpiry).toContain('810 expired observations (TTL 48 h)');
    expect(fmcItem.observationExpiry).toMatch(
      /never establishes current missing or held status/i,
    );

    const empty = describeSourceCoverage(
      source('empty', 'not_imported', {
        count: 0,
        analyticsCount: 0,
        mapped: 0,
        unmapped: 0,
        undated: 3,
      }),
    );
    expect(empty.loadedThrough).toBe('No dated records loaded, 3 without an event date');
    expect(empty.completion).toContain('no completed run recorded');
  });
});
