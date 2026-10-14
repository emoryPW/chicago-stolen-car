import { useEffect, useRef } from 'react';
import { RECENT_REFRESH_INTERVAL_MS, shouldPollRecent } from '../lib/recent';

interface RefreshTarget {
  loading: boolean;
  reload: () => void;
}

const TICK_MS = 30_000;

/**
 * While a rolling window is active, re-read the already-selected local API resources every
 * five minutes while the tab is visible, plus a foreground catch-up when the tab returns.
 * Skips whenever any selected resource is still loading, so reads never overlap, and only
 * calls each resource's own `reload`: filters, pagination and the map camera are untouched
 * and the existing stale/abort/latest-request protection applies. This only re-reads the
 * local database through the Atlas API; the browser never contacts the police source.
 */
export function useRecentRefresh(active: boolean, targets: readonly RefreshTarget[]): void {
  const targetsRef = useRef(targets);
  targetsRef.current = targets;
  const lastPollRef = useRef(Date.now());

  useEffect(() => {
    if (!active) return;
    lastPollRef.current = Date.now();

    const poll = () => {
      const current = targetsRef.current;
      const now = Date.now();
      const due = shouldPollRecent({
        active: true,
        visible: typeof document === 'undefined' || document.visibilityState === 'visible',
        anyInFlight: current.some((target) => target.loading),
        now,
        lastPollAt: lastPollRef.current,
        intervalMs: RECENT_REFRESH_INTERVAL_MS,
      });
      if (!due) return;
      lastPollRef.current = now;
      for (const target of current) target.reload();
    };

    const timer = window.setInterval(poll, TICK_MS);
    document.addEventListener('visibilitychange', poll);
    window.addEventListener('focus', poll);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', poll);
      window.removeEventListener('focus', poll);
    };
  }, [active]);
}
