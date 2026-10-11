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

import type { LatestRun, MetaSource, SourceFilterSelection } from '../types/api';
import { isSourceSelected } from './filters';
import { formatEventDate } from './format';
import { OFFICIAL_TYPE_LABELS } from './typeCatalog';

/**
 * Find My Car types whose rows carry the source's own tow date, so an oldest-first
 * traversal reaches them in date order and the front is meaningful for them, until it has
 * passed the source's last dated record (`backfill.stage` is `undated`), after which no dated
 * type is behind the front and none is pending; see `activeBackfills`.
 *
 * STLVEH is deliberately absent: almost every stolen-vehicle record here comes from
 * the official Crimes dataset, a different population that is not traversed by this
 * backfill at all, so shading its recent months would be a lie about the data.
 */
export const DATED_TOW_TYPES = ['TOW', 'PVTTOW'] as const;

/** The parts of the filter model this module reads. */
export interface TypeSelection extends SourceFilterSelection {
  /** Exact source id, or null for every source. */
  source?: string | null;
  /** Multi-source selection (`sources=`), null/undefined = all sources, [] = none. */
  sources?: readonly string[] | null;
  /** null = every record type (including codes this build has never seen); [] = none. */
  types: readonly string[] | null;
}

export interface BackfillFront {
  source: MetaSource;
  /** Validated `YYYY-MM-DD`, or null when meta reports no front yet. */
  frontierDate: string | null;
  /** `YYYY-MM` of `frontierDate`. */
  frontierMonth: string | null;
  /**
   * True once the traversal has passed the source's last dated record. Nothing dated is then
   * behind the front, so `pendingTypes` is empty: not because a type is covered, but because the
   * dated records are behind the traversal. Records dated later are another matter, see
   * `collectedThrough`.
   */
  pastDated: boolean;
  /**
   * The later of the frontier and the source's loaded date range end: months after it hold
   * nothing this source has collected. Null when neither is a valid date.
   */
  collectedThrough: string | null;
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
    const pastDated = backfill.stage === 'undated';
    const loadedTo = source.loadedDateRange?.to;
    const loaded = isCalendarDate(loadedTo) ? loadedTo : null;
    fronts.push({
      source,
      frontierDate,
      frontierMonth: frontierDate ? frontierDate.slice(0, 7) : null,
      pastDated,
      collectedThrough:
        frontierDate && loaded
          ? loaded > frontierDate
            ? loaded
            : frontierDate
          : (frontierDate ?? loaded),
      pendingTypes: pastDated ? [] : DATED_TOW_TYPES.filter((code) => !covered.has(code)),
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
  /**
   * `YYYY-MM` the front sits in. This month is partly collected, so it is not shaded. Once the
   * traversal is past the dated records this is the month of the later of the frontier and the
   * loaded range end.
   */
  frontierMonth: string;
  frontierDate: string;
  /**
   * True when the traversal has passed the dated records: the shaded months then hold no
   * collected records at all, so a zero there means "not collected", never "none occurred".
   */
  pastDated: boolean;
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
    if (!isSourceSelected(filters, front.source.id)) continue;

    if (front.pastDated) {
      if (front.collectedThrough === null) continue;
      const selectedTypes = filters.types;
      const types = DATED_TOW_TYPES.filter(
        (code) => selectedTypes === null || selectedTypes.includes(code),
      );
      if (types.length === 0) continue;
      const collectedMonth = front.collectedThrough.slice(0, 7);
      const from = months.findIndex((month) => month > collectedMonth);
      if (from < 0) continue;
      return {
        fromIndex: from,
        frontierMonth: collectedMonth,
        frontierDate: front.collectedThrough,
        pastDated: true,
        types,
        sourceId: front.source.id,
      };
    }
    if (front.frontierMonth === null || front.frontierDate === null) continue;

    const selected = filters.types;
    const types = front.pendingTypes.filter((code) => selected === null || selected.includes(code));
    if (types.length === 0) continue;

    const fromIndex = months.findIndex((month) => month > (front.frontierMonth as string));
    if (fromIndex < 0) continue;

    return {
      fromIndex,
      frontierMonth: front.frontierMonth,
      frontierDate: front.frontierDate,
      pastDated: false,
      types,
      sourceId: front.source.id,
    };
  }
  return null;
}

/**
 * Partly-collected frontier month (`YYYY-MM`) for the given source/type selection,
 * derived from source backfill metadata independently of whether the rendered month
 * range extends past the frontier. Honors `stage`, `coveredTypes`, and selected scope.
 */
export function backfillFrontierMonth(
  sources: readonly MetaSource[],
  filters: TypeSelection,
): string | null {
  if (filters.types !== null && filters.types.length === 0) return null;

  for (const front of activeBackfills(sources)) {
    if (!isSourceSelected(filters, front.source.id)) continue;

    if (front.pastDated) {
      if (front.collectedThrough === null) continue;
      const selectedTypes = filters.types;
      const types = DATED_TOW_TYPES.filter(
        (code) => selectedTypes === null || selectedTypes.includes(code),
      );
      if (types.length === 0) continue;
      return front.collectedThrough.slice(0, 7);
    }

    if (front.frontierMonth === null || front.frontierDate === null) continue;
    const selected = filters.types;
    const types = front.pendingTypes.filter((code) => selected === null || selected.includes(code));
    if (types.length === 0) continue;
    return front.frontierMonth;
  }

  return null;
}

/**
 * The coverage-strip clause, emitted whenever a backfill is in flight — including
 * when its latest chunk ended failed or its heartbeat went stale.
 */
export function backfillDetail(sources: readonly MetaSource[]): string | null {
  const sentences: string[] = [];
  for (const front of activeBackfills(sources)) {
    if (front.pastDated) {
      const through = front.frontierDate ? `, up to ${formatEventDate(front.frontierDate)}` : '';
      const refreshed =
        front.frontierDate !== null &&
        front.collectedThrough !== null &&
        front.collectedThrough > front.frontierDate;
      sentences.push(
        `This traversal read dated Find My Car records oldest first${through}; undated records are still only partly collected. ` +
          (refreshed
            ? `Records dated after that came from separate reads, through ${formatEventDate(front.collectedThrough as string)}, and the newest day is incomplete.`
            : 'Records dated later have not been collected.'),
      );
      continue;
    }
    const reached = front.frontierDate ? `, up to ${formatEventDate(front.frontierDate)}` : '';
    sentences.push(
      `Collected oldest first${reached}; later Find My Car records are not yet collected.`,
    );
    if (front.coveredTypes.length > 0) {
      sentences.push(
        `${typeLabelList(front.coveredTypes)} collected across every date by a separate pass.`,
      );
    }
  }
  return sentences.length > 0 ? sentences.join(' ') : null;
}

/**
 * Per-source traversal detail for the methodology panel's run details.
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
  const frontier = order && isCalendarDate(backfill.frontierDate) ? backfill.frontierDate : null;
  const covered = backfill.coveredTypes ?? [];
  if (!order && !frontier && covered.length === 0) return null;
  const pastDated = backfill.order === 'oldest_first' && backfill.stage === 'undated';

  const parts: string[] = [];
  if (order) parts.push(`Traversal order: ${order}`);
  if (pastDated) {
    parts.push(
      frontier ? `dated records read up to ${formatEventDate(frontier)}` : 'past the last dated record',
    );
    if (backfill.inProgress) parts.push('undated records still loading');
  } else {
    if (frontier) parts.push(`reached ${formatEventDate(frontier)}`);
    if (covered.length > 0) {
      parts.push(`${typeLabelList(covered)} collected across every date by a separate pass`);
    }
  }
  return `${parts.join(' · ')}.`;
}

/**
 * Which population a run read, for the label beside it.
 */
export function runScopeLabel(run: LatestRun | null | undefined): string | null {
  if (!run?.scope) return null;
  const scope =
    run.scope === 'typed'
      ? run.recordType
        ? `${OFFICIAL_TYPE_LABELS[run.recordType] ?? run.recordType} only`
        : 'one record type'
      : 'whole source';
  const order =
    run.order === 'oldest_first'
      ? ', oldest first'
      : run.order === 'newest_first'
        ? ', newest first'
        : '';
  return `${scope}${order}`;
}

/** "Tow"; "Tow and Private tow"; "Tow, Private tow and Stolen vehicle". Unknown codes stay raw. */
export function typeLabelList(codes: readonly string[]): string {
  const labels = codes.map((code) => OFFICIAL_TYPE_LABELS[code] ?? code);
  if (labels.length <= 1) return labels[0] ?? '';
  return `${labels.slice(0, -1).join(', ')} and ${labels[labels.length - 1]}`;
}

function isCalendarDate(value: string | null | undefined): value is string {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const [year, month, day] = value.split('-').map(Number);
  if (month < 1 || month > 12 || day < 1) return false;
  return day <= new Date(Date.UTC(year, month, 0)).getUTCDate();
}
