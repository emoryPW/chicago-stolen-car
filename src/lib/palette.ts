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
