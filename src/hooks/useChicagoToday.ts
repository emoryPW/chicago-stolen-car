import { useEffect, useState } from 'react';
import { toIsoDate } from '../lib/dates';

const CHECK_INTERVAL_MS = 60_000;

/**
 * The current America/Chicago calendar date (YYYY-MM-DD), independent of the browser's own
 * zone. Re-evaluated every minute and whenever the tab becomes visible or regains focus, so
 * a window left open across Chicago midnight (or a laptop wake) picks up the new day. The
 * state keeps its previous string when the day is unchanged, so consumers re-render only at
 * a day boundary.
 */
export function useChicagoToday(): string {
  const [today, setToday] = useState<string>(() => toIsoDate(new Date()));

  useEffect(() => {
    const refresh = () => {
      const next = toIsoDate(new Date());
      setToday((current) => (current === next ? current : next));
    };
    const onVisibility = () => {
      if (document.visibilityState === 'visible') refresh();
    };
    refresh();
    const timer = window.setInterval(refresh, CHECK_INTERVAL_MS);
    document.addEventListener('visibilitychange', onVisibility);
    window.addEventListener('focus', refresh);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', onVisibility);
      window.removeEventListener('focus', refresh);
    };
  }, []);

  return today;
}
