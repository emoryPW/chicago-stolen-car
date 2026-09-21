import { describe, expect, it } from 'vitest';
import {
  BLUE_RAMP,
  PRIMARY_TYPE_CODES,
  heatBucketIndex,
  heatBuckets,
  heatLegend,
  heatRamp,
  typeColor,
  typeStyle,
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
