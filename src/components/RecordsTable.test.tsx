import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import RecordsTable from './RecordsTable';
import type { AtlasEvent, EventsResponse } from '../types/api';

const MOCK_EVENTS: AtlasEvent[] = [
  {
    id: '1',
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    occurredAt: '2026-09-15T12:00:00Z',
    block: '001XX N STATE ST',
    latitude: 41.884,
    longitude: -87.6278,
    locationMethod: 'source',
    description: 'MOTOR VEHICLE THEFT',
    make: null,
    year: null,
    freshness: 'not_applicable',
    lastSeenAt: null,
    overlap: 'none',
  },
  {
    id: '2',
    source: 'cpd-find-my-car',
    recordType: 'TOW',
    occurredAt: null,
    block: null,
    latitude: null,
    longitude: null,
    locationMethod: 'unmapped',
    description: 'IMPOUNDED',
    make: 'CHEV',
    year: 2018,
    freshness: 'recent_observation',
    lastSeenAt: '2026-09-28T12:00:00Z',
    overlap: 'matched_crime_case',
  },
];

const MOCK_DATA: EventsResponse = {
  total: 2,
  offset: 0,
  limit: 25,
  counting: {
    view: 'analytics',
    unit: 'source_records',
    suppressed: 0,
  },
  warnings: [],
  events: MOCK_EVENTS,
};

describe('RecordsTable', () => {
  it('renders introduction preserving ordering, single-record, missing crime fields, model-year, and unmapped facts', () => {
    const html = renderToStaticMarkup(
      <RecordsTable
        data={MOCK_DATA}
        loading={false}
        stale={false}
        error={null}
        onRetry={() => {}}
        limit={25}
        offset={0}
        onOffsetChange={() => {}}
        onLimitChange={() => {}}
        catalog={[]}
        sourceNames={{
          'chicago-crimes': 'Chicago Police Motor Vehicle Thefts',
          'cpd-find-my-car': 'Find My Car',
        }}
        onFocusRecord={() => {}}
        emptySelection={false}
      />,
    );

    // Retained introduction facts
    expect(html).toContain('Matching records');
    expect(html).toContain('Newest event date first (undated last)');
    expect(html).toContain('Each row is one source record, not a unique incident');
    expect(html).toContain('official crime reports omit vehicle make/year');
    expect(html).toContain('model year is manufacturer year (never event year)');
    expect(html).toContain('missing dates or blocks stay as recorded');

    // Crime row: vehicle make/model year omitted
    expect(html).toContain('Vehicle make/model year not published by crime source');

    // Tow row: model year vs event year distinction retained in record
    expect(html).toContain('Vehicle: Model year 2018 · CHEV (manufacturer year, not event year)');
    expect(html).toContain('No event date recorded');
    expect(html).toContain('No verified event date is available; retained undated');
    expect(html).not.toContain('Source listing carries no event date');
    expect(html).toContain('No usable occurrence block');
    expect(html).toContain('No valid published coordinates or matching hundred-block centroid');
    expect(html).toContain('Observed recently');
    expect(html).toContain('Case number also present in official theft reports');

    // Pagination
    expect(html).toContain('Showing 1–2 of 2 records');
  });
});
