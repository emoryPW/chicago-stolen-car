/** A request to centre the map on one record or area (raised by the records or areas table). */
export interface FocusRequest {
  id: string;
  latitude: number;
  longitude: number;
  /** Remembered public coordinate for resolving across same-scope resolution changes. */
  anchorLat?: number;
  anchorLng?: number;
  /** Initial cell size at the time the area anchor was selected. */
  anchorCellSize?: number;
  /** Filter scope (`filterKey(filters)`) under which this focus was created. */
  scopeKey?: string;
  label: string;
  /** Optional area cell size in degrees when focusing an aggregate area. */
  cellSize?: number;
  /** Optional official administrative area ID when focusing an official polygon. */
  areaId?: string;
  /** Optional feature bbox [west, south, east, north] when focusing an official polygon. */
  areaBbox?: readonly [number, number, number, number];
  /** Changes on every request so repeated clicks on the same row still re-focus. */
  nonce: number;
}
