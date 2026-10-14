import { Clock3 } from 'lucide-react';
import type { GeographyScheme, MapMode, MetaSource } from '../types/api';
import type { RecentDays } from '../lib/dates';
import {
  ABSENCE_CAUTION,
  RECENT_REFRESH_INTERVAL_MS,
  describeRecentCoverage,
} from '../lib/recent';

interface RecentCpdStatusProps {
  days: RecentDays;
  from: string;
  to: string;
  /** The Find My Car entry of `/api/meta`, when loaded. */
  source: MetaSource | null;
  metaLoading: boolean;
  metaError: string | null;
  /** Selected-scope total, or null while summary is loading or stale. */
  selectedTotal: number | null;
  mapMode: MapMode;
  boundaryScheme: GeographyScheme;
  /** When this page last finished a read of the local Atlas API. Not a source refresh. */
  localReadAt: Date | null;
}

const CT_TIME = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/Chicago',
  hour: 'numeric',
  minute: '2-digit',
});

function modeSentence(mode: MapMode, scheme: GeographyScheme): string {
  const zones = scheme === 'police' ? 'official police districts' : 'the 77 official community areas';
  if (mode === 'districts') {
    return `Showing ${zones}. Choose Heatmap above for grid cells instead.`;
  }
  if (mode === 'heatmap') {
    return `Showing grid heatmap cells. Choose Areas above for ${zones} instead.`;
  }
  return 'Choose Heatmap above for grid cells or Areas for official zones.';
}

/**
 * Compact status under the map while a rolling Find My Car window is active. It states the
 * window, what the local copy holds, and what the page itself does; it never claims a source
 * refresh, a running scheduler, or that an empty result means nothing happened.
 */
export default function RecentCpdStatus({
  days,
  from,
  to,
  source,
  metaLoading,
  metaError,
  selectedTotal,
  mapMode,
  boundaryScheme,
  localReadAt,
}: RecentCpdStatusProps) {
  const coverage = describeRecentCoverage({
    from,
    to,
    source,
    metaLoading,
    metaError,
    selectedTotal,
  });
  const minutes = Math.round(RECENT_REFRESH_INTERVAL_MS / 60_000);

  return (
    <section
      className="recent-status"
      aria-label="Recent CPD coverage"
      data-from={from}
      data-to={to}
      data-retained-through={coverage.retainedThrough ?? ''}
    >
      <p className="recent-status__lead">
        <Clock3 size={13} aria-hidden="true" className="recent-status__icon" />
        <strong>
          Last {days} days: {from} to {to}
        </strong>{' '}
        (Chicago dates, today included). Find My Car records only.
      </p>
      <p className="recent-status__line">
        {coverage.countText ? <>{coverage.countText}. </> : null}
        {coverage.retained}
        {coverage.lastWrite ? <> {coverage.lastWrite}.</> : null}
      </p>
      {coverage.caveats.map((caveat) => (
        <p key={caveat} className="recent-status__line recent-status__line--caution">
          {caveat}
        </p>
      ))}
      {coverage.absenceCaution ? (
        <p className="recent-status__line recent-status__line--caution">{ABSENCE_CAUTION}</p>
      ) : null}
      <p className="recent-status__line">{modeSentence(mapMode, boundaryScheme)}</p>
      <p className="recent-status__line recent-status__fine">
        {localReadAt
          ? `This page last re-read the local Atlas at ${CT_TIME.format(localReadAt)} CT`
          : 'This page has not finished a local re-read yet'}
        {` and checks again every ${minutes} minutes while the tab is visible. That reads this site's own database, not the police source. New rows appear only when a collection run writes them; this page cannot tell whether one is scheduled.`}
      </p>
    </section>
  );
}
