import { ExternalLink } from 'lucide-react';
import type { MetaResponse, MetaSource } from '../types/api';
import { formatCount, formatDateRange, formatUtcTimestamp } from '../lib/format';
import { statusPresentation } from '../lib/sources';
import StateBlock from './StateBlock';

interface MethodologyPanelProps {
  meta: MetaResponse | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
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

export default function MethodologyPanel({ meta, loading, error, onRetry }: MethodologyPanelProps) {
  return (
    <section className="panel methodology" aria-labelledby="methodology-title">
      <div className="panel__head">
        <div>
          <h2 className="panel__title" id="methodology-title">
            Coverage, method and limits
          </h2>
          <p className="panel__sub">
            What has actually been loaded into this database, and what these numbers do and do not
            mean.
          </p>
        </div>
      </div>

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
          <strong>Geography is approximate.</strong> Official crime rows use the publisher's own
          block-level coordinates. Find My Car rows are normalised to a hundred-block and placed at
          a locally derived block centroid; blocks that cannot be matched stay unmapped rather than
          being guessed. Pound and storage addresses are never mapped.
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
        <li>
          <strong>The official crime feed lags.</strong> It is preliminary, refreshed daily, and
          withholds the most recent seven days, so the newest weeks are always thin.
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
    </section>
  );
}

function SourceCard({ source }: { source: MetaSource }) {
  const status = statusPresentation(source.status);
  const run = source.latestRun;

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
          <dt>Stored records</dt>
          <dd>{formatCount(source.count)}</dd>
        </div>
        <div>
          <dt>After suppression</dt>
          <dd>{formatCount(source.analyticsCount)}</dd>
        </div>
        <div>
          <dt>Loaded event dates</dt>
          <dd>{formatDateRange(source.loadedDateRange.from, source.loadedDateRange.to)}</dd>
        </div>
        <div>
          <dt>Mapped / unmapped</dt>
          <dd>
            {formatCount(source.mapped)} / {formatCount(source.unmapped)}
          </dd>
        </div>
        <div>
          <dt>No event date</dt>
          <dd>{formatCount(source.undated)}</dd>
        </div>
        <div>
          <dt>Stale observations</dt>
          <dd>
            {formatCount(source.staleCount)}
            {source.freshnessTtlSeconds
              ? ` (TTL ${Math.round(source.freshnessTtlSeconds / 3600)} h)`
              : ''}
          </dd>
        </div>
        <div>
          <dt>Last data write</dt>
          <dd>{formatUtcTimestamp(source.lastUpdated)}</dd>
        </div>
        <div>
          <dt>Last completed run</dt>
          <dd>{formatUtcTimestamp(source.lastCompletedAt)}</dd>
        </div>
      </dl>

      {source.coverage ? <p className="source-card__note">{source.coverage}</p> : null}

      {run ? (
        <p className="source-card__note">
          Latest attempt: {run.status}
          {run.reason ? ` (${run.reason.replace(/_/g, ' ')})` : ''} · started{' '}
          {formatUtcTimestamp(run.startedAt)}
          {run.pagesCommitted !== null ? ` · ${formatCount(run.pagesCommitted)} pages committed` : ''}
          {run.rowsSeen !== null ? ` · ${formatCount(run.rowsSeen)} rows processed` : ''}
          {run.pageBudget !== null ? ` · budget ${formatCount(run.pageBudget)} pages` : ''}. Rows
          processed count work done, not additional unique events.
        </p>
      ) : null}
    </li>
  );
}
