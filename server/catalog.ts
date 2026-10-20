/**
 * Static vocabulary: record types verified from the Find My Car search form option values
 * (docs/SOURCES.md) and the standing warning texts required by docs/API.md.
 */

export const CRIME_SOURCE_ID = 'chicago-crimes';
export const CPD_SOURCE_ID = 'cpd-find-my-car';

export type TypeConfidence = 'confirmed' | 'inferred' | 'unknown';

export interface TypeDefinition {
  code: string;
  label: string;
  description: string;
  confidence: TypeConfidence;
}

/** Official six labels, exactly as offered by the source search form. */
export const KNOWN_TYPES: TypeDefinition[] = [
  {
    code: 'LSTPLT',
    label: 'Lost Plates',
    description: 'Lost license plate report. Not a vehicle theft.',
    confidence: 'confirmed',
  },
  {
    code: 'PVTTOW',
    label: 'Private Tow',
    description: 'Tow reported by a private towing operator rather than the city.',
    confidence: 'confirmed',
  },
  {
    code: 'REPOSS',
    label: 'Repossession',
    description: 'Reported repossession. Not a police or private tow.',
    confidence: 'confirmed',
  },
  {
    code: 'STLPLT',
    label: 'Stolen Plates',
    description: 'Stolen license plate report. Not a vehicle theft.',
    confidence: 'confirmed',
  },
  {
    code: 'STLVEH',
    label: 'Stolen Vehicle',
    description:
      'Stolen vehicle record. Operational rows often carry no tow date, and official crime reports in this category can include attempts. A record does not establish that a vehicle is still missing.',
    confidence: 'confirmed',
  },
  {
    code: 'TOW',
    label: 'Tow',
    description: 'Municipal tow record.',
    confidence: 'confirmed',
  },
];

const KNOWN_TYPE_MAP = new Map(KNOWN_TYPES.map((type) => [type.code, type]));

/** Unknown codes are preserved rather than dropped, and labelled as unverified. */
export function describeType(code: string): TypeDefinition {
  const known = KNOWN_TYPE_MAP.get(code);
  if (known) return known;
  return {
    code,
    label: code,
    description: 'Record type code seen in source data but not documented by the source search form.',
    confidence: 'unknown',
  };
}

/**
 * Allowlist for the public `latestRun.reason` field. Anything the ledger holds that is not
 * one of these short codes is published as null: a reason string is never a channel for raw
 * error text, request URLs or private filters, even if a future collector writes one there.
 */
export const PUBLIC_RUN_REASONS = new Set<string>([
  'budget_reached',
  'schema_changed',
  'access_denied',
  'interrupted',
  'request_failed',
  'source_fault',
  'no_results',
  'traversal_complete',
]);

export function publicRunReason(reason: string | null): string | null {
  if (reason === null) return null;
  return PUBLIC_RUN_REASONS.has(reason) ? reason : null;
}

export const WARNINGS = {
  recordsNotIncidents:
    'Counts are source records, not unique crimes or unique vehicles. One incident can produce several records and one case can involve several vehicles.',
  residualOverlap:
    'Overlap between sources is only removed on exact case-number matches. Some duplicate real-world events can remain in these counts.',
  recordsViewRetainsMatches:
    'Records view: Find My Car stolen-vehicle rows that exactly match a loaded official theft case are retained here, so cross-source duplicates are included.',
  cpdOffsetPagination:
    'Find My Car uses offset pagination over changing operational results. Even a completed traversal is not a consistent snapshot or a complete historical archive.',
  cpdUndated:
    'In Find My Car almost only tows (TOW, PVTTOW) carry a tow date; its stolen-vehicle rows usually have none, and the undated part of that source may not be fully collected. Undated records are excluded whenever a date filter is applied.',
  cpdStatusUnknown:
    'Find My Car observations describe when a record was last seen in search results, not whether a vehicle is currently missing or held.',
  // Fallback wording for an oldest-first backfill whose cursor carries no usable frontier
  // date: every run resumed from a legacy `{"committed_page": N}` cursor starts out this way.
  // Emitted only while that backfill is unfinished and has not passed its dated records, which
  // is also the answer when the cursor cannot say where the traversal stands (a legacy cursor
  // carries no page counts, so its stage is null); see cpdBackfillWarning.
  cpdBackfillInProgress:
    'The Find My Car historical backfill collects oldest records first and has not recorded its position, so it may or may not have passed the source\'s dated records: recent tows may be underrepresented and record-type counts are provisional.',
  approximateGeography:
    'Mapped positions are block-level: official block coordinates or a locally derived block centroid. They are not precise addresses and never impound locations.',
} as const;

/**
 * Where a blank ascending traversal stands against the source's own split between its dated
 * records and the undated ones it lists after them. Derived in meta.ts (`datedStage`); declared
 * here because the backfill warning is worded by it.
 */
export type BackfillStage = 'dated' | 'undated';

/** "Tow", "Tow and Private Tow", "Tow, Private Tow and Repossession". */
function joinList(items: readonly string[]): string {
  if (items.length <= 1) return items.join('');
  return `${items.slice(0, -1).join(', ')} and ${items[items.length - 1]}`;
}

function joinLabels(codes: readonly string[]): string {
  return joinList(codes.map((code) => describeType(code).label));
}

/**
 * Find My Car serves a fixed 20 rows per results page (docs/SOURCES.md), so an unreadable
 * page is a loss of *up to* 20 records — the last page of a traversal holds fewer, and a
 * skipped page's rows may also have been served at another offset by the same live pagination.
 */
export const CPD_PAGE_SIZE = 20;

/**
 * The standing explanation for why recent months, and municipal tows above all, read low:
 * the historical traversal is ordered oldest first and has only reached `frontierDate`.
 * Without a frontier the claim stays qualitative rather than inventing a date.
 *
 * Municipal tows are singled out only while TOW is still behind the frontier. Once a
 * TOW-scoped pass has finished, that clause is false and the warning contradicted itself in
 * consecutive sentences — "municipal tows in particular are underrepresented", then a
 * separate pass having collected them — so the clause is dropped for exactly that case.
 *
 * A finished scoped pass covers every *date*; it is not proof that every row was served.
 * It reads the same offset pagination over the same live table, which re-served about 2% of
 * read positions and so skipped about as many (docs/SOURCES.md), and a DESC scoped pass is
 * the more exposed direction. The sentence therefore claims date coverage and points back at
 * the standing offset-pagination warning rather than claiming completeness.
 *
 * Once the traversal's last committed page held rows and not one tow date, it has passed the
 * source's own end of dated records (`stage` is `undated`) and every claim above is false at
 * once: nothing dated lies ahead of it, so "only partially collected until it finishes" and
 * "underrepresented" no longer hold. What is true instead is said, and it says what THIS
 * TRAVERSAL did rather than what the collection holds: other reads (whole-date rechecks and incremental head refreshes) can
 * load dated rows past the frontier while the stage stays `undated`, so "not collected" is
 * said only when the loaded date range ends at the frontier, and is otherwise told as what
 * those refreshes did. Both branches are true before and after such a refresh. "Not
 * reliably" rather than "never": a record listed after the dated end has moved past the point
 * a resume starts from does lie ahead of the traversal.
 *
 * A stage of null (a legacy cursor with no page counts, a descending run, a typed fallback)
 * cannot be told apart from "still in range", so it keeps the in-range wording below.
 * src/lib/backfill.ts words the coverage strip from the same field; change both together.
 */
export function cpdBackfillWarning(
  frontierDate: string | null,
  coveredTypes: readonly string[] = [],
  stage: BackfillStage | null = null,
  loadedTo: string | null = null,
): string {
  if (stage === 'undated') return pastDatedRecordsWarning(frontierDate, loadedTo);
  const worstCase = coveredTypes.includes('TOW') ? '' : ', and municipal tows (TOW) in particular,';
  const base =
    frontierDate === null
      ? WARNINGS.cpdBackfillInProgress
      : `The Find My Car historical backfill collects oldest records first and has reached ${frontierDate}; ` +
        'Find My Car records dated after that are only partially collected until it finishes, so recent ' +
        `months${worstCase} are underrepresented and record-type counts are provisional.`;
  if (coveredTypes.length === 0) return base;
  return (
    `${base} A separate pass over every date has collected ${joinLabels(coveredTypes)} records, ` +
    'subject to the same offset-pagination caveat.'
  );
}

function pastDatedRecordsWarning(frontierDate: string | null, loadedTo: string | null): string {
  const through = frontierDate === null ? '' : ` through ${frontierDate}`;
  const after = frontierDate ?? 'the newest date it collected';
  const head =
    `The Find My Car historical backfill reads the source oldest record first. This traversal read dated records${through} ` +
    'and has moved on to the records the source lists without a tow date, which are only partly collected, ' +
    'so counts of record types that carry no tow date are provisional. ';
  let later: string;
  if (frontierDate !== null && (loadedTo === null || loadedTo <= frontierDate)) {
    later = `Find My Car records dated after ${after} have not been collected, and `;
  } else if (frontierDate !== null) {
    later =
      `Find My Car records dated after ${after} were loaded by independent refresh reads (this copy holds dated records through ${loadedTo}), ` +
      'not by this traversal, and the newest day is always incomplete; and ';
  } else {
    later = `Whether Find My Car records dated after ${after} are held depends on reads other than this traversal; and `;
  }
  return (
    `${head}${later}continuing this backfill will not reliably collect them, because the source lists newly dated records ahead of its undated ones.`
  );
}

/**
 * A results page the source will not render.
 *
 * Probed 2026-09-24 with a fresh read-only client: Find My Car answers HTTP 500 in about a
 * second for any results page that happens to contain one particular record, while its
 * neighbours return 200 with 20 rows each. Seen at a TOW DESC page and again at a TOW ASC
 * page, both inside the dense tow date 2026-08-03. The fault follows the row, not the offset,
 * so the failing page moves as tows are added and released. Before this, the collector
 * replayed its committed page at every resume and could never advance past such a page: the
 * TOW pass stalled for 1.7 hours across 25 chunks on one of them.
 *
 * The collector now skips a page only on page-specific evidence (a neighbour that reads fine
 * plus a recheck a minute later) and records the skip in its private cursor. It also carries
 * on when the page it re-fetches at a resume will not render, and that is a loss of the same
 * kind: the page as committed cannot have held the unrenderable record, so the record has
 * moved onto it since and was never read. `pageCount` covers both, which is why it counts
 * pages rather than skips.
 *
 * Either way the hole is real, so it is disclosed — in aggregate only. Page numbers stay
 * internal like every other cursor value; what a reader needs is how much is missing and
 * roughly when.
 */
export function unreadablePagesWarning(
  pageCount: number,
  nearDates: readonly string[] = [],
): string {
  const pages = pageCount === 1 ? '1 results page' : `${pageCount} results pages`;
  const near = nearDates.length === 0 ? '' : ` near ${joinList(nearDates)}`;
  return (
    `Find My Car returned a server error for ${pages} that could not be read after repeated ` +
    `attempts, so up to ${pageCount * CPD_PAGE_SIZE} records${near} are missing from this collection.`
  );
}

export function partialCoverageWarning(sourceName: string): string {
  return `${sourceName}: the source-wide coverage run did not finish its requested scope, so loaded coverage is explicitly partial.`;
}

export function importingCoverageWarning(sourceName: string): string {
  return `${sourceName}: an import run is still in progress, so loaded coverage is incomplete and these counts will change.`;
}

/**
 * Tow dates a targeted re-read tried and has not verified. The listing reorders rows that
 * share a tow date between rebuilds (docs/SOURCES.md, 2026-09-25), so a date read across one
 * can come back short, and an unverified date is a possible hole like an unreadable page. Dates
 * only, as computed in meta.ts: never which run, page or per-date count.
 */
export function rereadDatesWarning(attempted: number, open: readonly string[]): string {
  const checked = attempted === 1 ? 'the 1 tow date' : `the ${attempted} tow dates`;
  const unverified =
    open.length === 1
      ? `1 has not been verified: ${open[0]}`
      : `${open.length} have not been verified: ${joinList(open)}`;
  const days = open.length === 1 ? 'that day' : 'those days';
  return (
    'Find My Car periodically reorders rows that share a tow date (observed roughly every 30 minutes in September 2026), ' +
    `so a date read across a reorder can miss records. Of ${checked} re-read to check for that, ${unverified}. ` +
    `Records dated on ${days} may be missing from this collection.`
  );
}

/**
 * `last_seen_at` moves only when a pass upserts the row (ingestion/db.py), so freshness reports
 * what was read last. After the 2026-09-28 re-reads every recent Find My Car row was one of the
 * dates they read (coverage audit, 2026-09-29), so the sentence says how to read the split.
 */
export function staleObservationWarning(sourceName: string, staleCount: number): string {
  return (
    `${sourceName}: ${staleCount} retained record(s) have observations older than the configured freshness window and are labelled stale, not current. ` +
    'A record is observed again only when a collection pass reads it, and a pass over particular record types or dates refreshes only those records, ' +
    'so which records count as recent follows what was read most recently, not which vehicles are still listed or held.'
  );
}

/**
 * The official crime feed's lag, split into what the publisher says and what this copy holds.
 * The old fixed sentence stated the publisher's cadence as this copy's, while this copy stops
 * wherever it was last loaded (coverage audit, 2026-09-29). The cadence is the publisher's own
 * description (docs/SOURCES.md) and is attributed; the bound and the load date are read from
 * the database. A source with no freshness window never counts a stale row, so a zero there
 * must not pass for currency.
 */
export function crimeLagWarning(
  loadedTo: string | null,
  lastLoadedOn: string | null,
  freshnessTtlSeconds: number | null,
): string {
  const parts = [
    'Official crime reports are preliminary and can still change; the publisher describes the dataset as refreshed daily with the most recent seven days withheld.',
  ];
  if (loadedTo !== null) {
    const load = lastLoadedOn === null ? '' : `, from a load that finished on ${lastLoadedOn} (UTC)`;
    parts.push(`This copy holds reports dated through ${loadedTo}${load}; later reports are not in it until it is loaded again.`);
  }
  if (freshnessTtlSeconds === null) {
    parts.push('Crime rows have no freshness window, so a stale count of zero does not mean this copy is current.');
  }
  return parts.join(' ');
}
