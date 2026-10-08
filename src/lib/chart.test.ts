import { describe, expect, it } from 'vitest';
import {
  FRONTIER_LABEL_WIDTH,
  clampMonthIndex,
  columnLayout,
  evenIndexes,
  frontierLabelSide,
  monthTickPlan,
  niceTicks,
  roundedTopBarPath,
  stepMonthIndex,
} from './chart';

/** Synthetic month keys: `monthsFrom('2001-01', 300)` is the full 25-year span. */
function monthsFrom(start: string, count: number): string[] {
  const [year, month] = start.split('-').map(Number);
  return Array.from({ length: count }, (_, offset) => {
    const absolute = month - 1 + offset;
    const y = year + Math.floor(absolute / 12);
    return `${y}-${String((absolute % 12) + 1).padStart(2, '0')}`;
  });
}

describe('niceTicks', () => {
  it('degrades to a single zero tick with no data', () => {
    expect(niceTicks(0)).toEqual([0]);
    expect(niceTicks(Number.NaN)).toEqual([0]);
  });

  it('starts at zero and covers the maximum with round steps', () => {
    const ticks = niceTicks(870);
    expect(ticks[0]).toBe(0);
    expect(ticks[ticks.length - 1]).toBeGreaterThanOrEqual(870);
    expect(ticks).toEqual([0, 250, 500, 750, 1000]);
  });

  it('handles small maxima', () => {
    expect(niceTicks(3)).toEqual([0, 1, 2, 3]);
  });
});

describe('columnLayout', () => {
  it('caps the painted column at 24px and centres it in its band', () => {
    const layout = columnLayout(0, 2, 400);
    expect(layout.bandWidth).toBe(200);
    expect(layout.width).toBe(24);
    expect(layout.x).toBe(88);
  });

  it('keeps a surface gap when bands are narrow', () => {
    const layout = columnLayout(3, 40, 400); // 10px bands
    expect(layout.width).toBe(8);
    expect(layout.bandX).toBe(30);
  });

  it('never returns a zero-width column', () => {
    expect(columnLayout(0, 1000, 100).width).toBeGreaterThan(0);
  });
});

describe('roundedTopBarPath', () => {
  it('returns nothing for a zero-height column', () => {
    expect(roundedTopBarPath(0, 10, 12, 0)).toBe('');
  });

  it('rounds the data end and keeps the baseline square', () => {
    const path = roundedTopBarPath(10, 20, 24, 80);
    expect(path.startsWith('M10 100')).toBe(true);
    expect(path).toContain('A4 4');
    expect(path.endsWith('Z')).toBe(true);
  });

  it('shrinks the radius for very short columns', () => {
    expect(roundedTopBarPath(0, 98, 24, 2)).toContain('A2 2');
  });
});

describe('frontierLabelSide', () => {
  it('labels the collected side when it has room', () => {
    expect(frontierLabelSide(400, 600)).toBe('left');
  });

  it('falls to the uncollected side when the front sits near the left edge', () => {
    expect(frontierLabelSide(20, 600)).toBe('right');
  });

  it('drops the label rather than clipping it on a narrow chart', () => {
    // 80px is the floor `MonthlyTrend` clamps the plot to; nothing fits either side.
    expect(frontierLabelSide(40, 80)).toBeNull();
    expect(frontierLabelSide(Number.NaN, 600)).toBeNull();
  });

  it('needs the full label width plus a gap, not just the label width', () => {
    expect(frontierLabelSide(FRONTIER_LABEL_WIDTH, 600)).toBe('right');
    expect(frontierLabelSide(FRONTIER_LABEL_WIDTH + 6, 600)).toBe('left');
  });
});

describe('evenIndexes', () => {
  it('labels every band when they fit', () => {
    expect(evenIndexes(4, 8)).toEqual([0, 1, 2, 3]);
  });

  it('spreads the requested labels evenly across both ends', () => {
    expect(evenIndexes(300, 3)).toEqual([0, 150, 299]);
    expect(evenIndexes(60, 6)).toEqual([0, 12, 24, 35, 47, 59]);
  });

  it('is empty with no bands', () => {
    expect(evenIndexes(0, 6)).toEqual([]);
    expect(evenIndexes(5, 0)).toEqual([0]);
  });
});

describe('monthTickPlan', () => {
  const overlaps = (ticks: { index: number; anchor: string }[], count: number, width: number, labelWidth: number) => {
    const band = width / count;
    const spans = ticks.map(({ index, anchor }): [number, number] =>
      anchor === 'start'
        ? [0, labelWidth]
        : anchor === 'end'
          ? [width - labelWidth, width]
          : [(index + 0.5) * band - labelWidth / 2, (index + 0.5) * band + labelWidth / 2],
    );
    return spans.some((span, i) => i > 0 && span[0] < spans[i - 1][1]);
  };

  it('puts the year on every tick of a multi-year axis', () => {
    // The live defect: 300 months labelled "Jan 2001", then bare "Aug", "Mar", "Oct".
    const ticks = monthTickPlan(monthsFrom('2001-01', 300), 900);
    expect(ticks.length).toBeGreaterThan(2);
    for (const tick of ticks) expect(tick.label).toMatch(/^[A-Z][a-z]{2} \d{4}$/);
  });

  it('keeps both ends of the range and does not let labels collide', () => {
    const months = monthsFrom('2001-01', 300);
    for (const width of [278, 420, 640, 900, 1400]) {
      const ticks = monthTickPlan(months, width);
      expect(ticks[0].index).toBe(0);
      expect(ticks[0].anchor).toBe('start');
      expect(ticks[ticks.length - 1].index).toBe(299);
      expect(ticks[ticks.length - 1].anchor).toBe('end');
      expect(overlaps(ticks, months.length, width, 74)).toBe(false);
    }
  });

  it('shows fewer labels on a narrow chart than on a wide one', () => {
    const months = monthsFrom('2001-01', 300);
    expect(monthTickPlan(months, 278).length).toBeLessThan(monthTickPlan(months, 1200).length);
    expect(monthTickPlan(months, 278).length).toBeGreaterThanOrEqual(2);
  });

  it('drops the repeated year inside a single-year range but keeps it on the first tick', () => {
    const ticks = monthTickPlan(monthsFrom('2026-01', 12), 640);
    expect(ticks[0].label).toBe('Jan 2026');
    expect(ticks.slice(1).every((tick) => /^[A-Z][a-z]{2}$/.test(tick.label))).toBe(true);
  });

  it('handles degenerate input', () => {
    expect(monthTickPlan([], 640)).toEqual([]);
    expect(monthTickPlan(['2026-01'], 640)).toEqual([
      { index: 0, label: 'Jan 2026', anchor: 'start' },
    ]);
    expect(monthTickPlan(monthsFrom('2020-01', 24), Number.NaN).length).toBeGreaterThan(0);
  });
});

describe('keyboard month navigation', () => {
  it('clamps active index when series shrinks or empties', () => {
    expect(clampMonthIndex(null, 12)).toBeNull();
    expect(clampMonthIndex(5, 0)).toBeNull();
    expect(clampMonthIndex(15, 12)).toBe(11);
    expect(clampMonthIndex(-3, 12)).toBe(0);
    expect(clampMonthIndex(4, 12)).toBe(4);
  });

  it('moves with ArrowLeft, ArrowRight, Home and End and ignores other keys', () => {
    expect(stepMonthIndex(3, 'ArrowLeft', 10)).toBe(2);
    expect(stepMonthIndex(0, 'ArrowLeft', 10)).toBe(0);
    expect(stepMonthIndex(3, 'ArrowRight', 10)).toBe(4);
    expect(stepMonthIndex(9, 'ArrowRight', 10)).toBe(9);
    expect(stepMonthIndex(3, 'Home', 10)).toBe(0);
    expect(stepMonthIndex(3, 'End', 10)).toBe(9);
    expect(stepMonthIndex(3, 'Tab', 10)).toBeNull();
    expect(stepMonthIndex(0, 'ArrowRight', 0)).toBeNull();
  });
});
