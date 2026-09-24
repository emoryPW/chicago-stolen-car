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
  // Only emitted while a Find My Car run is still importing. The ordering claim describes the
  // blank historical traversal, which sorts by tow date ascending; revisit this wording if a
  // descending or recency-first backfill is ever added.
  cpdBackfillInProgress:
    'The Find My Car historical backfill is still loading and collects oldest records first, so recent tows are underrepresented and record-type counts are provisional until it finishes.',
  approximateGeography:
    'Mapped positions are block-level: official block coordinates or a locally derived block centroid. They are not precise addresses and never impound locations.',
} as const;

export function partialCoverageWarning(sourceName: string): string {
  return `${sourceName}: the last import run did not finish its requested scope, so loaded coverage is explicitly partial.`;
}

export function importingCoverageWarning(sourceName: string): string {
  return `${sourceName}: an import run is still in progress, so loaded coverage is incomplete and these counts will change.`;
}

export function staleObservationWarning(sourceName: string, staleCount: number): string {
  return `${sourceName}: ${staleCount} retained record(s) have observations older than the configured freshness window and are labelled stale, not current.`;
}
