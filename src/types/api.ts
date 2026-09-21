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
}

export interface MetaSource {
  id: string;
  name: string;
  url: string | null;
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
  latestRun: LatestRun | null;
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
