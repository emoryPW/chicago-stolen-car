/** A request to centre the map on one record (raised by the records table). */
export interface FocusRequest {
  id: string;
  latitude: number;
  longitude: number;
  label: string;
  /** Changes on every request so repeated clicks on the same row still re-focus. */
  nonce: number;
}
