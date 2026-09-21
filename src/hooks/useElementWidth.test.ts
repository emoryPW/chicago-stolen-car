import { describe, expect, it } from 'vitest';
import { MIN_MEASURED_WIDTH, resolveWidth } from './useElementWidth';

// The hook itself needs a DOM; only its pure decision function is unit-tested here.
describe('resolveWidth', () => {
  it('uses a real measurement', () => {
    expect(resolveWidth(338, 720)).toBe(338);
    expect(resolveWidth(1012.4, 720)).toBe(1012);
  });

  it('keeps the previous width when the element has no layout', () => {
    expect(resolveWidth(0, 338)).toBe(338);
    expect(resolveWidth(Number.NaN, 338)).toBe(338);
    expect(resolveWidth(null, 338)).toBe(338);
    expect(resolveWidth(undefined, 338)).toBe(338);
  });

  it('never reports a width narrower than the layout floor', () => {
    expect(resolveWidth(40, 720)).toBe(MIN_MEASURED_WIDTH);
    expect(resolveWidth(40, 720, 120)).toBe(120);
  });

  it('shrinks to the container rather than holding the wider fallback', () => {
    // 390px viewport: 12px layout padding + 14px panel padding on each side.
    expect(resolveWidth(338, 720)).toBeLessThan(390);
  });
});
