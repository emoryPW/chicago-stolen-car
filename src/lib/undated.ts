/**
 * Why the loaded counts of undated Find My Car records are not their size, as pure functions
 * over `/api/meta`.
 *
 * In Find My Car almost only tows carry a tow date (docs/SOURCES.md, "Only TOW and PVTTOW carry
 * event dates"). Read oldest first, the source lists every undated record after all its dated
 * ones, so its repossessions, plate reports, own stolen-vehicle rows and unconfirmed codes sit
 * in the end an unfinished traversal has barely read. Their loaded counts then measure
 * collection, not how common they are. The old note that stolen-vehicle rows usually have no tow
 * date is true of the source (it is the largest undated type there); what it left out is that the
 * undated end is unread, so a loaded count says what was collected, not what the source holds.
 *
 * The gate is the contract's `backfill.stage` (docs/API.md § Coverage run and `backfill`), not
 * `inProgress`, which is a run-status artefact: `dated` or `undated` means an oldest-first
 * traversal's cursor is inside the source's listing, so the part of the undated end beyond that
 * cursor has not been read. A null stage (an older API, or a legacy cursor that cannot say)
 * gives no hint rather than a guess. None of the wording uses a quantifier such as "most", which
 * the tail pass itself would make false part-way through, and none carries a figure that is only
 * true today.
 */

import type { MetaSource, MetaType } from '../types/api';
import { formatCount } from './format';

/** Find My Car's dated types; every other type there almost never carries a tow date. */
export const TOW_DATED_TYPES: readonly string[] = ['TOW', 'PVTTOW'];

/**
 * Official crime reports file under STLVEH too and make up almost all of it, so its total is
 * a Find My Car count only when the selection is that source alone.
 */
const SHARED_CODE = 'STLVEH';

/** Shown after a type code in the filter list. */
export const UNDATED_TAIL_MARKER = 'not yet fully collected';

export const UNDATED_TAIL_TYPE_NOTE = `Types marked “${UNDATED_TAIL_MARKER}” are almost never dated in Find My Car, which lists undated records after every dated one. Its oldest-first collection has not finished that part, so a loaded count there is what was collected, not what the source holds, and a small one does not mean the type is rare.`;

export const DATED_TYPES_NOTE =
  'In Find My Car almost only tows (TOW, PVTTOW) carry a tow date; its stolen-vehicle rows usually have none.';

export const UNDATED_TAIL_COUNT_NOTE =
  'Find My Car lists its undated records after all its dated ones, and its oldest-first collection has not finished them, so undated records are only partly loaded.';

/**
 * The source whose oldest-first traversal has not finished its undated end, or null.
 * `selectedSource` is the source filter: one that excludes the source makes the question moot.
 */
export function unreadUndatedTail(
  sources: readonly MetaSource[],
  selectedSource: string | null,
): MetaSource | null {
  for (const source of sources) {
    const backfill = source.backfill;
    if (!backfill || backfill.order !== 'oldest_first') continue;
    if (backfill.stage !== 'dated' && backfill.stage !== 'undated') continue;
    // A finished traversal still reports stage 'undated' (its last page held no dated row), but it
    // has read the whole listing. A failed or partial run has not, so those keep the hint.
    const run = source.coverageRun;
    if (run && run.status === 'complete' && run.reason === 'traversal_complete') continue;
    if (selectedSource !== null && selectedSource !== source.id) continue;
    return source;
  }
  return null;
}

/** The codes whose loaded count is only part of what that unread end holds. */
export function undatedTailTypes(
  codes: readonly string[],
  tail: MetaSource | null,
  selectedSource: string | null,
): string[] {
  if (!tail) return [];
  return codes.filter(
    (code) => !TOW_DATED_TYPES.includes(code) && (code !== SHARED_CODE || selectedSource === tail.id),
  );
}

/**
 * The methodology bullet. Its one fixed figure is dated (docs/SOURCES.md, the second
 * source-audit run of 2026-09-21) and sits beside the live loaded count from meta, so the pair
 * ages visibly rather than silently; with no REPOSS entry in meta the comparison is dropped.
 */
export function undatedTailExplanation(types: readonly MetaType[]): string {
  const reposs = types.find((type) => type.code === 'REPOSS');
  const scale = reposs
    ? ` On 21 September 2026 the source's own search advertised 72,224 repossession records; ${formatCount(reposs.count)} are loaded here.`
    : '';
  return (
    'Find My Car gives a tow date almost only to tows (TOW, PVTTOW) and, read oldest first as ' +
    'this collection reads it, lists every undated record after all its dated ones. The ' +
    "collection has not finished that undated end, so the source's repossessions, plate " +
    'reports, own stolen-vehicle rows and codes of unconfirmed meaning are only partly loaded, ' +
    `and a count here is what was loaded, not what the source holds.${scale}`
  );
}
