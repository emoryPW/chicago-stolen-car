/**
 * Palette values come from the dataviz skill's reference instance
 * (`references/palette.md`) — categorical slots 1–3 and the single-hue blue
 * sequential ramp, unmodified. Nothing here is eyeballed.
 *
 *   slot 1 blue   #2a78d6 light / #3987e5 dark
 *   slot 2 orange #eb6834 light / #d95926 dark
 *   slot 3 aqua   #1baf7a light / #199e70 dark
 *
 * Only three categorical slots are used. Map points are an all-pairs chart form, and
 * the documented default validates all-pairs with exactly its first three slots; every
 * further record type folds into the neutral "Other" step. Colour never carries meaning
 * alone: every marker, legend row, chart column and table cell also states the code.
 */

export interface TypeStyle {
  code: string;
  light: string;
  dark: string;
  /** One of the three colour-carrying categories. */
  primary: boolean;
}

/** Mode-invariant neutral for every non-primary / unknown code. */
const OTHER_LIGHT = '#898781';
const OTHER_DARK = '#898781';

const PRIMARY_STYLES: Record<string, { light: string; dark: string }> = {
  TOW: { light: '#2a78d6', dark: '#3987e5' },
  STLVEH: { light: '#eb6834', dark: '#d95926' },
  PVTTOW: { light: '#1baf7a', dark: '#199e70' },
};

export const PRIMARY_TYPE_CODES = Object.keys(PRIMARY_STYLES);

export function typeStyle(code: string): TypeStyle {
  const primary = PRIMARY_STYLES[code];
  if (primary) return { code, light: primary.light, dark: primary.dark, primary: true };
  return { code, light: OTHER_LIGHT, dark: OTHER_DARK, primary: false };
}

export function typeColor(code: string, theme: 'light' | 'dark'): string {
  const style = typeStyle(code);
  return theme === 'dark' ? style.dark : style.light;
}

/** Single-hue blue sequential ramp, steps 100 → 700 (palette.md § Sequential hue). */
export const BLUE_RAMP = [
  '#cde2fb',
  '#9ec5f4',
  '#6da7ec',
  '#3987e5',
  '#256abf',
  '#184f95',
  '#0d366b',
] as const;

/**
 * n evenly spaced steps of the one blue ramp. On a dark basemap the ramp is flipped so
 * "more" still reads as the step furthest from the surface (palette.md: a sequential
 * ramp flips its anchor in dark).
 */
export function heatRamp(steps: number, theme: 'light' | 'dark'): string[] {
  const count = Math.max(1, Math.min(steps, BLUE_RAMP.length));
  const out: string[] = [];
  for (let i = 0; i < count; i += 1) {
    const position = count === 1 ? BLUE_RAMP.length - 1 : (i * (BLUE_RAMP.length - 1)) / (count - 1);
    out.push(BLUE_RAMP[Math.round(position)]);
  }
  return theme === 'dark' ? [...out].reverse() : out;
}

/**
 * Inclusive upper bounds for the density buckets, square-scaled so the common low
 * counts still separate. The last bound is always the observed maximum, and bounds are
 * strictly increasing, so a small maximum simply yields fewer buckets.
 */
export function heatBuckets(max: number, steps = 6): number[] {
  if (!Number.isFinite(max) || max < 1) return [];
  const ceiling = Math.floor(max);
  const out: number[] = [];
  for (let i = 1; i <= steps; i += 1) {
    const raw = Math.ceil(ceiling * (i / steps) ** 2);
    const value = Math.max(1, Math.min(ceiling, raw));
    if (!out.includes(value)) out.push(value);
  }
  if (out[out.length - 1] !== ceiling) out.push(ceiling);
  return out;
}

/** Index of the bucket a count falls in; counts above the last bound clamp to it. */
export function heatBucketIndex(count: number, buckets: readonly number[]): number {
  if (buckets.length === 0) return 0;
  for (let i = 0; i < buckets.length; i += 1) {
    if (count <= buckets[i]) return i;
  }
  return buckets.length - 1;
}

export interface HeatLegendStop {
  color: string;
  from: number;
  to: number;
  label: string;
}

export function heatLegend(max: number, theme: 'light' | 'dark', steps = 6): HeatLegendStop[] {
  const buckets = heatBuckets(max, steps);
  if (buckets.length === 0) return [];
  const colors = heatRamp(buckets.length, theme);
  return buckets.map((upper, index) => {
    const lower = index === 0 ? 1 : buckets[index - 1] + 1;
    return {
      color: colors[index],
      from: lower,
      to: upper,
      label: lower === upper ? String(lower) : `${lower}–${upper}`,
    };
  });
}

export type ColorScaleMode = 'log' | 'percentile';

function parseHexRgb(hex: string): [number, number, number] {
  const clean = hex.replace('#', '');
  const r = Number.parseInt(clean.slice(0, 2), 16);
  const g = Number.parseInt(clean.slice(2, 4), 16);
  const b = Number.parseInt(clean.slice(4, 6), 16);
  return [r, g, b];
}

function formatHexRgb(r: number, g: number, b: number): string {
  const clamp = (v: number) => Math.max(0, Math.min(255, Math.round(v)));
  return `#${clamp(r).toString(16).padStart(2, '0')}${clamp(g).toString(16).padStart(2, '0')}${clamp(b).toString(16).padStart(2, '0')}`;
}

/**
 * Relative luminance of a hex color in [0, 1] per WCAG 2.1, used to verify monotone ramps.
 */
export function hexRelativeLuminance(hex: string): number {
  const [r, g, b] = parseHexRgb(hex).map((c) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/**
 * Continuous single-hue blue interpolation over `t` in [0, 1].
 * Light mode interpolates light -> dark (`#cde2fb` -> `#0d366b`).
 * Dark mode flips the ramp (`#0d366b` -> `#cde2fb`) so higher values stand furthest from the dark surface.
 */
export function interpolateBlueRamp(t: number, theme: 'light' | 'dark'): string {
  const clamped = Number.isFinite(t) ? Math.max(0, Math.min(1, t)) : 0;
  const stops = theme === 'dark' ? [...BLUE_RAMP].reverse() : [...BLUE_RAMP];
  const maxIndex = stops.length - 1;
  const scaled = clamped * maxIndex;
  const lowerIdx = Math.min(maxIndex, Math.floor(scaled));
  const upperIdx = Math.min(maxIndex, lowerIdx + 1);
  const frac = scaled - lowerIdx;

  const [r1, g1, b1] = parseHexRgb(stops[lowerIdx]);
  const [r2, g2, b2] = parseHexRgb(stops[upperIdx]);

  return formatHexRgb(
    r1 + (r2 - r1) * frac,
    g1 + (g2 - g1) * frac,
    b1 + (b2 - b1) * frac,
  );
}

/**
 * Distinct empty fill for zero-count administrative areas (never mapped onto the positive ramp).
 */
export function zeroAreaFill(theme: 'light' | 'dark'): string {
  return theme === 'dark' ? '#1e2631' : '#f1f3f6';
}

/**
 * Logarithmic count normalization: `log1p(count) / log1p(max)` with an empty guard.
 */
export function log1pNormalized(count: number, maxCount: number): number {
  if (!Number.isFinite(count) || !Number.isFinite(maxCount) || count <= 0 || maxCount <= 0) {
    return 0;
  }
  const denom = Math.log1p(maxCount);
  if (denom <= 0) return 0;
  return Math.max(0, Math.min(1, Math.log1p(count) / denom));
}

/**
 * Empirical mid-rank percentile among positive counts in [0, 1].
 * Ties receive identical mid-ranks; denominator is `n - 1`; singleton or all-equal domains map to 0.5.
 * Zero or non-positive counts return 0 (and are styled separately as empty).
 */
export function empiricalMidRankPercentile(
  count: number,
  positiveCounts: readonly number[],
): number {
  if (!Number.isFinite(count) || count <= 0) return 0;
  const positives = positiveCounts.filter((v) => Number.isFinite(v) && v > 0);
  if (positives.length === 0) return 0;
  if (positives.length === 1) return 0.5;

  let minVal = positives[0];
  let maxVal = positives[0];
  let less = 0;
  let equal = 0;

  for (const val of positives) {
    if (val < minVal) minVal = val;
    if (val > maxVal) maxVal = val;
    if (val < count) less += 1;
    else if (val === count) equal += 1;
  }

  if (minVal === maxVal) return 0.5;
  if (equal === 0) {
    if (count <= minVal) return 0;
    if (count >= maxVal) return 1;
    return Math.max(0, Math.min(1, less / (positives.length - 1)));
  }

  const midRank = less + (equal - 1) / 2;
  return Math.max(0, Math.min(1, midRank / (positives.length - 1)));
}

/**
 * Logarithmic normalization anchored at the smallest positive count in the current selection:
 * `(ln c - ln min) / (ln max - ln min)`. A zero-anchored scale squeezes populations that sit in a narrow
 * high band (e.g. 20k-48k per district) into the top few percent of the ramp. A singleton or tied domain maps to 1, as before.
 */
export function logRangeNormalized(count: number, minPositive: number, maxCount: number): number {
  if (!Number.isFinite(count) || !Number.isFinite(minPositive) || !Number.isFinite(maxCount)) return 0;
  if (count <= 0 || minPositive <= 0 || maxCount <= 0) return 0;
  if (maxCount <= minPositive) return 1;
  const t = (Math.log(count) - Math.log(minPositive)) / (Math.log(maxCount) - Math.log(minPositive));
  return Math.max(0, Math.min(1, t));
}

export interface ContinuousScaleSample {
  count: number;
  isZero: boolean;
  t: number;
  color: string;
  percentileRank: number | null;
}

/**
 * Evaluate continuous color and rank metadata for a single area or heatmap cell count.
 */
export function evaluateContinuousColor(
  count: number,
  scale: ColorScaleMode,
  positiveCounts: readonly number[],
  theme: 'light' | 'dark',
): ContinuousScaleSample {
  const positives = positiveCounts.filter((v) => Number.isFinite(v) && v > 0);
  const maxCount = positives.reduce((max, v) => (v > max ? v : max), 0);
  const minPositive = positives.reduce((min, v) => (v < min ? v : min), Infinity);

  if (!Number.isFinite(count) || count <= 0 || maxCount <= 0) {
    return {
      count: 0,
      isZero: true,
      t: 0,
      color: zeroAreaFill(theme),
      percentileRank: null,
    };
  }

  const percentileRank = empiricalMidRankPercentile(count, positives);
  const t = scale === 'percentile' ? percentileRank : logRangeNormalized(count, minPositive, maxCount);

  return {
    count,
    isZero: false,
    t,
    color: interpolateBlueRamp(t, theme),
    percentileRank,
  };
}

/**
 * Format an empirical percentile rank in [0, 1] as a faithful percentile label
 * (e.g. "0th %ile", "50th %ile", "100th %ile", or "16.7th %ile" / "83.3th %ile" for tied domains).
 */
export function formatPercentileRank(rank0to1: number): string {
  const pct = Math.max(0, Math.min(100, rank0to1 * 100));
  const roundedTenths = Math.round(pct * 10) / 10;
  const formattedNum = Number.isInteger(roundedTenths)
    ? String(roundedTenths)
    : roundedTenths.toFixed(1);
  return `${formattedNum}th %ile`;
}

/**
 * CSS linear-gradient string for rendering the continuous ramp bar in the legend.
 */
export function continuousRampGradient(theme: 'light' | 'dark'): string {
  const stops = theme === 'dark' ? [...BLUE_RAMP].reverse() : [...BLUE_RAMP];
  return `linear-gradient(90deg, ${stops.join(', ')})`;
}
