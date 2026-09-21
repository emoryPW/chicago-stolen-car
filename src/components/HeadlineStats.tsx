import type { SummaryResponse } from '../types/api';
import { formatCount, formatDateRange } from '../lib/format';
import StateBlock from './StateBlock';

interface HeadlineStatsProps {
  summary: SummaryResponse | null;
  loading: boolean;
  stale: boolean;
  error: string | null;
  onRetry: () => void;
  emptySelection: boolean;
}

export default function HeadlineStats({
  summary,
  loading,
  stale,
  error,
  onRetry,
  emptySelection,
}: HeadlineStatsProps) {
  if (error) {
    return (
      <section className="panel headline" aria-labelledby="headline-title">
        <h2 className="visually-hidden" id="headline-title">
          Selection summary
        </h2>
        <StateBlock
          kind="error"
          title="Summary could not be loaded"
          detail={error}
          action={
            <button type="button" className="button" onClick={onRetry}>
              Try again
            </button>
          }
        />
      </section>
    );
  }

  if (!summary) {
    return (
      <section className="panel headline" aria-labelledby="headline-title">
        <h2 className="visually-hidden" id="headline-title">
          Selection summary
        </h2>
        <StateBlock
          kind={loading ? 'loading' : 'empty'}
          title={loading ? 'Counting matching records…' : 'No summary available'}
        />
      </section>
    );
  }

  const { total, mapped, unmapped, undated, counting, dateRange } = summary;

  return (
    <section
      className={`panel headline${stale ? ' is-stale' : ''}`}
      aria-labelledby="headline-title"
      aria-busy={loading}
    >
      <h2 className="visually-hidden" id="headline-title">
        Selection summary
      </h2>

      <div className="headline__hero">
        <p className="headline__label">Selected source records</p>
        <p className="hero-figure">{formatCount(total)}</p>
        <p className="headline__sub">
          {emptySelection
            ? 'No record types are selected.'
            : `Dated records span ${formatDateRange(dateRange.from, dateRange.to)}.`}
        </p>
      </div>

      <dl className="stat-grid">
        <div className="stat">
          <dt>Mapped</dt>
          <dd>{formatCount(mapped)}</dd>
          <p className="stat__note">Block-level or block-centroid coordinates</p>
        </div>
        <div className="stat">
          <dt>Unmapped</dt>
          <dd>{formatCount(unmapped)}</dd>
          <p className="stat__note">Kept in counts and the table, absent from the map</p>
        </div>
        <div className="stat">
          <dt>No event date</dt>
          <dd>{formatCount(undated)}</dd>
          <p className="stat__note">Never given an import date as a substitute</p>
        </div>
        <div className="stat">
          <dt>Suppressed here</dt>
          <dd>{formatCount(counting.suppressed)}</dd>
          <p className="stat__note">
            {counting.view === 'analytics'
              ? 'Exact case-number matches with official theft reports'
              : 'All source rows retained in this view'}
          </p>
        </div>
      </dl>

      <p className="headline__caveat">
        Counts are <strong>source records</strong>, not unique crimes or unique vehicles. One
        incident can appear as several rows, and one case number can cover several vehicles.
      </p>
    </section>
  );
}
