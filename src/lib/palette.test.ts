import { describe, expect, it } from 'vitest';
import {
  BLUE_RAMP,
  PRIMARY_TYPE_CODES,
  empiricalMidRankPercentile,
  evaluateContinuousColor,
  formatPercentileRank,
  heatBucketIndex,
  heatBuckets,
  heatLegend,
  heatRamp,
  hexRelativeLuminance,
  interpolateBlueRamp,
  log1pNormalized,
  logRangeNormalized,
  typeColor,
  typeStyle,
  zeroAreaFill,
} from './palette';

describe('type styles', () => {
  it('uses the first three categorical slots for the three primary types', () => {
    expect(PRIMARY_TYPE_CODES).toEqual(['TOW', 'STLVEH', 'PVTTOW']);
    expect(typeColor('TOW', 'light')).toBe('#2a78d6');
    expect(typeColor('STLVEH', 'light')).toBe('#eb6834');
    expect(typeColor('PVTTOW', 'light')).toBe('#1baf7a');
    expect(typeColor('TOW', 'dark')).toBe('#3987e5');
    expect(typeColor('STLVEH', 'dark')).toBe('#d95926');
    expect(typeColor('PVTTOW', 'dark')).toBe('#199e70');
  });

  it('gives every other or unknown code the neutral step', () => {
    for (const code of ['REPOSS', 'LSTPLT', 'STLPLT', 'FUTURE_CODE']) {
      const style = typeStyle(code);
      expect(style.primary).toBe(false);
      expect(style.light).toBe('#898781');
      expect(style.dark).toBe('#898781');
    }
  });
});

describe('heatBuckets', () => {
  it('returns nothing when there is no data', () => {
    expect(heatBuckets(0)).toEqual([]);
    expect(heatBuckets(Number.NaN)).toEqual([]);
  });

  it('ends at the observed maximum and increases strictly', () => {
    const buckets = heatBuckets(100);
    expect(buckets[buckets.length - 1]).toBe(100);
    for (let i = 1; i < buckets.length; i += 1) {
      expect(buckets[i]).toBeGreaterThan(buckets[i - 1]);
    }
  });

  it('collapses to fewer buckets for small maxima', () => {
    expect(heatBuckets(3)).toEqual([1, 2, 3]);
    expect(heatBuckets(1)).toEqual([1]);
  });
});

describe('heatBucketIndex', () => {
  const buckets = [1, 4, 9, 16, 25, 36];

  it('places counts in the first bucket that contains them', () => {
    expect(heatBucketIndex(1, buckets)).toBe(0);
    expect(heatBucketIndex(4, buckets)).toBe(1);
    expect(heatBucketIndex(5, buckets)).toBe(2);
  });

  it('clamps counts above the top bucket', () => {
    expect(heatBucketIndex(999, buckets)).toBe(5);
  });

  it('is safe with no buckets', () => {
    expect(heatBucketIndex(3, [])).toBe(0);
  });
});

describe('heatRamp', () => {
  it('stays inside the single blue hue ramp', () => {
    for (const color of heatRamp(6, 'light')) {
      expect(BLUE_RAMP).toContain(color);
    }
  });

  it('runs light to dark on the light surface and flips in dark mode', () => {
    const light = heatRamp(4, 'light');
    const dark = heatRamp(4, 'dark');
    expect(light[0]).toBe(BLUE_RAMP[0]);
    expect(light[light.length - 1]).toBe(BLUE_RAMP[BLUE_RAMP.length - 1]);
    expect(dark).toEqual([...light].reverse());
  });
});

describe('heatLegend', () => {
  it('labels contiguous count ranges', () => {
    const legend = heatLegend(100, 'light');
    expect(legend[0].from).toBe(1);
    expect(legend[legend.length - 1].to).toBe(100);
    for (let i = 1; i < legend.length; i += 1) {
      expect(legend[i].from).toBe(legend[i - 1].to + 1);
    }
  });

  it('is empty when nothing is mapped', () => {
    expect(heatLegend(0, 'light')).toEqual([]);
  });
});

describe('continuous log and empirical mid-rank percentile scales', () => {
  it('spreads a narrow high band across the log ramp', () => {
    const counts = [20000, 30000, 47908];
    const ts = counts.map((c) => evaluateContinuousColor(c, 'log', counts, 'light').t);
    expect(ts[0]).toBe(0);
    expect(ts[2]).toBe(1);
    expect(ts[1]).toBeGreaterThan(0.4);
    expect(ts[1]).toBeLessThan(0.7);
    expect(logRangeNormalized(5, 5, 5)).toBe(1);
    expect(logRangeNormalized(0, 5, 50)).toBe(0);
  });

  it('computes log1pNormalized with empty guard', () => {
    expect(log1pNormalized(0, 100)).toBe(0);
    expect(log1pNormalized(10, 0)).toBe(0);
    expect(log1pNormalized(100, 100)).toBeCloseTo(1, 5);
    expect(log1pNormalized(9, 99)).toBeCloseTo(Math.log1p(9) / Math.log1p(99), 5);
  });

  it('computes empiricalMidRankPercentile with denominator n-1, ties identical, and singleton/all-equal at 0.5', () => {
    expect(empiricalMidRankPercentile(0, [10, 20, 30])).toBe(0);
    expect(empiricalMidRankPercentile(10, [])).toBe(0);

    // Singleton -> 0.5
    expect(empiricalMidRankPercentile(42, [42])).toBe(0.5);

    // All ties -> 0.5
    expect(empiricalMidRankPercentile(10, [10, 10, 10])).toBe(0.5);

    // Distinct values [10, 20, 30, 40] -> n-1 = 3 -> 0, 1/3, 2/3, 1
    expect(empiricalMidRankPercentile(10, [10, 20, 30, 40])).toBeCloseTo(0, 5);
    expect(empiricalMidRankPercentile(20, [10, 20, 30, 40])).toBeCloseTo(1 / 3, 5);
    expect(empiricalMidRankPercentile(30, [10, 20, 30, 40])).toBeCloseTo(2 / 3, 5);
    expect(empiricalMidRankPercentile(40, [10, 20, 30, 40])).toBeCloseTo(1, 5);

    // Ties in middle: [5, 10, 10, 20] -> less=1, equal=2 -> midRank = 1.5 -> 1.5/3 = 0.5
    expect(empiricalMidRankPercentile(10, [5, 10, 10, 20])).toBeCloseTo(0.5, 5);
  });

  it('interpolates monotone blue ramps in light and dark themes', () => {
    const steps = [0, 0.2, 0.4, 0.6, 0.8, 1];
    const lightLuminances = steps.map((t) => hexRelativeLuminance(interpolateBlueRamp(t, 'light')));
    const darkLuminances = steps.map((t) => hexRelativeLuminance(interpolateBlueRamp(t, 'dark')));

    for (let i = 1; i < steps.length; i += 1) {
      // Light mode: darker as t increases (strictly decreasing luminance)
      expect(lightLuminances[i]).toBeLessThan(lightLuminances[i - 1]);
      // Dark mode: lighter as t increases (strictly increasing luminance)
      expect(darkLuminances[i]).toBeGreaterThan(darkLuminances[i - 1]);
    }
  });

  it('gives zero counts a distinct empty appearance separate from positive counts', () => {
    const zeroSample = evaluateContinuousColor(0, 'percentile', [5, 10, 20], 'light');
    expect(zeroSample.isZero).toBe(true);
    expect(zeroSample.color).toBe(zeroAreaFill('light'));
    expect(zeroSample.percentileRank).toBeNull();

    const posSample = evaluateContinuousColor(5, 'percentile', [5, 10, 20], 'light');
    expect(posSample.isZero).toBe(false);
    expect(posSample.t).toBe(0);
    expect(posSample.color).toBe(BLUE_RAMP[0]);
    expect(posSample.color).not.toBe(zeroSample.color);
  });

  it('formats tied [1, 1, 2, 2] mid-rank percentiles faithfully as 16.7th %ile and 83.3th %ile', () => {
    const tied = [1, 1, 2, 2];
    const r1 = empiricalMidRankPercentile(1, tied);
    const r2 = empiricalMidRankPercentile(2, tied);
    expect(r1).toBeCloseTo(1 / 6, 5);
    expect(r2).toBeCloseTo(5 / 6, 5);
    expect(formatPercentileRank(r1)).toBe('16.7th %ile');
    expect(formatPercentileRank(r2)).toBe('83.3th %ile');
    expect(formatPercentileRank(0)).toBe('0th %ile');
    expect(formatPercentileRank(0.5)).toBe('50th %ile');
    expect(formatPercentileRank(1)).toBe('100th %ile');
  });
});
