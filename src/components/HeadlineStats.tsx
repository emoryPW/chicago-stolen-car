import { ChevronRight, X } from 'lucide-react';
import type { SummaryResponse } from '../types/api';
import type { ActiveFilterChip, Filters } from '../lib/filters';
import { DEFAULT_FILTERS } from '../lib/filters';
import { formatCount, formatDateRange } from '../lib/format';
import StateBlock from './StateBlock';

interface HeadlineStatsProps {
  summary: SummaryResponse | null;
  loading: boolean;
  stale: boolean;
  error: string | null;
  onRetry: () => void;
  emptySelection: boolean;
  emptyReason?: string | null;
  chips?: ActiveFilterChip[];
  onChangeFilters?: (next: Filters) => void;
}

export default function HeadlineStats({
  summary,
  loading,
  stale,
  error,
  onRetry,
  emptySelection,
  emptyReason,
  chips = [],
  onChangeFilters,
}: HeadlineStatsProps) {
  if (error) {
    return (
      <section className="headline selection-header" aria-labelledby="headline-title">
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
      <section className="headline selection-header" aria-labelledby="headline-title">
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
  const viewLabel =
    counting.view === 'analytics' ? 'Analytics view' : 'All source rows view';

  return (
    <section
      className={`headline selection-header${stale ? ' is-stale' : ''}`}
      aria-labelledby="headline-title"
      aria-busy={loading}
    >
      <h2 className="visually-hidden" id="headline-title">
        Selection summary
      </h2>

      <div className="headline__bar">
        <div className="headline__primary">
          <span className="headline__label">Selected source records</span>
          <span className="hero-figure">{formatCount(total)}</span>
          <span className="headline__meta">
            <span className="headline__view">{viewLabel}</span>
            <span className="headline__sep" aria-hidden="true">
              ·
            </span>
            <span className="headline__sub">
              {emptySelection
                ? (emptyReason ?? 'No record types are selected.')
                : `Dated ${formatDateRange(dateRange.from, dateRange.to)}`}
            </span>
            {stale ? (
              <span className="updating-pill" role="status">
                Updating…
              </span>
            ) : null}
          </span>
        </div>

        <details className="selection-details">
          <summary className="selection-details__summary">
            <ChevronRight size={13} aria-hidden="true" className="selection-details__chevron" />
            <span>Selection details</span>
          </summary>
          <dl className="stat-grid">
            <div className="stat" title="Block-level or block-centroid coordinates">
              <dt>Mapped</dt>
              <dd>{formatCount(mapped)}</dd>
            </div>
            <div className="stat" title="Kept in counts and the table, absent from the map">
              <dt>Unmapped</dt>
              <dd>{formatCount(unmapped)}</dd>
            </div>
            <div className="stat" title="Never given an import date as a substitute">
              <dt>No event date</dt>
              <dd>{formatCount(undated)}</dd>
            </div>
            <div
              className="stat"
              title={
                counting.view === 'analytics'
                  ? 'Exact case-number matches with official theft reports'
                  : 'All source rows retained in this view'
              }
            >
              <dt>Suppressed here</dt>
              <dd>{formatCount(counting.suppressed)}</dd>
            </div>
          </dl>
        </details>
      </div>

      {chips.length > 0 && onChangeFilters ? (
        <div className="active-chips" role="group" aria-label="Active filter chips">
          {chips.map((chip) => (
            <button
              key={chip.id}
              type="button"
              className="chip chip--active-scope"
              aria-label={`${chip.removeLabel}: ${chip.label}`}
              onClick={() => onChangeFilters(chip.nextFilters)}
            >
              <span>{chip.label}</span>
              <X size={12} aria-hidden="true" />
            </button>
          ))}
          {chips.length > 1 ? (
            <button
              type="button"
              className="button button--quiet active-chips__clear"
              onClick={() => onChangeFilters({ ...DEFAULT_FILTERS })}
            >
              Reset filters
            </button>
          ) : null}
        </div>
      ) : null}

      <p className="headline__caveat">
        Counts are <strong>source records</strong>, not unique crimes or current locations.
      </p>
    </section>
  );
}
