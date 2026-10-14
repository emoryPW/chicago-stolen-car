import { describe, expect, it } from 'vitest';
import type { MetaSource } from '../types/api';
import {
  ABSENCE_CAUTION,
  RECENT_REFRESH_INTERVAL_MS,
  calendarDaysBetween,
  describeRecentCoverage,
  findCpdSource,
  modeForRecentWindow,
  shouldPollRecent,
} from './recent';

function cpd(patch: Partial<MetaSource> = {}): MetaSource {
  return {
    id: 'cpd-find-my-car',
    name: 'Synthetic Find My Car',
    url: null,
    status: 'partial',
    count: 10,
    analyticsCount: 10,
    lastUpdated: '2026-10-14T22:56:00Z',
    lastCompletedAt: null,
    loadedDateRange: { from: '2023-01-01', to: '2026-09-30' },
    undated: 0,
    mapped: 10,
    unmapped: 0,
    coverage: null,
    freshnessTtlSeconds: null,
    staleCount: 0,
    latestRun: null,
    backfill: { inProgress: false, order: null, frontierDate: null, stage: null, coveredTypes: [] },
    ...patch,
  };
}

const BASE = { from: '2026-10-08', to: '2026-10-14', metaLoading: false, metaError: null };

describe('modeForRecentWindow', () => {
  it('keeps heatmap and areas, switches points and clusters to heatmap', () => {
    expect(modeForRecentWindow('heatmap')).toBe('heatmap');
    expect(modeForRecentWindow('districts')).toBe('districts');
    expect(modeForRecentWindow('points')).toBe('heatmap');
    expect(modeForRecentWindow('clusters')).toBe('heatmap');
  });
});

describe('shouldPollRecent', () => {
  const base = { active: true, visible: true, anyInFlight: false, now: 1_000_000, lastPollAt: 0 };
  it('polls only when active, visible, idle and the interval elapsed', () => {
    expect(RECENT_REFRESH_INTERVAL_MS).toBe(300_000);
    expect(shouldPollRecent(base)).toBe(true);
    expect(shouldPollRecent({ ...base, active: false })).toBe(false);
    expect(shouldPollRecent({ ...base, visible: false })).toBe(false);
    expect(shouldPollRecent({ ...base, anyInFlight: true })).toBe(false);
    expect(shouldPollRecent({ ...base, lastPollAt: base.now - 299_999 })).toBe(false);
    expect(shouldPollRecent({ ...base, lastPollAt: base.now - 300_000 })).toBe(true);
  });
});

describe('describeRecentCoverage', () => {
  it('says the window is ahead of the held date and that no rows is not evidence', () => {
    const result = describeRecentCoverage({ ...BASE, source: cpd(), selectedTotal: 0 });
    expect(result.behindDays).toBe(14);
    expect(result.retainedThrough).toBe('2026-09-30');
    expect(result.retained).toContain('2026-09-30');
    expect(result.retained).toContain('14 days');
    expect(result.absenceCaution).toBe(true);
    expect(ABSENCE_CAUTION).toContain('not evidence');
    expect(result.caveats.join(' ')).toContain('Partial coverage');
    expect(result.lastWrite).toContain('Oct 14, 2026');
    expect(result.countText).toContain('0 held Find My Car records match');
  });

  it('does not report a pending count as zero', () => {
    const result = describeRecentCoverage({ ...BASE, source: cpd(), selectedTotal: null });
    expect(result.countText).toBeNull();
  });

  it('flags an empty result even when the copy is current', () => {
    const current = cpd({ status: 'ready', loadedDateRange: { from: '2023-01-01', to: '2026-10-14' } });
    const empty = describeRecentCoverage({ ...BASE, source: current, selectedTotal: 0 });
    expect(empty.behindDays).toBeNull();
    expect(empty.absenceCaution).toBe(true);
    expect(empty.caveats).toEqual([]);
    const some = describeRecentCoverage({ ...BASE, source: current, selectedTotal: 12 });
    expect(some.absenceCaution).toBe(false);
    expect(some.countText).toContain('12 held Find My Car records match');
  });

  it('describes a partly covered window and a missing source', () => {
    const mid = cpd({ loadedDateRange: { from: '2023-01-01', to: '2026-10-11' } });
    const partial = describeRecentCoverage({ ...BASE, source: mid, selectedTotal: 3 });
    expect(partial.behindDays).toBe(3);
    expect(partial.retained).toContain('last 3 days');
    expect(partial.absenceCaution).toBe(true);
    const loading = describeRecentCoverage({ ...BASE, source: null, metaLoading: true, selectedTotal: null });
    expect(loading.retained).toContain('Checking');
    const failed = describeRecentCoverage({ ...BASE, source: null, metaError: 'x', selectedTotal: null });
    expect(failed.retained).toContain('unavailable');
    const none = describeRecentCoverage({
      ...BASE,
      source: cpd({ loadedDateRange: { from: null, to: null } }),
      selectedTotal: 0,
    });
    expect(none.retained).toContain('No dated Find My Car records');
  });
});

describe('helpers', () => {
  it('counts calendar days and finds the CPD source', () => {
    expect(calendarDaysBetween('2026-09-30', '2026-10-14')).toBe(14);
    expect(calendarDaysBetween('2024-02-28', '2024-03-01')).toBe(2);
    expect(findCpdSource([cpd()])?.id).toBe('cpd-find-my-car');
    expect(findCpdSource(undefined)).toBeNull();
  });
});
