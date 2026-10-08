/** Pure geometry helpers for the monthly column chart. */

import { formatMonthLabel, formatMonthShort } from './format';

/** Round numbers for the value axis: 0, then clean 1/2/5 × 10ⁿ steps up past the max. */
export function niceTicks(max: number, targetCount = 4): number[] {
  if (!Number.isFinite(max) || max <= 0) return [0];
  const rawStep = max / Math.max(1, targetCount);
  const magnitude = 10 ** Math.floor(Math.log10(rawStep));
  const candidates = [1, 2, 2.5, 5, 10].map((factor) => factor * magnitude);
  const niceStep = candidates.find((candidate) => candidate >= rawStep) ?? candidates[candidates.length - 1];
  if (!(niceStep > 0)) return [0];
  const ticks: number[] = [];
  for (let value = 0; ; value += niceStep) {
    ticks.push(Math.round(value * 1e6) / 1e6);
    if (value >= max || ticks.length > 24) break;
  }
  return ticks;
}

/**
 * Column path: 4px rounded cap at the data end, square at the baseline
 * (dataviz `marks-and-anatomy.md`). Degenerate heights fall back to a flat sliver so a
 * nonzero value is never invisible.
 */
export function roundedTopBarPath(x: number, y: number, width: number, height: number, radius = 4): string {
  const w = Math.max(0, round(width));
  const h = Math.max(0, round(height));
  const left = round(x);
  const top = round(y);
  if (w === 0 || h === 0) return '';
  const r = Math.max(0, Math.min(radius, w / 2, h));
  const bottom = round(top + h);
  const right = round(left + w);
  if (r === 0) return `M${left} ${top}H${right}V${bottom}H${left}Z`;
  return (
    `M${left} ${bottom}` +
    `V${round(top + r)}` +
    `A${r} ${r} 0 0 1 ${round(left + r)} ${top}` +
    `H${round(right - r)}` +
    `A${r} ${r} 0 0 1 ${right} ${round(top + r)}` +
    `V${bottom}Z`
  );
}

export interface ColumnLayout {
  /** Left edge of the band (hit target). */
  bandX: number;
  bandWidth: number;
  /** Left edge of the painted column. */
  x: number;
  width: number;
}

/**
 * Bands are the hit targets; the painted column is capped at 24px thick and keeps a
 * 2px surface gap from its neighbours.
 */
export function columnLayout(
  index: number,
  count: number,
  innerWidth: number,
  maxThickness = 24,
  gap = 2,
): ColumnLayout {
  const safeCount = Math.max(1, count);
  const bandWidth = innerWidth / safeCount;
  const bandX = index * bandWidth;
  const width = Math.max(1, Math.min(maxThickness, bandWidth - gap));
  return { bandX, bandWidth, x: bandX + (bandWidth - width) / 2, width };
}

/**
 * `labels` evenly spaced positions across a series, always including both ends.
 * Even spacing (rather than a fixed step plus an appended final index) is what keeps
 * the last label from crowding its neighbour on a long series.
 */
export function evenIndexes(count: number, labels: number): number[] {
  if (count <= 0) return [];
  const wanted = Math.max(1, Math.min(Math.floor(labels), count));
  if (wanted === 1) return [0];
  if (wanted >= count) return Array.from({ length: count }, (_, i) => i);
  const out: number[] = [];
  for (let step = 0; step < wanted; step += 1) {
    const index = Math.round((step * (count - 1)) / (wanted - 1));
    if (out.length === 0 || out[out.length - 1] !== index) out.push(index);
  }
  return out;
}

/** Approximate rendered width of an axis label at the 11px tick size. */
export const MONTH_TICK_WIDTH = { withYear: 74, monthOnly: 46 };

export interface MonthTick {
  /** Position in the monthly series. */
  index: number;
  label: string;
  /** Edge ticks are pinned inside the plot so a long label is never clipped. */
  anchor: 'start' | 'middle' | 'end';
}

/**
 * Which month labels to draw, and what they should say.
 *
 * A 25-year series only has room for a handful of labels, and bare month names
 * ("Aug", "Mar", "Oct") say nothing about which of the 25 years they belong to — so
 * as soon as the range spans more than one year **every** visible tick carries its
 * year, and the label budget shrinks accordingly. Labels are also thinned by real
 * spacing, not just by count, so the retained range-end tick cannot collide with its
 * neighbour.
 */
export function monthTickPlan(months: readonly string[], innerWidth: number): MonthTick[] {
  const count = months.length;
  if (count === 0) return [];

  const multiYear = new Set(months.map((month) => month.slice(0, 4))).size > 1;
  const labelWidth = multiYear ? MONTH_TICK_WIDTH.withYear : MONTH_TICK_WIDTH.monthOnly;
  const width = Number.isFinite(innerWidth) && innerWidth > 0 ? innerWidth : labelWidth;
  const bandWidth = width / count;
  const anchorOf = (index: number): MonthTick['anchor'] =>
    index === 0 ? 'start' : index === count - 1 ? 'end' : 'middle';

  /** Horizontal span a label would occupy, with the edge labels pinned inside. */
  const spanOf = (index: number): [number, number] => {
    const anchor = anchorOf(index);
    if (anchor === 'start') return [0, labelWidth];
    if (anchor === 'end') return [width - labelWidth, width];
    const center = (index + 0.5) * bandWidth;
    return [center - labelWidth / 2, center + labelWidth / 2];
  };

  const candidates = evenIndexes(count, Math.max(2, Math.floor(width / labelWidth)));
  const last = candidates[candidates.length - 1];
  const picked: number[] = [];
  const spans: [number, number][] = [];

  for (const index of candidates) {
    const span = spanOf(index);
    if (spans.length === 0 || span[0] >= spans[spans.length - 1][1]) {
      picked.push(index);
      spans.push(span);
      continue;
    }
    if (index !== last) continue;
    // The end of the range outranks the labels it would collide with, but the start
    // of the range is never dropped.
    while (picked.length > 1 && span[0] < spans[spans.length - 1][1]) {
      picked.pop();
      spans.pop();
    }
    if (span[0] >= spans[spans.length - 1][1]) {
      picked.push(index);
      spans.push(span);
    }
  }

  return picked.map((index, position) => ({
    index,
    label:
      multiYear || position === 0 ? formatMonthLabel(months[index]) : formatMonthShort(months[index]),
    anchor: anchorOf(index),
  }));
}

/** Approximate rendered width of the frontier marker's label at the 11px tick size. */
export const FRONTIER_LABEL_WIDTH = 116;

/**
 * Which side of the frontier rule its label can sit on, or null when neither side has
 * room. The collected side is preferred, so the label reads as the end of what is
 * loaded rather than as a caption for the shaded gap; on a narrow chart the label is
 * dropped entirely and the sentence below the chart carries the date instead.
 */
export function frontierLabelSide(
  x: number,
  innerWidth: number,
  labelWidth = FRONTIER_LABEL_WIDTH,
  gap = 6,
): 'left' | 'right' | null {
  if (!Number.isFinite(x) || !Number.isFinite(innerWidth)) return null;
  if (x >= labelWidth + gap) return 'left';
  if (innerWidth - x >= labelWidth + gap) return 'right';
  return null;
}

/**
 * Clamp a selected month index after the monthly series changes.
 * Returns null when the series is empty or no month was active.
 */
export function clampMonthIndex(index: number | null, count: number): number | null {
  if (count <= 0 || index === null || !Number.isFinite(index)) return null;
  return Math.max(0, Math.min(count - 1, Math.trunc(index)));
}

/**
 * Next month index for a keyboard navigation key on the single-entry monthly chart,
 * or null when `key` is not a chart navigation key.
 */
export function stepMonthIndex(current: number | null, key: string, count: number): number | null {
  if (count <= 0) return null;
  const clamped = clampMonthIndex(current, count);
  if (key === 'Home') return 0;
  if (key === 'End') return count - 1;
  if (key === 'ArrowLeft') {
    const base = clamped ?? count - 1;
    return Math.max(0, base - 1);
  }
  if (key === 'ArrowRight') {
    const base = clamped ?? 0;
    return Math.min(count - 1, base + 1);
  }
  return null;
}

function round(value: number): number {
  return Math.round(value * 100) / 100;
}
