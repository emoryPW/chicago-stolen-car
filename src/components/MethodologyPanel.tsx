import { useCallback, useEffect, useRef, useState } from 'react';
import { ChevronRight, ExternalLink } from 'lucide-react';
import type { MetaResponse, MetaSource } from '../types/api';
import { backfillRunNote, pendingFront, runScopeLabel } from '../lib/backfill';
import { formatCount, formatDateRange, formatEventDate, formatUtcTimestamp } from '../lib/format';
import { UNMAPPED_REASONS } from '../lib/geo';
import { statusPresentation } from '../lib/sources';
import { undatedTailExplanation, unreadUndatedTail } from '../lib/undated';
import StateBlock from './StateBlock';

interface MethodologyPanelProps {
  meta: MetaResponse | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}

/** The official pages behind the project, quoted as links only — no counts hard-coded. */
const OFFICIAL_SOURCES: { name: string; url: string; note: string }[] = [
  {
    name: 'Chicago Data Portal — Crimes, 2001 to present',
    url: 'https://data.cityofchicago.org/Public-Safety/Crimes-2001-to-Present/ijzp-q8t2',
    note: 'Historical motor-vehicle-theft reports with publisher block-level coordinates. Preliminary, refreshed daily, and the most recent seven days are withheld by the publisher.',
  },
  {
    name: 'Chicago Police Department — Find My Car vehicle search',
    url: 'https://publicsearch2.chicagopolice.org/FindMyCar/Vehicle/Search',
    note: 'A live search over a deep archive: tow dates reach back to 1991, but results are paginated over changing data, so even a full traversal is not a consistent snapshot. Ordinary public pages are read sequentially within an explicit request budget; no access control is bypassed.',
  },
  {
    name: 'Chicago Data Portal — Towed Vehicles',
    url: 'https://data.cityofchicago.org/Transportation/Towed-Vehicles/ygr5-vcbg',
    note: 'Vehicles towed and held over the last 90 days. Its address column is a city pound, not where the tow happened, so this feed is never used to place points on the map.',
  },
  {
    name: 'OpenStreetMap',
    url: 'https://www.openstreetmap.org/copyright',
    note: 'Basemap tiles and attribution.',
  },
];

export default function MethodologyPanel({
  meta,
  loading,
  error,
  onRetry,
  open: controlledOpen,
  onOpenChange,
}: MethodologyPanelProps) {
  const [internalOpen, setInternalOpen] = useState(false);
  const isOpen = controlledOpen !== undefined ? controlledOpen : internalOpen;
  const detailsRef = useRef<HTMLDetailsElement | null>(null);
  const headingRef = useRef<HTMLHeadingElement | null>(null);

  const setOpenState = useCallback(
    (next: boolean) => {
      if (controlledOpen === undefined) setInternalOpen(next);
      onOpenChange?.(next);
    },
    [controlledOpen, onOpenChange],
  );

  const revealMethodology = useCallback(() => {
    if (detailsRef.current) detailsRef.current.open = true;
    setOpenState(true);
    requestAnimationFrame(() => {
      const target = headingRef.current;
      if (!target) return;
      target.focus({ preventScroll: true });
      const reducedMotion =
        typeof window !== 'undefined' &&
        window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      target.scrollIntoView({
        behavior: reducedMotion ? 'auto' : 'smooth',
        block: 'start',
      });
    });
  }, [setOpenState]);

  useEffect(() => {
    const checkHash = () => {
      if (window.location.hash === '#methodology-title') {
        revealMethodology();
      }
    };
    const onDocClick = (event: MouseEvent) => {
      const target = event.target as HTMLElement | null;
      const anchor = target?.closest?.('a[href="#methodology-title"]');
      if (anchor) {
        event.preventDefault();
        if (window.location.hash !== '#methodology-title') {
          window.history.replaceState(null, '', '#methodology-title');
        }
        revealMethodology();
      }
    };
    checkHash();
    window.addEventListener('hashchange', checkHash);
    document.addEventListener('click', onDocClick);
    return () => {
      window.removeEventListener('hashchange', checkHash);
      document.removeEventListener('click', onDocClick);
    };
  }, [revealMethodology]);

  // Only while an oldest-first traversal has not read its undated end (backfill.stage).
  const undatedTail = unreadUndatedTail(meta?.sources ?? [], null);

  return (
    <section className="panel methodology" aria-labelledby="methodology-title">
      <details
        ref={detailsRef}
        className="methodology__disclosure"
        open={isOpen}
        onToggle={(event) => setOpenState(event.currentTarget.open)}
      >
        <summary className="methodology__summary">
          <ChevronRight size={16} aria-hidden="true" className="methodology__chevron" />
          <div className="methodology__head-text">
            <h2
              ref={headingRef}
              className="panel__title"
              id="methodology-title"
              tabIndex={-1}
            >
              Coverage, method and limits
            </h2>
            <p className="panel__sub">
              What has actually been loaded into this database, and what these numbers do and do not
              mean.
            </p>
          </div>
        </summary>

        <div className="methodology__body">
          <h3 className="subhead">Loaded sources</h3>
          {error ? (
            <StateBlock
              kind="error"
              title="Coverage metadata could not be loaded"
              detail={error}
              action={
                <button type="button" className="button" onClick={onRetry}>
                  Try again
                </button>
              }
            />
          ) : loading && !meta ? (
            <StateBlock kind="loading" title="Loading coverage metadata…" />
          ) : !meta || meta.sources.length === 0 ? (
            <StateBlock
              kind="empty"
              title="No sources reported"
              detail="The API returned no source metadata. Nothing has been imported into this database yet."
            />
          ) : (
            <ul className="source-list">
              {meta.sources.map((source) => (
                <SourceCard key={source.id} source={source} />
              ))}
            </ul>
          )}

          {meta ? (
            <p className="footnote">
              Database totals: {formatCount(meta.total)} records under the analytics view; dated
              records span {formatDateRange(meta.dateRange.from, meta.dateRange.to)}. Last data write{' '}
              {formatUtcTimestamp(meta.lastUpdated)}. Loaded bounds show what was stored, not that the
              range is gap-free.
            </p>
          ) : null}

          <h3 className="subhead">How to read these numbers</h3>
          <ul className="prose-list">
            <li>
              <strong>Records, not incidents.</strong> Every count is a count of source records. One
              incident can produce several rows, one case number can cover several vehicles, and the
              two sources overlap. No count here is a crime rate or a risk score.
            </li>
            <li>
              <strong>Two counting views.</strong> <em>Analytics</em> drops Find My Car stolen-vehicle
              rows whose case number exactly matches a loaded official theft report; matching is exact
              on the case number after normalising case and surrounding whitespace only — never on
              dates, locations or vehicle details. <em>All source rows</em> keeps everything, including
              those duplicates, for source inspection.
            </li>
            <li>
              <strong>Dates are event dates.</strong> Unknown event dates stay null: they are counted
              in the totals, excluded by any date filter, and never assigned a month. Collector
              timestamps are shown separately and always labelled as import or observation times.
            </li>
            <li>
              <strong>Geography is approximate.</strong> Official crime rows sit at the publisher&apos;s own
              block-level coordinates or, where the publisher gives none, at a hundred-block centroid
              derived locally from other official reports on the same block, labelled as such. Find My
              Car rows are normalised to a hundred-block and always placed at such a centroid.{' '}
              {UNMAPPED_REASONS} No position is guessed, and pound and storage addresses are never
              mapped.
            </li>
            <li>
              <strong>A record is not a current status.</strong> A theft report or a recent observation
              does not mean a vehicle is missing or held today. Retained observations that pass their
              freshness window are labelled stale and remain historical records.
            </li>
          </ul>

          <h3 className="subhead">Known gaps</h3>
          <ul className="prose-list">
            <li>
              <strong>This database does not contain a complete historical tow archive.</strong> The
              public tow search is an operational system with unknown retention and no bulk export, and
              the 90-day towed vehicles feed only records the pound destination. Tow coverage here is
              whatever a bounded import actually collected — it is not a full tow history, and theft
              coverage over a given period never implies tow coverage over the same period.
            </li>
            <li>
              <strong>Imports are partial by design.</strong> Collection runs under an explicit request
              budget, so a run can stop before the end of a source. Each source above reports its own
              status, loaded range and latest run.
            </li>
            {undatedTail ? (
              <li>
                <strong>Records without a tow date are not fully collected.</strong>{' '}
                {undatedTailExplanation(meta?.types ?? [])}
              </li>
            ) : null}
            <li>
              <strong>The official crime feed lags.</strong> It is preliminary, refreshed daily, and
              withholds the most recent seven days, so the newest weeks are always thin, and a stale
              count of zero does not mean the copy is current.
            </li>
            <li>
              <strong>City limits only.</strong> Chicago datasets do not cover the surrounding suburbs.
            </li>
            <li>
              <strong>Page-by-page collection can shift.</strong> The operational search paginates by
              offset and changes while it is read, so traversing it to the end proves traversal, not a
              complete or consistent snapshot.
            </li>
            <li>
              <strong>Identifiers are not published.</strong> VINs, plates, case, RD and inventory
              numbers, and exact street addresses stay out of this interface and out of the API.
            </li>
          </ul>

          <WhyTowsLookLow meta={meta} />

          <h3 className="subhead">Why some fields are blank or incomplete</h3>
          <ul className="prose-list">
            <li>
              <strong>Vehicle make and model year.</strong> The Chicago Data Portal historical crime
              dataset does not publish vehicle make or model year. Only the Chicago Police Find My Car
              operational search records vehicle attributes, and even there some records omit them.
              Vehicle model year is the manufacturer year of the car, never the event year.
            </li>
            <li>
              <strong>Missing event dates.</strong> Find My Car lists many operational record types
              (such as repossessions, lost or stolen plates, and older holds) without a tow date. The
              Atlas retains these undated rows with a null event date rather than inventing a
              timestamp.
            </li>
            <li>
              <strong>Unmapped coordinates.</strong> Records with no recognizable hundred-block, or
              where no official crime report provides coordinates for that block, remain unmapped and
              are counted off the map rather than placed at a guessed coordinate.
            </li>
            <li>
              <strong>Official boundaries.</strong> Police districts use City boundary dataset{' '}
              <code>24zt-jpfn</code> (22 numbered districts plus the separate <code>Source area 31</code>{' '}
              group retained verbatim without an invented meaning). Community areas use dataset{' '}
              <code>igwz-8jzy</code> (77 statistical planning areas, not electoral wards).
            </li>
          </ul>

          <h3 className="subhead">Sources</h3>
          <ul className="prose-list">
            {OFFICIAL_SOURCES.map((source) => (
              <li key={source.url}>
                <a href={source.url} target="_blank" rel="noreferrer">
                  {source.name} <ExternalLink size={13} aria-hidden="true" />
                </a>
                <span className="cell-note">{source.note}</span>
              </li>
            ))}
          </ul>

          <p className="footnote">
            Chicago Vehicle Atlas is an independent project. It is not affiliated with, endorsed by, or
            operated by the Chicago Police Department or the City of Chicago, and it displays no agency
            branding. Basemap ©{' '}
            <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">
              OpenStreetMap
            </a>{' '}
            contributors.
          </p>
        </div>
      </details>
    </section>
  );
}

function WhyTowsLookLow({ meta }: { meta: MetaResponse | null }) {
  const frontier = pendingFront(meta?.sources ?? [], 'TOW');

  return (
    <>
      <h3 className="subhead">Why municipal tows (TOW) look low</h3>
      <ul className="prose-list">
        {frontier ? (
          <li>
            <strong>The collection has not reached them yet.</strong> Find My Car is read oldest
            record first
            {frontier.frontierDate
              ? `, and has reached ${formatEventDate(frontier.frontierDate)}`
              : ''}
            . Municipal tow records in that source sit overwhelmingly in the most recent years, so
            they are among the last to arrive. Until the traversal finishes, the TOW total here is
            a measure of collection progress, not of how often the City tows.
          </li>
        ) : (
          <li>
            <strong>What is loaded matches the source.</strong> A tow-only probe of the search on
            23 September 2026 returned 1,612 municipal tow records dated on or before 29 February
            2024, against 1,610 held here for the same window. The shortfall is a property of the
            source and of what it keeps, not of the import.
          </li>
        )}
        <li>
          <strong>The source itself keeps little old tow history.</strong> A direct probe of the
          search on 23 September 2026 returned 252 TOW records dated anywhere in 2023, against
          roughly 81,000 City impoundments reported for that year by the Office of Inspector
          General. Municipal tows appear to drop out of the search as they age; no retention
          rule is published, so the size of that loss cannot be stated — only that early years
          are not a usable tow history from this source.
        </li>
        <li>
          <strong>Stolen vehicles are a different population.</strong> Most STLVEH records here
          come from the official Crimes dataset, which covers 2001 onward and is bulk-published.
          Setting that total beside a tow total compares two collections with different reach
          and different retention, not two real-world rates.
        </li>
      </ul>
    </>
  );
}

function SourceCard({ source }: { source: MetaSource }) {
  const status = statusPresentation(source.status);
  const coverage = source.coverageRun ?? source.latestRun;
  const coverageLabel = source.coverageRun ? 'Coverage run' : 'Latest run';
  const other =
    source.coverageRun && source.latestRun && source.latestRun.id !== source.coverageRun.id
      ? source.latestRun
      : null;
  const completedScope = runScopeLabel(source.lastCompletedRun);
  const backfillNote = backfillRunNote(source);

  return (
    <li className="source-card">
      <div className="source-card__head">
        <h4 className="source-card__name">
          {source.url ? (
            <a href={source.url} target="_blank" rel="noreferrer">
              {source.name} <ExternalLink size={13} aria-hidden="true" />
            </a>
          ) : (
            source.name
          )}
        </h4>
        <span className={`badge badge--${status.tone}`} title={status.meaning}>
          {status.label}
        </span>
      </div>

      <dl className="source-card__grid">
        <div>
          <dt>Stored records (raw)</dt>
          <dd>{formatCount(source.count)}</dd>
        </div>
        <div>
          <dt>In analytics (after suppression)</dt>
          <dd>{formatCount(source.analyticsCount)}</dd>
        </div>
        <div>
          <dt>Loaded event dates</dt>
          <dd>{formatDateRange(source.loadedDateRange.from, source.loadedDateRange.to)}</dd>
        </div>
        <div>
          <dt>Mapped / unmapped (of {formatCount(source.count)} stored)</dt>
          <dd>
            {formatCount(source.mapped)} / {formatCount(source.unmapped)}
          </dd>
        </div>
        <div>
          <dt>No event date (of stored)</dt>
          <dd>{formatCount(source.undated)}</dd>
        </div>
        <div>
          <dt>Stale observations</dt>
          <dd>
            {formatCount(source.staleCount)}
            {source.freshnessTtlSeconds
              ? ` (TTL ${Math.round(source.freshnessTtlSeconds / 3600)} h)`
              : ' (no TTL)'}
          </dd>
        </div>
        <div>
          <dt>Last data write</dt>
          <dd>{formatUtcTimestamp(source.lastUpdated)}</dd>
        </div>
        <div>
          <dt>Last completed run</dt>
          <dd>
            {formatUtcTimestamp(source.lastCompletedAt)}
            {completedScope ? ` (${completedScope})` : ''}
          </dd>
        </div>
      </dl>

      {source.coverage ? <p className="source-card__note">{source.coverage}</p> : null}

      {backfillNote ? <p className="source-card__note">{backfillNote}</p> : null}

      {coverage ? <RunNote label={coverageLabel} run={coverage} /> : null}
      {other ? (
        <RunNote
          label={`Most recently started run${runScopeLabel(other) ? ` (${runScopeLabel(other)})` : ''}`}
          run={other}
        />
      ) : null}
    </li>
  );
}

function RunNote({ label, run }: { label: string; run: NonNullable<MetaSource['latestRun']> }) {
  return (
    <p className="source-card__note">
      {label}: {run.status}
      {run.reason ? ` (${run.reason.replace(/_/g, ' ')})` : ''} · started{' '}
      {formatUtcTimestamp(run.startedAt)}
      {run.pagesCommitted !== null ? ` · ${formatCount(run.pagesCommitted)} pages committed` : ''}
      {run.rowsSeen !== null ? ` · ${formatCount(run.rowsSeen)} rows processed` : ''}
      {run.pageBudget !== null ? ` · budget ${formatCount(run.pageBudget)} pages` : ''}. Rows
      processed count work done, not additional unique events.
    </p>
  );
}
