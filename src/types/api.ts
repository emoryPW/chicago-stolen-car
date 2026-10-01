/**
 * Response shapes for the Chicago Vehicle Atlas API, transcribed from docs/API.md (contract v1).
 *
 * The contract is deliberately permissive in two places and the types follow it:
 *  - record type codes are arbitrary short strings, not a closed union;
 *  - several fields are nullable because "unknown" must stay unknown.
 */

export type ViewMode = 'analytics' | 'records';
export type MapMode = 'points' | 'heatmap';

/** `source` | `block-centroid` | `unmapped`, widened because the contract may add methods. */
export type LocationMethod = string;

/** `matched_crime_case` | `none`, widened for forward compatibility. */
export type OverlapState = string;

/** `recent_observation` | `stale` | `unknown` | `not_applicable`. */
export type Freshness = string;

export type SourceStatus =
  | 'not_imported'
  | 'importing'
  | 'partial'
  | 'ready'
  | 'failed'
  | 'unavailable';

export type RunStatus = 'running' | 'partial' | 'complete' | 'failed' | 'unavailable';

export interface Counting {
  view: ViewMode;
  unit: string;
  suppressed: number;
}

export interface DateBounds {
  from: string | null;
  to: string | null;
}

export interface MetaType {
  code: string;
  label: string;
  description: string | null;
  confidence: string | null;
  count: number;
}

export interface LatestRun {
  id: string;
  status: RunStatus;
  startedAt: string | null;
  finishedAt: string | null;
  requestedDateRange: DateBounds | null;
  pageBudget: number | null;
  pagesCommitted: number | null;
  rowsSeen: number | null;
  reason: string | null;
  /** `broad` searched every record type, `typed` one. Absent from an API older than this field. */
  scope?: 'broad' | 'typed';
  /** The typed run's code when it is a safe short code; null for a broad run. */
  recordType?: string | null;
  order?: 'oldest_first' | 'newest_first' | null;
}

/**
 * How far a source's historical backfill has got, derived server-side from that
 * source's **coverage run** (its latest broad-scope run) — never from a narrow
 * single-type pass, so a finished TOW-only run cannot make the traversal look done.
 *
 * `frontierDate` is the oldest-first traversal's front: a Chicago-local calendar
 * date, already validated server-side, and the only thing the private run cursor
 * ever exposes. `coveredTypes` are record types a separate scoped pass has read across
 * every date, so they are *not* underrepresented behind the front. That is date coverage,
 * not proven completeness: the pass shares the offset-pagination caveat.
 *
 * `stage` is `undated` once the traversal has passed the source's last dated record; every
 * dated claim downstream is keyed on it. Absent from an API older than this field, which reads
 * as the old behaviour.
 */
export interface SourceBackfill {
  inProgress: boolean;
  order: 'oldest_first' | 'newest_first' | null;
  frontierDate: string | null;
  stage?: 'dated' | 'undated' | null;
  coveredTypes: string[];
}

export interface MetaSource {
  id: string;
  name: string;
  url: string | null;
  /** Derived from the coverage run, not from whichever run finished most recently. */
  status: SourceStatus;
  count: number;
  analyticsCount: number;
  lastUpdated: string | null;
  lastCompletedAt: string | null;
  loadedDateRange: DateBounds;
  undated: number;
  mapped: number;
  unmapped: number;
  coverage: string | null;
  freshnessTtlSeconds: number | null;
  staleCount: number;
  /** Latest run of **any** scope — not necessarily the run `status` describes. */
  latestRun: LatestRun | null;
  /** The run `status` describes: the coverage run. */
  coverageRun?: LatestRun | null;
  /** The run whose finish `lastCompletedAt` reports. */
  lastCompletedRun?: LatestRun | null;
  backfill: SourceBackfill;
}

export interface MetaResponse {
  total: number;
  dateRange: DateBounds;
  lastUpdated: string | null;
  counting: Counting;
  types: MetaType[];
  sources: MetaSource[];
  warnings: string[];
}

export interface TypeCount {
  code: string;
  count: number;
}

export interface MonthlyBucket {
  month: string;
  count: number;
}

export interface SummaryResponse {
  total: number;
  mapped: number;
  unmapped: number;
  undated: number;
  byType: TypeCount[];
  monthly: MonthlyBucket[];
  dateRange: DateBounds;
  counting: Counting;
  warnings: string[];
}

export interface AtlasEvent {
  id: string;
  recordType: string;
  occurredAt: string | null;
  block: string | null;
  latitude: number | null;
  longitude: number | null;
  locationMethod: LocationMethod;
  source: string;
  description: string | null;
  make: string | null;
  /** Vehicle model year — never the event year. */
  year: number | null;
  lastSeenAt: string | null;
  freshness: Freshness;
  overlap: OverlapState;
}

export interface EventsResponse {
  total: number;
  limit: number;
  offset: number;
  events: AtlasEvent[];
  counting: Counting;
  warnings: string[];
}

export interface MapPoint {
  id: string;
  latitude: number;
  longitude: number;
  recordType: string;
  block: string | null;
  occurredAt: string | null;
  source: string;
  locationMethod: LocationMethod;
  freshness: Freshness;
  overlap: OverlapState;
}

export interface MapCell {
  latitude: number;
  longitude: number;
  count: number;
}

export interface MapResponse {
  mode: MapMode;
  total: number;
  truncated: boolean;
  points: MapPoint[];
  cells: MapCell[];
  cellSize?: number;
  counting: Counting;
  warnings: string[];
}
