/**
 * Map modes in words:
 *  - Areas (`mode=clusters`): full-population area aggregates with exact type/source composition
 *    and explicit coarsening disclosures;
 *  - Points (`mode=points`): legacy 3,000-row sample with explicit sample/date-span disclosures;
 *  - Count grid (`mode=heatmap`): full-population grid cells.
 */

import type { MapCluster, MapPoint, MapResponse } from '../types/api';
import { formatCount, formatDateRange, formatEventDate } from './format';
import type { PositionGroup } from './geo';
import { describeCellSize, locationMethodLabel } from './geo';
import { sourceName } from './sources';
import type { TypeCatalogEntry } from './typeCatalog';
import { typeLabel } from './typeCatalog';

export interface DateSpan {
  /** Earliest and latest `YYYY-MM-DD` among dated points; both null when none is dated. */
  from: string | null;
  to: string | null;
  undated: number;
}

export function pointDateSpan(points: readonly Pick<MapPoint, 'occurredAt'>[]): DateSpan {
  let from: string | null = null;
  let to: string | null = null;
  let undated = 0;
  for (const point of points) {
    const date = point.occurredAt ? point.occurredAt.slice(0, 10) : null;
    if (!date) {
      undated += 1;
      continue;
    }
    if (from === null || date < from) from = date;
    if (to === null || date > to) to = date;
  }
  return { from, to, undated };
}

function spanText(span: DateSpan): string {
  if (!span.from || !span.to) return 'Date unknown';
  return span.from === span.to ? formatEventDate(span.from) : formatDateRange(span.from, span.to);
}

/** The points-mode footnote. `markerCount` is how many markers the points became. */
export function describePointSample(data: MapResponse | null, markerCount: number): string {
  const points = data?.mode === 'points' ? data.points : [];
  const shown = points.length;
  const sampled = Boolean(data?.truncated) && shown > 0;
  const parts: string[] = [];

  if (sampled && data) {
    const span = pointDateSpan(points);
    const undated =
      span.undated > 0
        ? `; ${formatCount(span.undated)} ${span.undated === 1 ? 'has' : 'have'} no event date`
        : '';
    parts.push(
      `Showing ${formatCount(shown)} of ${formatCount(data.total)} mapped matching records, about 1 in ${formatCount(
        Math.max(1, Math.round(data.total / shown)),
      )}. The server returns a sample of them, not every record, so a position can hold more records than are drawn.`,
      span.from === null
        ? 'None of the drawn records has an event date.'
        : `The drawn records are dated ${spanText(span)}${undated}.`,
    );
  } else {
    parts.push(`Showing all ${formatCount(shown)} mapped matching records.`);
  }

  if (markerCount > 0 && markerCount < shown) {
    parts.push(
      `They sit on ${formatCount(markerCount)} distinct positions: records at one position share a marker, drawn larger the more it holds, and its popup lists them by type.`,
    );
  }
  if (new Set(points.map((point) => point.source)).size > 1) {
    parts.push(
      'The drawn records come from different sources, which are not equivalent populations, so the colour mix is not a ratio of thefts to tows.',
    );
  }
  if (sampled) {
    parts.push(
      'A record chosen in the table is ringed on the map even when the sample does not draw it. Switch to the heatmap to count every mapped record.',
    );
  }
  return parts.join(' ');
}

/** True when one position holds more than one record type, which no single colour can show. */
export function isMixedGroup(points: readonly Pick<MapPoint, 'recordType'>[]): boolean {
  return new Set(points.map((point) => point.recordType)).size > 1;
}

/** True when some drawn marker sits at exactly this coordinate. */
export function positionIsDrawn(
  groups: readonly Pick<PositionGroup<MapPoint>, 'latitude' | 'longitude'>[],
  latitude: number,
  longitude: number,
): boolean {
  return groups.some((group) => group.latitude === latitude && group.longitude === longitude);
}

/** A sampled map holds only some of a position's records, and the title must not say all. */
export function groupPopupTitle(count: number, truncated: boolean): string {
  return truncated
    ? `${formatCount(count)} sampled records at this position`
    : `${formatCount(count)} records at this position`;
}

function distinct(values: readonly string[]): string[] {
  return Array.from(new Set(values));
}

/** Popup rows for a marker holding several records: types most first, then what they share. */
export function groupPopupRows(
  points: readonly MapPoint[],
  catalog: readonly TypeCatalogEntry[],
  sourceNames: Record<string, string>,
): [string, string][] {
  const byType = new Map<string, number>();
  for (const point of points) byType.set(point.recordType, (byType.get(point.recordType) ?? 0) + 1);
  const rows: [string, string][] = Array.from(byType.entries())
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([code, count]) => [`${typeLabel(code, catalog)} (${code})`, formatCount(count)]);

  const span = pointDateSpan(points);
  rows.push(['Event dates', spanText(span)]);
  if (span.undated > 0 && span.from !== null) rows.push(['No event date', formatCount(span.undated)]);

  const blocks = distinct(points.flatMap((point) => (point.block === null ? [] : [point.block])));
  rows.push([
    'Block',
    blocks.length === 0
      ? 'Not published'
      : blocks.length === 1
        ? blocks[0]
        : `${blocks[0]} and ${blocks.length - 1} more`,
  ]);
  rows.push(['Source', distinct(points.map((point) => sourceName(point.source, sourceNames))).join('; ')]);
  rows.push([
    'Location',
    distinct(points.map((point) => locationMethodLabel(point.locationMethod))).join('; '),
  ]);
  return rows;
}

/**
 * Single record-type code when an area cluster holds only one type (`count > 0`),
 * or null when the area mixes multiple record types.
 */
export function clusterPrimaryType(cluster: Pick<MapCluster, 'byType'>): string | null {
  const nonZero = cluster.byType.filter((entry) => entry.count > 0);
  if (nonZero.length === 1) return nonZero[0].code;
  return null;
}

export function clusterPopupTitle(count: number): string {
  return `${formatCount(count)} mapped ${count === 1 ? 'record' : 'records'} in this area`;
}

export function formatAreaShare(count: number, total: number): string {
  if (!Number.isFinite(total) || total <= 0) return 'Not applicable';
  if (count <= 0) return '0.0%';
  if (count >= total) return '100.0%';
  const pct = (count / total) * 100;
  return pct < 0.05 ? '<0.1%' : `${pct.toFixed(1)}%`;
}

export function clusterPopupRows(
  cluster: MapCluster,
  cellSize: number,
  requestedCellSize: number | undefined,
  coarsened: boolean | undefined,
  catalog: readonly TypeCatalogEntry[],
  sourceNames: Record<string, string>,
): [string, string][] {
  const rows: [string, string][] = [];
  const sortedTypes = [...cluster.byType]
    .filter((entry) => entry.count > 0)
    .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code));

  for (const entry of sortedTypes) {
    rows.push([
      `${typeLabel(entry.code, catalog)} (${entry.code})`,
      `${formatCount(entry.count)} (${formatAreaShare(entry.count, cluster.count)})`,
    ]);
  }

  const sortedSources = [...cluster.bySource]
    .filter((entry) => entry.count > 0)
    .sort((a, b) => b.count - a.count || a.id.localeCompare(b.id));

  for (const entry of sortedSources) {
    rows.push([
      `Source: ${sourceName(entry.id, sourceNames)}`,
      `${formatCount(entry.count)} (${formatAreaShare(entry.count, cluster.count)})`,
    ]);
  }

  rows.push(['Area centre', `${cluster.latitude.toFixed(4)}, ${cluster.longitude.toFixed(4)}`]);
  const resolutionText =
    coarsened && requestedCellSize !== undefined && requestedCellSize !== cellSize
      ? `${cellSize}° (coarsened from ${requestedCellSize}°)`
      : `${cellSize}°`;
  rows.push(['Area grid size', resolutionText]);
  return rows;
}

/**
 * Footnote and resolution disclosure for the Areas (`mode=clusters`) map.
 */
export function describeClusterMap(data: MapResponse | null, maxRadius = 28): string {
  if (!data || data.mode !== 'clusters') {
    return 'Showing all 0 mapped matching records across 0 aggregate areas.';
  }
  const clusters = data.clusters ?? [];
  const cellSize = data.cellSize ?? 0.01;
  const requested = data.requestedCellSize ?? cellSize;
  const maxClusters = data.maxClusters ?? 1200;
  const parts: string[] = [
    `${formatCount(clusters.length)} aggregate ${
      clusters.length === 1 ? 'area' : 'areas'
    } covering all ${formatCount(data.total)} mapped matching records (never a 3,000-record sample).`,
    `${describeCellSize(cellSize)}.`,
  ];

  if (data.coarsened && cellSize !== requested) {
    parts.push(
      `Resolution coarsened from ${requested}° to ${cellSize}° so the full mapped selection fits within ${formatCount(
        maxClusters,
      )} areas without dropping any records; zooming in alone will not produce finer areas while the selected population requires coarsening.`,
    );
  }

  parts.push(
    `Visible circle area encodes record count (radius = ${maxRadius} × √(count / max)); hit targets and halos are sized separately. Panning the map never changes the active filter scope.`,
  );

  return parts.join(' ');
}
