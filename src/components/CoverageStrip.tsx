import type { MouseEvent } from 'react';
import { ChevronRight, Database } from 'lucide-react';
import type { MetaResponse } from '../types/api';
import { formatCount, formatDateRange } from '../lib/format';
import { coverageDetail, summarizeSourcesCoverage } from '../lib/sources';

interface CoverageStripProps {
  meta: MetaResponse | null;
  loading: boolean;
  error: string | null;
  onOpenMethodology?: () => void;
}

/**
 * Whole-database source coverage summary, explicitly distinguished from the active
 * filter selection. Derives source-specific loaded-through dates, completion status,
 * unmapped counts and observation-expiry facts from `/api/meta`.
 */
export default function CoverageStrip({
  meta,
  loading,
  error,
  onOpenMethodology,
}: CoverageStripProps) {
  const sourceItems = meta ? summarizeSourcesCoverage(meta.sources) : [];
  const detailText = meta && meta.total > 0 ? coverageDetail(meta.sources) : null;

  let summaryText: string;
  if (error) {
    summaryText = 'Coverage metadata is unavailable right now.';
  } else if (loading && !meta) {
    summaryText = 'Checking what is loaded…';
  } else if (!meta || meta.total === 0) {
    summaryText = 'No records have been imported into this database yet.';
  } else {
    summaryText = `${formatCount(meta.total)} loaded (${formatDateRange(
      meta.dateRange.from,
      meta.dateRange.to,
    )}).`;
  }

  const handleLinkClick = (event: MouseEvent<HTMLAnchorElement>) => {
    if (!onOpenMethodology) return;
    event.preventDefault();
    onOpenMethodology();
  };

  return (
    <section className="coverage-strip" aria-label="Whole-database source coverage">
      {sourceItems.length > 0 ? (
        <>
          <div className="coverage-strip__brief" aria-label="Loaded through dates by source">
            <Database size={13} aria-hidden="true" className="coverage-strip__icon" />
            <div className="coverage-strip__sources">
              {sourceItems.map((item) => (
                <span key={item.id} className="coverage-strip__brief-item">
                  <strong className="coverage-strip__brief-name">{item.shortName}</strong>:{' '}
                  <span className="coverage-strip__brief-date">{item.shortDate}</span>
                </span>
              ))}
            </div>
          </div>

          <details className="coverage-strip__details">
            <summary className="coverage-strip__summary">
              <span className="coverage-strip__summary-label">
                <ChevronRight size={13} aria-hidden="true" className="coverage-strip__chevron" />
                <span>Source details ({sourceItems.length})</span>
              </span>
              <span className="coverage-strip__badge">Tow history incomplete</span>
            </summary>
            <div className="coverage-strip__body">
              <p className="coverage-strip__text">
                <strong className="coverage-strip__label">Whole-database coverage:</strong>{' '}
                {summaryText} This database does not contain a complete historical tow archive.{' '}
                <a
                  href="#methodology-title"
                  className="coverage-strip__link"
                  onClick={handleLinkClick}
                >
                  Coverage details
                </a>
              </p>
              {detailText ? <p className="coverage-strip__narrative">{detailText}</p> : null}
              <p className="coverage-strip__narrative">
                <strong>Why some fields are blank:</strong> Historical crime reports do not publish
                vehicle make or model year; Find My Car operational listings include record types
                without event dates or occurrence blocks; and records without a valid block match
                remain unmapped rather than guessed.
              </p>
              <ul className="coverage-strip__list">
                {sourceItems.map((item) => (
                  <li key={item.id} className="coverage-strip__item">
                    <strong>{item.name}</strong> — {item.loadedThrough} · {item.completion} ·{' '}
                    {item.unmapped} · {item.observationExpiry}.
                  </li>
                ))}
              </ul>
            </div>
          </details>
        </>
      ) : (
        <div className="coverage-strip__main">
          <Database size={13} aria-hidden="true" className="coverage-strip__icon" />
          <p className="coverage-strip__text">
            <strong className="coverage-strip__label">Whole-database coverage:</strong>{' '}
            {summaryText} This database does not contain a complete historical tow archive.{' '}
            <a href="#methodology-title" onClick={handleLinkClick}>
              Coverage details
            </a>
          </p>
        </div>
      )}
    </section>
  );
}
