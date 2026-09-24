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
  crimeLag:
    'Official crime reports exclude the most recent seven days and are preliminary; recent weeks are undercounted.',
  cpdOffsetPagination:
    'Find My Car uses offset pagination over changing operational results. Even a completed traversal is not a consistent snapshot or a complete historical archive.',
  cpdUndated:
    'Many Find My Car stolen-vehicle rows have no tow date. Undated records are excluded whenever a date filter is applied.',
  cpdStatusUnknown:
    'Find My Car observations describe when a record was last seen in search results, not whether a vehicle is currently missing or held.',
  // Fallback wording for an oldest-first backfill whose cursor carries no usable frontier
  // date: every run resumed from a legacy `{"committed_page": N}` cursor starts out this way.
  // Emitted only while that backfill is unfinished; see cpdBackfillWarning.
  cpdBackfillInProgress:
    'The Find My Car historical backfill is still loading and collects oldest records first, so recent tows are underrepresented and record-type counts are provisional until it finishes.',
  approximateGeography:
    'Mapped positions are block-level: official block coordinates or a locally derived block centroid. They are not precise addresses and never impound locations.',
} as const;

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
 */
export function cpdBackfillWarning(
  frontierDate: string | null,
  coveredTypes: readonly string[] = [],
): string {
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

export function staleObservationWarning(sourceName: string, staleCount: number): string {
  return `${sourceName}: ${staleCount} retained record(s) have observations older than the configured freshness window and are labelled stale, not current.`;
}
