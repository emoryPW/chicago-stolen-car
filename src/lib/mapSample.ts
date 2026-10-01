/**
 * The points layer in words: how much of the selection the markers are, and what one marker
 * holds. Every figure comes from the map response itself (`truncated`, `total` and the points),
 * and none restates how the server picks its sample, so the wording cannot drift from the rule.
 *
 * Above its point cap the API returns a sample of the matching rows, not all of them
 * (docs/API.md § GET /api/map). The footnote used to say only "server point cap", which hid
 * which part of the selection the markers were.
 */

import type { MapPoint, MapResponse } from '../types/api';
import { formatCount, formatDateRange, formatEventDate } from './format';
import type { PositionGroup } from './geo';
import { locationMethodLabel } from './geo';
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
  catalog: TypeCatalogEntry[],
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
