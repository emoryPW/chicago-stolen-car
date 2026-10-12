import { ChevronLeft, ChevronRight, Crosshair } from 'lucide-react';
import type { AtlasEvent, EventsResponse } from '../types/api';
import type { TypeCatalogEntry } from '../lib/typeCatalog';
import { typeLabel } from '../lib/typeCatalog';
import { typeStyle } from '../lib/palette';
import { formatCount, formatEventDateTime, formatUtcTimestamp } from '../lib/format';
import { isMappable, locationMethodLabel } from '../lib/geo';
import { sourceName } from '../lib/sources';
import StateBlock from './StateBlock';

interface RecordsTableProps {
  data: EventsResponse | null;
  loading: boolean;
  stale: boolean;
  error: string | null;
  onRetry: () => void;
  limit: number;
  offset: number;
  onOffsetChange: (offset: number) => void;
  onLimitChange: (limit: number) => void;
  catalog: TypeCatalogEntry[];
  sourceNames: Record<string, string>;
  onFocusRecord: (event: AtlasEvent) => void;
  emptySelection: boolean;
  emptyReason?: string | null;
}

const PAGE_SIZES = [25, 50, 100];

const FRESHNESS_TEXT: Record<string, string> = {
  recent_observation: 'Observed recently',
  stale: 'Observation expired',
  unknown: 'No observation evidence',
  not_applicable: 'Historical record',
};

const OVERLAP_TEXT: Record<string, string> = {
  matched_crime_case: 'Case number also present in official theft reports',
  none: 'No known cross-source match',
};

export default function RecordsTable({
  data,
  loading,
  stale,
  error,
  onRetry,
  limit,
  offset,
  onOffsetChange,
  onLimitChange,
  catalog,
  sourceNames,
  onFocusRecord,
  emptySelection,
  emptyReason,
}: RecordsTableProps) {
  const total = data?.total ?? 0;
  const events = data?.events ?? [];
  const first = total === 0 ? 0 : offset + 1;
  const last = Math.min(offset + limit, total);
  const canPrev = offset > 0;
  const canNext = offset + limit < total;

  return (
    <section className="panel table-panel" aria-labelledby="records-title">
      <div className="panel__head table-panel__head">
        <div className="table-panel__intro">
          <h2 className="panel__title" id="records-title">
            Matching records
          </h2>
          <p className="panel__sub">
            Newest event date first (undated last). Each row is one source record, not a unique
            incident; official crime reports omit vehicle make/year, model year is manufacturer
            year (never event year), and missing dates or blocks stay as recorded.
          </p>
        </div>
        <label className="field field--inline">
          <span className="field__label">Rows</span>
          <select
            value={limit}
            onChange={(event) => {
              onLimitChange(Number(event.target.value));
              onOffsetChange(0);
            }}
          >
            {PAGE_SIZES.map((size) => (
              <option key={size} value={size}>
                {size}
              </option>
            ))}
          </select>
        </label>
      </div>

      {error ? (
        <StateBlock
          kind="error"
          title="Records could not be loaded"
          detail={error}
          action={
            <button type="button" className="button" onClick={onRetry}>
              Try again
            </button>
          }
        />
      ) : loading && events.length === 0 ? (
        <StateBlock kind="loading" title="Loading records…" />
      ) : events.length === 0 ? (
        <StateBlock
          kind="empty"
          title="No records match these filters"
          detail={
            emptySelection
              ? `${emptyReason ?? 'No record types are selected.'} Choose at least one option, or use a preset.`
              : 'Nothing in the loaded database matches. Try clearing the date range or the block search, and check the coverage panel for what has actually been imported.'
          }
        />
      ) : (
        // A labelled, focusable scroll region: 25 rows of cards would otherwise make a
        // ~15,000px mobile document. Nothing is truncated — the region scrolls, and it
        // is reachable by keyboard (Tab to it, then arrows/Page keys).
        <div
          className={`table-scroll table-scroll--records${stale ? ' is-stale' : ''}`}
          role="region"
          tabIndex={0}
          aria-label={`Matching records ${first} to ${last} of ${formatCount(
            total,
          )}, scrollable list`}
        >
          <table className="data-table data-table--records" role="table">
            <caption className="visually-hidden">
              Matching source records, {first} to {last} of {formatCount(total)}
            </caption>
            <thead role="rowgroup">
              <tr role="row">
                <th scope="col" role="columnheader">
                  Record type
                </th>
                <th scope="col" role="columnheader">
                  Event date
                </th>
                <th scope="col" role="columnheader">
                  Block
                </th>
                <th scope="col" role="columnheader">
                  Source
                </th>
                <th scope="col" role="columnheader">
                  Location
                </th>
                <th scope="col" role="columnheader">
                  Status
                </th>
                <th scope="col" role="columnheader">
                  <span className="visually-hidden">Map</span>
                </th>
              </tr>
            </thead>
            <tbody role="rowgroup">
              {events.map((event) => {
                const style = typeStyle(event.recordType);
                const mappable = isMappable(event.latitude, event.longitude);
                return (
                  <tr key={event.id} role="row">
                    <th scope="row" role="rowheader" data-label="Record type">
                      <span className="type-cell">
                        <span
                          className="swatch swatch--dot"
                          style={{
                            background: `var(--series-${
                              style.primary ? event.recordType.toLowerCase() : 'other'
                            })`,
                          }}
                          aria-hidden="true"
                        />
                        <span>
                          {typeLabel(event.recordType, catalog)}
                          <span className="type-cell__code">{event.recordType}</span>
                        </span>
                      </span>
                    </th>
                    <td role="cell" data-label="Event date">
                      {event.occurredAt ? (
                        formatEventDateTime(event.occurredAt)
                      ) : (
                        <>
                          <span className="muted">No event date recorded</span>
                          <span className="cell-note">
                            No verified event date is available; retained undated
                          </span>
                        </>
                      )}
                    </td>
                    <td role="cell" data-label="Block">
                      {event.block ?? (
                        <span className="muted" title="No recognizable occurrence block in source record">
                          No usable occurrence block
                        </span>
                      )}
                    </td>
                    <td role="cell" data-label="Source">
                      {sourceName(event.source, sourceNames)}
                      {event.description ? (
                        <span className="cell-note">{event.description}</span>
                      ) : null}
                      {event.make || event.year !== null ? (
                        <span className="cell-note">
                          Vehicle:{' '}
                          {[
                            event.year !== null ? `Model year ${event.year}` : null,
                            event.make ? event.make : null,
                          ]
                            .filter(Boolean)
                            .join(' · ')}{' '}
                          (manufacturer year, not event year)
                        </span>
                      ) : event.source === 'chicago-crimes' ? (
                        <span className="cell-note muted">
                          Vehicle make/model year not published by crime source
                        </span>
                      ) : (
                        <span className="cell-note muted">
                          Vehicle make/model year not recorded in source
                        </span>
                      )}
                    </td>
                    <td role="cell" data-label="Location">
                      {locationMethodLabel(event.locationMethod)}
                      {event.year !== null ? (
                        <span className="cell-note">Vehicle model year {event.year}</span>
                      ) : null}
                      {event.locationMethod === 'unmapped' ? (
                        <span className="cell-note muted">
                          No valid published coordinates or matching hundred-block centroid
                        </span>
                      ) : null}
                    </td>
                    <td role="cell" data-label="Status">
                      <span className="status-line">
                        {FRESHNESS_TEXT[event.freshness] ?? event.freshness}
                      </span>
                      {event.lastSeenAt ? (
                        <span className="cell-note">
                          Last observed by the collector {formatUtcTimestamp(event.lastSeenAt)} (an
                          import timestamp, not the event date)
                        </span>
                      ) : null}
                      {event.overlap !== 'none' ? (
                        <span className="cell-note">
                          {OVERLAP_TEXT[event.overlap] ?? event.overlap}
                        </span>
                      ) : null}
                    </td>
                    <td role="cell" data-label="Map" className="cell-action">
                      <button
                        type="button"
                        className="button button--quiet"
                        disabled={!mappable}
                        onClick={() => onFocusRecord(event)}
                        title={
                          mappable
                            ? 'Centre the map on this record'
                            : 'This record is not mapped'
                        }
                      >
                        <Crosshair size={14} aria-hidden="true" />
                        <span className="visually-hidden">
                          {mappable
                            ? `Show record on map: ${event.block ?? 'unnamed block'}`
                            : 'This record is not mapped'}
                        </span>
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <div className="pager">
        <p className="pager__status" role="status">
          {total === 0
            ? 'No records'
            : `Showing ${formatCount(first)}–${formatCount(last)} of ${formatCount(total)} records`}
        </p>
        <div className="pager__buttons">
          <button
            type="button"
            className="button button--quiet"
            disabled={!canPrev}
            onClick={() => onOffsetChange(Math.max(0, offset - limit))}
          >
            <ChevronLeft size={15} aria-hidden="true" /> Previous
          </button>
          <button
            type="button"
            className="button button--quiet"
            disabled={!canNext}
            onClick={() => onOffsetChange(offset + limit)}
          >
            Next <ChevronRight size={15} aria-hidden="true" />
          </button>
        </div>
      </div>
    </section>
  );
}
