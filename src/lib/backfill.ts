/**
 * What the historical backfill has and has not reached, as pure functions over
 * `/api/meta`.
 *
 * The Find My Car traversal walks the source oldest record first, so "how many TOW
 * records are loaded" is not a fact about Chicago — it is a fact about where the
 * traversal has got to. Roughly 97% of the source's municipal tow rows are dated
 * 2024 or later, so until the front crosses 2024 the TOW total reads as a fraction
 * of the private-tow total and invites exactly the wrong conclusion. Everything
 * here exists to say so in the places a reader would otherwise draw it.
 */

import type { MetaSource } from '../types/api';
import { formatEventDate } from './format';
import { OFFICIAL_TYPE_LABELS } from './typeCatalog';

/**
 * Find My Car types whose rows carry the source's own tow date, so an oldest-first
 * traversal reaches them in date order and the front is meaningful for them.
 *
 * STLVEH is deliberately absent: almost every stolen-vehicle record here comes from
 * the official Crimes dataset, a different population that is not traversed by this
 * backfill at all, so shading its recent months would be a lie about the data.
 */
export const DATED_TOW_TYPES = ['TOW', 'PVTTOW'] as const;

/** The parts of the filter model this module reads. */
export interface TypeSelection {
  /** Exact source id, or null for every source. */
  source: string | null;
  /** null = every record type (including codes this build has never seen); [] = none. */
  types: string[] | null;
}

export interface BackfillFront {
  source: MetaSource;
  /** Validated `YYYY-MM-DD`, or null when meta reports no front yet. */
  frontierDate: string | null;
  /** `YYYY-MM` of `frontierDate`. */
  frontierMonth: string | null;
  /** Dated tow types no separate pass has already read across every date. */
  pendingTypes: string[];
  /** Record types a separate scoped pass has read across every date (date coverage, not proven completeness). */
  coveredTypes: string[];
}

/**
 * Oldest-first backfills still in flight, in meta order.
 *
 * `order` is checked as well as `inProgress` because every claim downstream —
 * "months after the front are not yet collected" — only holds for an ascending
 * traversal. A descending or unordered run reports nothing rather than reporting
 * the shading backwards.
 */
export function activeBackfills(sources: readonly MetaSource[]): BackfillFront[] {
  const fronts: BackfillFront[] = [];
  for (const source of sources) {
    const backfill = source.backfill;
    if (!backfill?.inProgress || backfill.order !== 'oldest_first') continue;
    const coveredTypes = backfill.coveredTypes ?? [];
    const covered = new Set(coveredTypes);
    const frontierDate = isCalendarDate(backfill.frontierDate) ? backfill.frontierDate : null;
    fronts.push({
      source,
      frontierDate,
      frontierMonth: frontierDate ? frontierDate.slice(0, 7) : null,
      pendingTypes: DATED_TOW_TYPES.filter((code) => !covered.has(code)),
      coveredTypes,
    });
  }
  return fronts;
}

/**
 * The in-flight front that has still not collected `code`, or null.
 *
 * "The collection has not reached them yet" is a claim about an unfinished traversal. Once the
 * traversal completes, or a separate scoped pass has collected that type in full, the claim is
 * false — and it was false too on a build with no backfill at all — so the prose that rests on
 * it has to ask first rather than assume.
 */
export function pendingFront(sources: readonly MetaSource[], code: string): BackfillFront | null {
  return activeBackfills(sources).find((front) => front.pendingTypes.includes(code)) ?? null;
}

export interface UncollectedMonths {
  /** First index in `months` the traversal has not reached; everything from here is shaded. */
  fromIndex: number;
  /** `YYYY-MM` the front sits in. This month is partly collected, so it is not shaded. */
  frontierMonth: string;
  frontierDate: string;
  /** The selected codes that make the shading applicable, in `DATED_TOW_TYPES` order. */
  types: string[];
  sourceId: string;
}

/**
 * Which monthly buckets the backfill has not reached, or null when the question does
 * not apply to the current selection.
 *
 * The front's own month is *partly* collected, so it stays unshaded and carries the
 * marker instead; only months strictly after it are unreached. Not applicable when
 * the selection excludes the backfilling source, selects no record type, or selects
 * only types the front does not govern (STLVEH, or a type a separate pass has already
 * read across every date).
 */
export function uncollectedMonths(
  months: readonly string[],
  sources: readonly MetaSource[],
  filters: TypeSelection,
): UncollectedMonths | null {
  if (months.length === 0) return null;
  if (filters.types !== null && filters.types.length === 0) return null;

  for (const front of activeBackfills(sources)) {
    if (filters.source !== null && filters.source !== front.source.id) continue;
    if (front.frontierMonth === null || front.frontierDate === null) continue;

    const selected = filters.types;
    const types = front.pendingTypes.filter((code) => selected === null || selected.includes(code));
    if (types.length === 0) continue;

    const fromIndex = months.findIndex((month) => month > (front.frontierMonth as string));
    if (fromIndex < 0) continue; // the front is at or past the end of the plotted range

    return {
      fromIndex,
      frontierMonth: front.frontierMonth,
      frontierDate: front.frontierDate,
      types,
      sourceId: front.source.id,
    };
  }
  return null;
}

/**
 * The coverage-strip clause, emitted whenever a backfill is in flight — including
 * when its latest chunk ended failed or its heartbeat went stale. A run that stalls
 * mid-traversal has *more* need of this sentence, not less; keying it on a healthy
 * status is what made the explanation disappear exactly when the numbers looked
 * strangest.
 */
export function backfillDetail(sources: readonly MetaSource[]): string | null {
  const sentences: string[] = [];
  for (const front of activeBackfills(sources)) {
    const reached = front.frontierDate ? `, up to ${formatEventDate(front.frontierDate)}` : '';
    sentences.push(
      `Collected oldest first${reached}; later Find My Car records are not yet collected.`,
    );
    if (front.coveredTypes.length > 0) {
      sentences.push(`${typeLabelList(front.coveredTypes)} collected across every date by a separate pass.`);
    }
  }
  return sentences.length > 0 ? sentences.join(' ') : null;
}

/**
 * Per-source traversal detail for the methodology panel's run details. Null when meta
 * reports no order, no front and no separately collected type — an unknown position is
 * left unstated rather than dressed up as "not started".
 */
export function backfillRunNote(source: MetaSource): string | null {
  const backfill = source.backfill;
  if (!backfill) return null;

  const order =
    backfill.order === 'oldest_first'
      ? 'oldest records first'
      : backfill.order === 'newest_first'
        ? 'newest records first'
        : null;
  // A front only means anything against a known order.
  const frontier = order && isCalendarDate(backfill.frontierDate) ? backfill.frontierDate : null;
  const covered = backfill.coveredTypes ?? [];
  if (!order && !frontier && covered.length === 0) return null;

  const parts: string[] = [];
  if (order) parts.push(`Traversal order: ${order}`);
  if (frontier) parts.push(`reached ${formatEventDate(frontier)}`);
  if (covered.length > 0) parts.push(`${typeLabelList(covered)} collected across every date by a separate pass`);
  return `${parts.join(' · ')}.`;
}

/** "Tow"; "Tow and Private tow"; "Tow, Private tow and Stolen vehicle". Unknown codes stay raw. */
export function typeLabelList(codes: readonly string[]): string {
  const labels = codes.map((code) => OFFICIAL_TYPE_LABELS[code] ?? code);
  if (labels.length <= 1) return labels[0] ?? '';
  return `${labels.slice(0, -1).join(', ')} and ${labels[labels.length - 1]}`;
}

/**
 * Strict calendar date. The server is the gate for this, but a malformed value must
 * shade nothing rather than slice a bogus month out of it, so the shape and the
 * day-of-month are re-checked here (2026-02-30 is not a date).
 */
function isCalendarDate(value: string | null | undefined): value is string {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const [year, month, day] = value.split('-').map(Number);
  if (month < 1 || month > 12 || day < 1) return false;
  return day <= new Date(Date.UTC(year, month, 0)).getUTCDate();
}
