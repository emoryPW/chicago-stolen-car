import { useCallback, useEffect, useMemo, useState } from 'react';
import AppHeader from './components/AppHeader';
import CoverageStrip from './components/CoverageStrip';
import FilterPanel from './components/FilterPanel';
import HeadlineStats from './components/HeadlineStats';
import MapPanel from './components/MapPanel';
import MethodologyPanel from './components/MethodologyPanel';
import MonthlyTrend from './components/MonthlyTrend';
import RecordsTable from './components/RecordsTable';
import WarningList from './components/WarningList';
import { useApiResource } from './hooks/useApiResource';
import { useTheme } from './hooks/useTheme';
import { DEFAULT_FILTERS, countActiveFilters, filterKey, isEmptyTypeSelection, validateFilters } from './lib/filters';
import type { Filters } from './lib/filters';
import { mergeWarnings } from './lib/format';
import { mergeTypeCatalog } from './lib/typeCatalog';
import { sourceNameMap, sumUndated } from './lib/sources';
import type { AtlasEvent, EventsResponse, MapMode, MapResponse, MetaResponse, SummaryResponse } from './types/api';
import type { FocusRequest } from './types/ui';

export default function App() {
  const { mode: themeMode, theme, setMode: setThemeMode } = useTheme();

  const [filters, setFilters] = useState<Filters>({ ...DEFAULT_FILTERS });
  const [mapMode, setMapMode] = useState<MapMode>('points');
  const [cellSize, setCellSize] = useState(0.005);
  const [limit, setLimit] = useState(25);
  const [offset, setOffset] = useState(0);
  const [focus, setFocus] = useState<FocusRequest | null>(null);
  const [filtersOpen, setFiltersOpen] = useState(false);

  // "Today" is fixed for the session so date presets stay stable between renders.
  const today = useMemo(() => new Date(), []);

  const rangeError = useMemo(() => validateFilters(filters), [filters]);
  const query = useMemo(() => filterKey(filters), [filters]);
  const emptySelection = isEmptyTypeSelection(filters.types);

  const updateFilters = useCallback((next: Filters) => {
    setFilters(next);
    setOffset(0); // a new slice always starts on the first page
  }, []);

  const meta = useApiResource<MetaResponse>('/api/meta');
  const summary = useApiResource<SummaryResponse>(rangeError ? null : `/api/summary?${query}`);
  const events = useApiResource<EventsResponse>(
    rangeError ? null : `/api/events?${query}&limit=${limit}&offset=${offset}`,
  );
  const map = useApiResource<MapResponse>(
    rangeError
      ? null
      : `/api/map?${query}&mode=${mapMode}${mapMode === 'heatmap' ? `&cell=${cellSize}` : ''}`,
  );

  const catalog = useMemo(
    () => mergeTypeCatalog(meta.data?.types, summary.data?.byType),
    [meta.data, summary.data],
  );
  const warnings = useMemo(
    () =>
      mergeWarnings(
        summary.data?.warnings,
        map.data?.warnings,
        events.data?.warnings,
        meta.data?.warnings,
      ),
    [summary.data, map.data, events.data, meta.data],
  );
  const undatedTotal = useMemo(() => sumUndated(meta.data?.sources ?? []), [meta.data]);
  const sourceNames = useMemo(() => sourceNameMap(meta.data?.sources ?? []), [meta.data]);

  useEffect(() => {
    if (!filtersOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setFiltersOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [filtersOpen]);

  const focusRecord = useCallback((event: AtlasEvent) => {
    if (event.latitude === null || event.longitude === null) return;
    setFocus({
      id: event.id,
      latitude: event.latitude,
      longitude: event.longitude,
      label: event.block ?? event.recordType,
      nonce: Date.now(),
    });
  }, []);

  return (
    <div className="app">
      <a className="skip-link" href="#main-content">
        Skip to content
      </a>

      <AppHeader
        themeMode={themeMode}
        onThemeModeChange={setThemeMode}
        filtersOpen={filtersOpen}
        onToggleFilters={() => setFiltersOpen((open) => !open)}
        activeFilterCount={countActiveFilters(filters)}
      />

      <CoverageStrip meta={meta.data} loading={meta.loading} error={meta.error} />

      <div className="layout">
        {filtersOpen ? (
          <button
            type="button"
            className="scrim"
            aria-label="Close filters"
            onClick={() => setFiltersOpen(false)}
          />
        ) : null}

        <FilterPanel
          filters={filters}
          onChange={updateFilters}
          catalog={catalog}
          sources={meta.data?.sources ?? []}
          today={today}
          open={filtersOpen}
          onClose={() => setFiltersOpen(false)}
          undatedTotal={undatedTotal}
          rangeError={rangeError}
        />

        <main className="content" id="main-content">
          {rangeError ? (
            <div className="panel">
              <p className="field-error" role="alert">
                {rangeError} Nothing was requested from the API with this range.
              </p>
            </div>
          ) : null}

          <HeadlineStats
            summary={summary.data}
            loading={summary.loading}
            stale={summary.stale}
            error={summary.error}
            onRetry={summary.reload}
            emptySelection={emptySelection}
          />

          <WarningList warnings={warnings} />

          <MapPanel
            data={map.data}
            loading={map.loading}
            stale={map.stale}
            error={map.error}
            onRetry={map.reload}
            mode={mapMode}
            onModeChange={setMapMode}
            cellSize={cellSize}
            onCellSizeChange={setCellSize}
            theme={theme}
            catalog={catalog}
            sourceNames={sourceNames}
            focus={focus}
            unmapped={summary.data?.unmapped ?? 0}
          />

          <MonthlyTrend
            monthly={summary.data?.monthly ?? []}
            undated={summary.data?.undated ?? 0}
            loading={summary.loading}
            stale={summary.stale}
            error={summary.error}
            sources={meta.data?.sources ?? []}
            filters={filters}
          />

          <RecordsTable
            data={events.data}
            loading={events.loading}
            stale={events.stale}
            error={events.error}
            onRetry={events.reload}
            limit={limit}
            offset={offset}
            onOffsetChange={setOffset}
            onLimitChange={setLimit}
            catalog={catalog}
            sourceNames={sourceNames}
            onFocusRecord={focusRecord}
            emptySelection={emptySelection}
          />

          <MethodologyPanel
            meta={meta.data}
            loading={meta.loading}
            error={meta.error}
            onRetry={meta.reload}
          />
        </main>
      </div>

      <footer className="site-footer">
        <p>
          Chicago Vehicle Atlas — an independent civic data project. Source records from the
          Chicago Data Portal and the public Chicago Police vehicle search; basemap ©{' '}
          <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">
            OpenStreetMap
          </a>{' '}
          contributors. Counts are source records, not unique incidents, and this site does not
          report current vehicle status.
        </p>
      </footer>
    </div>
  );
}
