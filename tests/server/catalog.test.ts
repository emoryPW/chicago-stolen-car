import { describe, expect, it } from 'vitest';
import {
  cpdBackfillWarning,
  crimeLagWarning,
  rereadDatesWarning,
  staleObservationWarning,
  WARNINGS,
} from '../../server/catalog';

/** Exact wording of the public sentences. Every input is synthetic. */

const IN_RANGE =
  'The Find My Car historical backfill collects oldest records first and has reached 2024-04-09; Find My Car records dated after that are only partially collected until it finishes, so recent months, and municipal tows (TOW) in particular, are underrepresented and record-type counts are provisional.';

describe('cpdBackfillWarning', () => {
  it('keeps the in-range wording for a dated or unknown stage', () => {
    expect(cpdBackfillWarning('2024-04-09', [], 'dated')).toBe(IN_RANGE);
    expect(cpdBackfillWarning('2024-04-09', [], null)).toBe(IN_RANGE);
  });

  it('says what the traversal did once past the dated records, with nothing loaded beyond', () => {
    const text = cpdBackfillWarning('2025-03-14', ['TOW', 'PVTTOW'], 'undated', '2025-03-14');
    expect(text).toBe(
      'The Find My Car historical backfill reads the source oldest record first. This traversal read dated records through 2025-03-14 ' +
        'and has moved on to the records the source lists without a tow date, which are only partly collected, ' +
        'so counts of record types that carry no tow date are provisional. ' +
        'Find My Car records dated after 2025-03-14 have not been collected, and continuing this backfill will not reliably collect them, ' +
        'because the source lists newly dated records ahead of its undated ones.',
    );
    expect(text).not.toMatch(/separate pass|only partially|underrepresented/);
    expect(cpdBackfillWarning('2025-03-14', [], 'undated', null)).toContain('have not been collected');
  });

  it('stays true after a refresh has loaded dated rows past the frontier', () => {
    const text = cpdBackfillWarning('2025-03-14', [], 'undated', '2025-03-20');
    expect(text).toContain('were loaded by separate whole-date refresh reads (this copy holds dated records through 2025-03-20)');
    expect(text).toContain('the newest day is always incomplete');
    expect(text).not.toMatch(/have not been collected/);
    expect(text).not.toMatch(/recheck/i);
  });

  it('hedges without a frontier', () => {
    const text = cpdBackfillWarning(null, [], 'undated', '2025-03-20');
    expect(text).toContain('This traversal read dated records and has moved on');
    expect(text).toContain('dated after the newest date it collected are held depends on reads other than this traversal');
    expect(text).not.toMatch(/have not been collected/);
  });

  it('leaves a legacy cursor (unknown stage, no frontier) on the hedged fallback', () => {
    const text = cpdBackfillWarning(null, [], null);
    expect(text).toContain('has not recorded its position');
    expect(text).toContain('may or may not have passed');
    expect(text).not.toMatch(/has reached/);
  });
});

describe('crimeLagWarning', () => {
  it('keeps the publisher claim apart from this copy and states the missing window', () => {
    expect(crimeLagWarning('2026-02-01', '2026-09-01', null)).toBe(
      'Official crime reports are preliminary and can still change; the publisher describes the dataset as refreshed daily with the most recent seven days withheld. ' +
        'This copy holds reports dated through 2026-02-01, from a load that finished on 2026-09-01 (UTC); later reports are not in it until it is loaded again. ' +
        'Crime rows have no freshness window, so a stale count of zero does not mean this copy is current.',
    );
  });

  it('drops each clause its data cannot support', () => {
    expect(crimeLagWarning('2026-02-01', null, null)).not.toContain('from a load');
    expect(crimeLagWarning(null, null, null).split('. ')).toHaveLength(2);
    expect(crimeLagWarning('2026-02-01', '2026-09-01', 86400)).not.toContain('freshness window');
  });
});

describe('rereadDatesWarning', () => {
  it('lists every open date', () => {
    const text = rereadDatesWarning(3, ['2023-06-02', '2023-07-19']);
    expect(text).toContain(
      'Of the 3 tow dates re-read to check for that, 2 have not been verified: 2023-06-02 and 2023-07-19. Records dated on those days may be missing',
    );
    expect(text).not.toMatch(/recheck/i);
  });

  it('reads in the singular', () => {
    const text = rereadDatesWarning(1, ['2023-06-02']);
    expect(text).toContain('Of the 1 tow date re-read to check for that, 1 has not been verified: 2023-06-02. Records dated on that day');
    expect(text).not.toMatch(/recheck/i);
  });
});

describe('staleObservationWarning', () => {
  it('says how recency follows what was read last', () => {
    expect(staleObservationWarning('Synthetic source', 5)).toBe(
      'Synthetic source: 5 retained record(s) have observations older than the configured freshness window and are labelled stale, not current. ' +
        'A record is observed again only when a collection pass reads it, and a pass over particular record types or dates refreshes only those records, ' +
        'so which records count as recent follows what was read most recently, not which vehicles are still listed or held.',
    );
  });
});

describe('WARNINGS.cpdUndated', () => {
  it('says almost only tows carry a tow date, without a quantifier such as many', () => {
    expect(WARNINGS.cpdUndated).toContain('almost only tows');
    expect(WARNINGS.cpdUndated).not.toMatch(/\bmany\b/i);
  });
});
