import { useCallback, useLayoutEffect, useState } from 'react';

/** Narrowest width the chart is ever laid out at; below this the SVG scales down. */
export const MIN_MEASURED_WIDTH = 220;

/**
 * Width to render at, given what was just observed and what was rendered before.
 * A zero or non-finite measurement means the element has no layout right now
 * (hidden panel, detached node) — that is not evidence of a narrow container, so the
 * previous width is kept rather than collapsing the chart.
 */
export function resolveWidth(
  observed: number | null | undefined,
  previous: number,
  minimum = MIN_MEASURED_WIDTH,
): number {
  if (observed === null || observed === undefined) return previous;
  if (!Number.isFinite(observed) || observed <= 0) return previous;
  return Math.max(minimum, Math.round(observed));
}

export interface MeasuredElement {
  /** Callback ref: attach it to the element whose width should drive layout. */
  ref: (node: HTMLElement | null) => void;
  width: number;
  /** False until a real element has been measured, so callers can avoid guessing. */
  measured: boolean;
}

/**
 * Observed content width of an element, for charts that render at real pixel sizes.
 *
 * This is a **callback ref** hook on purpose. The previous object-ref version read
 * `ref.current` in an effect that only ran once, so an element that mounted later
 * (the chart appears only after the first summary response, and again after toggling
 * back from the table view) was never observed and the chart stayed at its fallback
 * width — which is what pushed the 390px mobile layout out to 747px. A callback ref
 * re-runs the observer setup on every attach and detach.
 */
export function useElementWidth(fallback = 640): MeasuredElement {
  const [node, setNode] = useState<HTMLElement | null>(null);
  const [state, setState] = useState({ width: fallback, measured: false });

  const ref = useCallback((next: HTMLElement | null) => setNode(next), []);

  useLayoutEffect(() => {
    if (!node) return;

    const update = () =>
      setState((current) => {
        const width = resolveWidth(node.clientWidth, current.width);
        return current.measured && current.width === width ? current : { width, measured: true };
      });

    update(); // measure before paint, so the fallback width is never shown

    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', update);
      window.addEventListener('orientationchange', update);
      return () => {
        window.removeEventListener('resize', update);
        window.removeEventListener('orientationchange', update);
      };
    }

    const observer = new ResizeObserver(update);
    observer.observe(node);
    return () => observer.disconnect();
  }, [node]);

  return { ref, width: state.width, measured: state.measured };
}
