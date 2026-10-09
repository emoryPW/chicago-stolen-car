/** A request to centre the map on one record or area (raised by the records or areas table). */
export interface FocusRequest {
  id: string;
  latitude: number;
  longitude: number;
  label: string;
  /** Optional area cell size in degrees when focusing an aggregate area. */
  cellSize?: number;
  /** Changes on every request so repeated clicks on the same row still re-focus. */
  nonce: number;
}
