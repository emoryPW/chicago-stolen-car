/**
 * Canonical DTOs and filter contracts for the Chicago Vehicle Atlas API,
 * transcribed from docs/API.md (contract v1 + additive 2026-10-09 exploration contract
 * + additive 2026-10-11 release contract) and docs/VISUALIZATION.md / docs/RELEASE.md.
 *
 * The contract is deliberately permissive where source vocabularies can grow:
 *  - record type codes are arbitrary safe short strings, not a closed union;
 *  - several fields are nullable because "unknown" must stay unknown;
 *  - no private identifiers, case keys, cursors or raw source payloads are represented here.
 */

export type ViewMode = 'analytics' | 'records';
export type View = ViewMode;

export type GeographyScheme = 'police' | 'community';
export type MapMode = 'points' | 'heatmap' | 'clusters' | 'districts';

/**
 * One official polygon group. Police id "31" is `name` "Source area 31" with original
 * `sourceLabel` "31ST": three source components merged, administrative meaning NOT
 * verified (never "Airport"). Render it as "31ST (source area)", separate from the 22
 * numbered districts (ids 1-12, 14-20, 22, 24, 25); 23 police groups in all.
 */
export interface GeographyFeature {
  id: string;
  name: string;
  sourceLabel: string;
  bbox: BoundingBox;
  geometry: { type: 'MultiPolygon'; coordinates: number[][][][] };
}

export interface GeographyResponse {
  scheme: GeographyScheme;
  version: string;
  /** Acquisition date of the vendored public snapshot; NOT a boundary revision date. */
  snapshotDate: string;
  /** Publisher geometry update (police 2013-02-13, community 2025-04-22). */
  geometryUpdatedAt: string;
  source: {
    name: string;
    url: string;
    dataUrl: string;
    attribution: string;
    note: string;
  };
  features: GeographyFeature[];
}

export interface AdministrativeAreaCount {
  id: string;
  name: string;
  count: number;
  byType: TypeCount[];
  bySource: SourceCount[];
}

export interface GeographyAccounting {
  scheme: GeographyScheme;
  version: string;
  assigned: number;
  outside: number;
  unmapped: number;
}

export type AnalysisTab = 'monthly' | 'composition' | 'weekday' | 'mapping';
export type AnalysisView = AnalysisTab;

export type KnownLocationMethod = 'source' | 'block-centroid' | 'unmapped';
export type LocationMethodFilter = KnownLocationMethod;
export const LOCATION_METHODS: readonly KnownLocationMethod[] = [
  'source',
  'block-centroid',
  'unmapped',
];

/** `source` | `block-centroid` | `unmapped`, widened because the contract may add methods. */
export type LocationMethod = KnownLocationMethod | (string & {});

export type KnownOverlapState = 'matched_crime_case' | 'none';
/** `matched_crime_case` | `none`, widened for forward compatibility. */
export type OverlapState = KnownOverlapState | (string & {});

export type KnownFreshness = 'recent_observation' | 'stale' | 'unknown' | 'not_applicable';
/** `recent_observation` | `stale` | `unknown` | `not_applicable`. */
export type Freshness = KnownFreshness | (string & {});

export type SourceStatus =
  | 'not_imported'
  | 'importing'
  | 'partial'
  | 'ready'
  | 'failed'
  | 'unavailable';

export type RunStatus = 'running' | 'partial' | 'complete' | 'failed' | 'unavailable';
export type RunScope = 'broad' | 'typed';
export type BackfillOrder = 'oldest_first' | 'newest_first';
export type BackfillStage = 'dated' | 'undated';
export type TypeConfidence = 'confirmed' | 'inferred' | 'unknown';

export type DatedFilter = 'all' | 'known' | 'unknown';
export type DatednessFilter = DatedFilter;
export type DatedMode = DatedFilter;
export const DATED_FILTERS: readonly DatedFilter[] = ['all', 'known', 'unknown'];

export const MAX_SOURCES_FILTER = 32;

/**
 * Bounding box tuple `[west, south, east, north]` representing an explicit,
 * frozen geographic selection over public approximate record coordinates.
 * Constraints: -180 <= west < east <= 180 and -90 <= south < north <= 90.
 */
export type BoundingBox = [west: number, south: number, east: number, north: number];
export type BBox = BoundingBox;
export type BoundingBoxTuple = BoundingBox;

export const BBOX_WEST_MIN = -180;
export const BBOX_EAST_MAX = 180;
export const BBOX_SOUTH_MIN = -90;
export const BBOX_NORTH_MAX = 90;

/**
 * Filter model shared by `/api/summary`, `/api/events`, `/api/map` and `/api/analysis`.
 *
 * Additive fields (`sources`, `locations`, `dated`, `bbox`, `weekdays`) are optional on `Filters` so legacy
 * callers and fixtures that construct `{ types, from, to, q, source, view }` continue to
 * typecheck, while `NormalizedFilters` makes every normalized dimension explicit.
 */
export interface Filters {
  /** null = all types, [] = explicitly none. */
  types: string[] | null;
  from: string | null;
  to: string | null;
  q: string | null;
  /** Legacy single-source filter (null = all sources). */
  source: string | null;
  /**
   * Registered-source ID list (`sources=`), maximum 32 members.
   * null or omitted = all sources; [] = explicitly none.
   */
  sources?: string[] | null;
  /**
   * Public geography provenance filter (`locations=source,block-centroid,unmapped`).
   * null or omitted = all location methods; [] = explicitly none.
   */
  locations?: KnownLocationMethod[] | null;
  /** Event-date presence filter (`dated=all|known|unknown`), default `'all'`. */
  dated?: DatedFilter;
  view: ViewMode;
  /**
   * Explicit geographic selection bounds `[west, south, east, north]`.
   * null or omitted = no geographic bounds.
   */
  bbox?: BoundingBox | readonly [west: number, south: number, east: number, north: number] | null;
  /**
   * Recorded calendar weekdays (1 = Monday through 7 = Sunday).
   * null or omitted = all weekdays (including unknown dates).
   * [] = explicitly none (no records).
   */
  weekdays?: readonly IsoWeekday[] | null;
  /** Official polygon membership: omitted/null = unrestricted, [] = explicitly none. */
  areas?: readonly string[] | null;
  areaScheme?: GeographyScheme;
}

/**
 * Fully normalized filter state produced by query parsing.
 *
 * `bbox` and `weekdays` remain optional at the type boundary until `parseFilters` in
 * `server/validate.ts` populates them unconditionally, keeping legacy fixtures and
 * pre-normalization callers valid across parallel implementation lanes.
 */
export interface NormalizedFilters extends Filters {
  types: string[] | null;
  from: string | null;
  to: string | null;
  q: string | null;
  source: string | null;
  sources: string[] | null;
  locations: KnownLocationMethod[] | null;
  dated: DatedFilter;
  view: ViewMode;
  bbox?: BoundingBox | null;
  weekdays?: IsoWeekday[] | null;
}

export type ApiFilters = NormalizedFilters;

export interface SourceFilterSelection {
  source?: string | null;
  sources?: readonly string[] | null;
}

export interface TypeFilterSelection extends SourceFilterSelection {
  types: readonly string[] | null;
}

export interface Paging {
  limit: number;
  offset: number;
}

export interface MapParams {
  mode: MapMode;
  cell: number;
  zoom: number;
  scheme?: GeographyScheme;
}

export type CountingUnit = 'source_records' | (string & {});

export interface Counting {
  view: ViewMode;
  unit: CountingUnit;
  suppressed: number;
}

export type CountingBlock = Counting;

export interface DateBounds {
  from: string | null;
  to: string | null;
}

export interface Totals {
  total: number;
  mapped: number;
  unmapped: number;
  undated: number;
}

export interface HealthResponse {
  ok: boolean;
}

export type ReadyCheckName = 'database' | 'schema' | 'client' | 'data';
export const READY_CHECK_NAMES: readonly ReadyCheckName[] = [
  'database',
  'schema',
  'client',
  'data',
];

export interface ReadyChecks {
  database: boolean;
  schema: boolean;
  client: boolean;
  data: boolean;
}

export type ReadinessChecks = ReadyChecks;

export interface ReadyResponse {
  ok: boolean;
  checks: ReadyChecks;
}

export type ReadinessResponse = ReadyResponse;

export interface ApiErrorResponse {
  error: string;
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
  scope?: RunScope;
  /** The typed run's code when it is a safe short code; null for a broad run. */
  recordType?: string | null;
  order?: BackfillOrder | null;
}

export interface PublicRun extends LatestRun {
  requestedDateRange: DateBounds;
  pagesCommitted: number;
  rowsSeen: number;
  scope: RunScope;
  recordType: string | null;
  order: BackfillOrder | null;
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
  order: BackfillOrder | null;
  frontierDate: string | null;
  stage?: BackfillStage | null;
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

export type SourceMeta = MetaSource;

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

export interface SourceCount {
  id: string;
  count: number;
}

export type SummarySourceCount = SourceCount;
export type SourceFacetCount = SourceCount;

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
  /**
   * Marginal source facet: applies every filter/view except source selection (`source`/`sources`)
   * and includes registered sources at zero. Neither marginal facet is selected composition.
   */
  bySource?: SourceCount[];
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

export type PublicEvent = AtlasEvent;

export interface EventsResponse {
  total: number;
  limit: number;
  offset: number;
  events: AtlasEvent[];
  counting: Counting;
  warnings: string[];
}

export const MAP_POINT_LIMIT = 3000;
export const MAP_CLUSTER_MAX_CELLS = 1200;
export const MAX_MAP_CLUSTERS = MAP_CLUSTER_MAX_CELLS;
export const MAP_ZOOM_MIN = 0;
export const MAP_ZOOM_MAX = 19;
export const MAP_DEFAULT_ZOOM = 11;
export const MAP_DEFAULT_CELL_SIZE = 0.005;
export const MAP_CELL_MIN = 0.002;
export const MAP_CELL_MAX = 0.05;
export const MAP_CLUSTER_RESOLUTION_LADDER: readonly number[] = [
  0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10,
];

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

export type MapClusterScope = 'all_matching_mapped_records';
export type MapScope = MapClusterScope;

export interface MapCluster {
  key: string;
  latitude: number;
  longitude: number;
  count: number;
  byType: TypeCount[];
  bySource: SourceCount[];
}

export type ClusterArea = MapCluster;
export type MapAreaCluster = MapCluster;

export interface MapResponse {
  mode: MapMode;
  total: number;
  truncated: boolean;
  points: MapPoint[];
  cells: MapCell[];
  clusters?: MapCluster[];
  areas?: AdministrativeAreaCount[];
  geography?: GeographyAccounting;
  cellSize?: number;
  requestedCellSize?: number;
  coarsened?: boolean;
  maxClusters?: number;
  scope?: MapClusterScope;
  counting: Counting;
  warnings: string[];
}

export interface MapPointsResponse extends MapResponse {
  mode: 'points';
  truncated: boolean;
  points: MapPoint[];
  cells: MapCell[];
}

export interface MapHeatmapResponse extends MapResponse {
  mode: 'heatmap';
  truncated: false;
  points: MapPoint[];
  cells: MapCell[];
  cellSize: number;
}

export interface MapClustersResponse extends MapResponse {
  mode: 'clusters';
  truncated: false;
  points: MapPoint[];
  cells: MapCell[];
  clusters: MapCluster[];
  cellSize: number;
  requestedCellSize: number;
  coarsened: boolean;
  maxClusters: number;
  scope: MapClusterScope;
}

export interface MapDistrictsResponse extends MapResponse {
  mode: 'districts';
  truncated: false;
  areas: AdministrativeAreaCount[];
  geography: GeographyAccounting;
}

export const ANALYSIS_MONTHLY_CAP_MONTHS = 600;
export const MAX_ANALYSIS_MONTHS = ANALYSIS_MONTHLY_CAP_MONTHS;

export type IsoWeekday = 1 | 2 | 3 | 4 | 5 | 6 | 7;
export type WeekdayNumber = IsoWeekday;
export type Weekday = IsoWeekday;
export type WeekdayFilter = IsoWeekday;
export const ISO_WEEKDAYS: readonly IsoWeekday[] = [1, 2, 3, 4, 5, 6, 7];
export const WEEKDAY_MIN = 1;
export const WEEKDAY_MAX = 7;

export type AnalysisScope = 'selected_records';

export interface AnalysisCompositionRow {
  source: string;
  recordType: string;
  count: number;
}

export type AnalysisCompositionEntry = AnalysisCompositionRow;
export type CompositionCount = AnalysisCompositionRow;
export type SourceTypeCount = AnalysisCompositionRow;

export interface AnalysisMappingRow {
  source: string;
  locationMethod: KnownLocationMethod;
  count: number;
}

export type AnalysisMappingEntry = AnalysisMappingRow;
export type MappingCount = AnalysisMappingRow;
export type SourceLocationMethodCount = AnalysisMappingRow;

export interface AnalysisSourceCount {
  source: string;
  count: number;
}

export type SourceSeriesCount = AnalysisSourceCount;
export type AnalysisBucketSourceCount = AnalysisSourceCount;

export interface AnalysisMonthlyBucket {
  month: string;
  counts: AnalysisSourceCount[];
}

export interface AnalysisMonthly {
  from: string | null;
  to: string | null;
  capMonths: number;
  included: number;
  excludedUndated: number;
  excludedOutsideRange: number;
  buckets: AnalysisMonthlyBucket[];
}

export type AnalysisMonthlySeries = AnalysisMonthly;

export interface AnalysisWeekdayBucket {
  /** 1 = Monday through 7 = Sunday, derived from recorded calendar date. */
  weekday: number;
  counts: AnalysisSourceCount[];
}

export interface AnalysisWeekday {
  included: number;
  excludedUndated: number;
  buckets: AnalysisWeekdayBucket[];
}

export type AnalysisWeekdaySeries = AnalysisWeekday;

export interface AnalysisResponse {
  scope: AnalysisScope;
  total: number;
  mapped: number;
  unmapped: number;
  dated: number;
  undated: number;
  dateRange: DateBounds;
  composition: AnalysisCompositionRow[];
  mapping: AnalysisMappingRow[];
  monthly: AnalysisMonthly;
  weekday: AnalysisWeekday;
  counting: Counting;
  warnings: string[];
}
