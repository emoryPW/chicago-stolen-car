import { describe, expect, it } from 'vitest';
import { activeDatePresetId, presetWindow, toIsoDate } from './dates';

const TODAY = new Date(2026, 8, 20); // 2026-09-20, local calendar

describe('toIsoDate', () => {
  it('formats the local calendar date with padding', () => {
    expect(toIsoDate(new Date(2024, 0, 5))).toBe('2024-01-05');
  });
});

describe('presetWindow', () => {
  it('returns no bounds for "all dates"', () => {
    expect(presetWindow(null, TODAY)).toEqual({ from: null, to: null });
  });

  it('opens a three-year window ending open', () => {
    expect(presetWindow(3, TODAY)).toEqual({ from: '2023-09-20', to: null });
  });

  it('opens a five-year window', () => {
    expect(presetWindow(5, TODAY)).toEqual({ from: '2021-09-20', to: null });
  });

  it('does not mutate the supplied date', () => {
    const today = new Date(2026, 8, 20);
    presetWindow(3, today);
    expect(toIsoDate(today)).toBe('2026-09-20');
  });
});

describe('activeDatePresetId', () => {
  it('identifies the all-dates default', () => {
    expect(activeDatePresetId(null, null, TODAY)).toBe('all');
  });

  it('identifies preset windows', () => {
    expect(activeDatePresetId('2023-09-20', null, TODAY)).toBe('3y');
    expect(activeDatePresetId('2021-09-20', null, TODAY)).toBe('5y');
  });

  it('returns null for a custom range', () => {
    expect(activeDatePresetId('2023-09-20', '2024-01-01', TODAY)).toBeNull();
    expect(activeDatePresetId('2022-01-01', null, TODAY)).toBeNull();
  });
});
