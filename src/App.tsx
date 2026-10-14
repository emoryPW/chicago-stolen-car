import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import AnalysisPanel from './components/AnalysisPanel';
import AppHeader from './components/AppHeader';
import CoverageStrip from './components/CoverageStrip';
import FilterPanel from './components/FilterPanel';
import HeadlineStats from './components/HeadlineStats';
import MapPanel from './components/MapPanel';
import MethodologyPanel from './components/MethodologyPanel';
import PeriodNavigator from './components/PeriodNavigator';
import RecentCpdStatus from './components/RecentCpdStatus';
import RecordsTable from './components/RecordsTable';
import WarningList from './components/WarningList';
import { useApiResource } from './hooks/useApiResource';
import { useChicagoToday } from './hooks/useChicagoToday';
import { useRecentRefresh } from './hooks/useRecentRefresh';
import { useTheme } from './hooks/useTheme';
import {
  DEFAULT_FILTERS,
  activeFilterChips,
  applyAreaScheme,
  applyAreasFilter,
  applyRecentWindow,
  countActiveFilters,
  describeEmptySelection,
  filterKey,
  isEmptySelection,
  matchesRecentWindow,
  rollRecentWindow,
  validateFilters,
} from './lib/filters';
import type { Filters } from './lib/filters';
import type { RecentDays } from './lib/dates';
import { recentWindow } from './lib/dates';
import { mergeWarnings } from './lib/format';
import { DEFAULT_ZOOM, clampMapZoom, resolveClusterForAnchor } from './lib/geo';
import type { ColorScaleMode } from './lib/palette';
import { findCpdSource, modeForRecentWindow } from './lib/recent';
import { mergeSourceCatalog, sourceNameMap, sumUndated } from './lib/sources';
import { mergeTypeCatalog } from './lib/typeCatalog';
import type {
  AnalysisResponse,
  AtlasEvent,
  EventsResponse,
  GeographyResponse,
  GeographyScheme,
  MapCluster,
  MapMode,
  MapResponse,
  MetaResponse,
  SummaryResponse,
} from './types/api';
import type { FocusRequest } from './types/ui';

export default function App() {
  const { mode: themeMode, theme, setMode: setThemeMode } = useTheme();

  const [filters, setFilters] = useState<Filters>({ ...DEFAULT_FILTERS });
  const [mapMode, setMapMode] = useState<MapMode>('districts');
  const [boundaryScheme, setBoundaryScheme] = useState<GeographyScheme>('police');
  const [colorScale, setColorScale] = useState<ColorScaleMode>('percentile');
  const [mapZoom, setMapZoom] = useState<number>(DEFAULT_ZOOM);
  const [cellSize, setCellSize] = useState(0.005);
  const [limit, setLimit] = useState(25);
  const [offset, setOffset] = useState(0);
  const [focus, setFocus] = useState<FocusRequest | null>(null);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [methodologyOpen, setMethodologyOpen] = useState(false);
  const filterTriggerRef = useRef<HTMLButtonElement>(null);

  // Chicago calendar day; changes only at Chicago midnight so presets stay stable between renders.
  const today = useChicagoToday();
  // Explicit rolling-window intent (CPD only). Null whenever dates or sources were set otherwise.
  const [recentDays, setRecentDays] = useState<RecentDays | null>(null);

  const rangeError = useMemo(() => validateFilters(filters), [filters]);
  const query = useMemo(() => filterKey(filters), [filters]);
  const emptySelection = isEmptySelection(filters);
  const emptyReason = useMemo(() => describeEmptySelection(filters), [filters]);

  const updateFilters = useCallback((next: Filters) => {
    setFilters(next);
    // Unrelated edits that leave the same window and CPD-only scope keep the rolling intent.
    setRecentDays((current) =>
      current !== null && matchesRecentWindow(next, current, today) ? current : null,
    );
    if (next.areaScheme && next.areaScheme !== boundaryScheme) {
      setBoundaryScheme(next.areaScheme);
    }
    setOffset(0);
    setFocus(null);
  }, [boundaryScheme, today]);

  const handleRecentWindow = useCallback(
    (days: RecentDays) => {
      setFilters((current) => applyRecentWindow(current, days, today));
      setRecentDays(days);
      setMapMode((current) => modeForRecentWindow(current));
      setOffset(0);
      setFocus(null);
    },
    [today],
  );

  // Roll an active window forward at Chicago midnight; manual ranges are never overwritten.
  useEffect(() => {
    if (recentDays === null) return;
    const rolled = rollRecentWindow(filters, recentDays, today);
    if (rolled === null) {
      setRecentDays(null);
    } else if (rolled !== filters) {
      setFilters(rolled);
      setOffset(0);
    }
  }, [today, recentDays, filters]);

  const handleModeChange = useCallback((nextMode: MapMode) => {
    setMapMode(nextMode);
    setFocus(null);
  }, []);

  const handleBoundarySchemeChange = useCallback(
    (nextScheme: GeographyScheme) => {
      setBoundaryScheme(nextScheme);
      setFilters((current) => applyAreaScheme(current, nextScheme));
      setOffset(0);
      setFocus(null);
    },
    [],
  );

  const handleApplyAreas = useCallback(
    (nextAreas: readonly string[] | null, scheme: GeographyScheme) => {
      setBoundaryScheme(scheme);
      setFilters((current) => applyAreasFilter(current, nextAreas, scheme));
      setOffset(0);
      setFocus(null);
    },
    [],
  );

  const handleZoomChange = useCallback((nextZoom: number) => {
    setMapZoom((current) => {
      const clamped = clampMapZoom(nextZoom);
      return current === clamped ? current : clamped;
    });
  }, []);

  // Fetch immutable official geography catalog once per boundary scheme
  const [cachedGeography, setCachedGeography] = useState<
    Partial<Record<GeographyScheme, GeographyResponse>>
  >({});
  const [geoEpoch, setGeoEpoch] = useState<Record<GeographyScheme, number>>({
    police: 0,
    community: 0,
  });

  const activeEpoch = geoEpoch[boundaryScheme] ?? 0;
  const activeGeoCached = cachedGeography[boundaryScheme] ?? null;
  const geoUrl = activeGeoCached
    ? null
    : `/api/geography?scheme=${boundaryScheme}${activeEpoch > 0 ? `&retry=${activeEpoch}` : ''}`;
  const geoResource = useApiResource<GeographyResponse>(geoUrl);

  useEffect(() => {
    if (
      geoUrl !== null &&
      !geoResource.loading &&
      !geoResource.stale &&
      !geoResource.error &&
      geoResource.data &&
      geoResource.responseUrl === geoUrl &&
      geoResource.data.scheme === boundaryScheme
    ) {
      setCachedGeography((prev) => ({
        ...prev,
        [boundaryScheme]: geoResource.data!,
      }));
    }
  }, [
    geoUrl,
    geoResource.loading,
    geoResource.stale,
    geoResource.error,
    geoResource.data,
    geoResource.responseUrl,
    boundaryScheme,
  ]);

  const freshGeoData =
    geoUrl !== null &&
    !geoResource.loading &&
    !geoResource.stale &&
    !geoResource.error &&
    geoResource.responseUrl === geoUrl &&
    geoResource.data?.scheme === boundaryScheme
      ? geoResource.data
      : null;

  const currentGeography = activeGeoCached ?? freshGeoData;
  const currentGeographyLoading = !activeGeoCached && geoResource.loading;
  const currentGeographyError = !activeGeoCached ? geoResource.error : null;

  const handleRetryGeography = useCallback(() => {
    setCachedGeography((prev) => {
      const next = { ...prev };
      delete next[boundaryScheme];
      return next;
    });
    setGeoEpoch((prev) => ({
      ...prev,
      [boundaryScheme]: (prev[boundaryScheme] ?? 0) + 1,
    }));
    geoResource.reload();
  }, [boundaryScheme, geoResource]);

  const meta = useApiResource<MetaResponse>('/api/meta');
  const summary = useApiResource<SummaryResponse>(rangeError ? null : `/api/summary?${query}`);
  const analysis = useApiResource<AnalysisResponse>(rangeError ? null : `/api/analysis?${query}`);
  const events = useApiResource<EventsResponse>(
    rangeError ? null : `/api/events?${query}&limit=${limit}&offset=${offset}`,
  );
  const mapUrl = useMemo(() => {
    if (rangeError) return null;
    if (mapMode === 'districts') {
      return `/api/map?${query}&mode=districts&scheme=${boundaryScheme}`;
    }
    if (mapMode === 'clusters') {
      return `/api/map?${query}&mode=clusters&zoom=${mapZoom}`;
    }
    if (mapMode === 'heatmap') {
      return `/api/map?${query}&mode=heatmap&cell=${cellSize}`;
    }
    return `/api/map?${query}&mode=points`;
  }, [rangeError, query, mapMode, boundaryScheme, mapZoom, cellSize]);
  const map = useApiResource<MapResponse>(mapUrl);

  useRecentRefresh(recentDays !== null && !rangeError, [meta, summary, analysis, events, map]);

  // When this page last finished reading the local meta endpoint (a local read, not a source refresh).
  const [localReadAt, setLocalReadAt] = useState<Date | null>(null);
  useEffect(() => {
    if (meta.data) setLocalReadAt(new Date());
  }, [meta.data]);
  const recentRange = recentDays !== null ? recentWindow(recentDays, today) : null;

  const extraCodes = useMemo(() => {
    const codes = new Set<string>(filters.types ?? []);
    for (const row of analysis.data?.composition ?? []) {
      codes.add(row.recordType);
    }
    return Array.from(codes);
  }, [filters.types, analysis.data]);

  const catalog = useMemo(
    () => mergeTypeCatalog(meta.data?.types, summary.data?.byType, extraCodes),
    [meta.data, summary.data, extraCodes],
  );
  const sourceCatalog = useMemo(
    () => mergeSourceCatalog(meta.data?.sources, summary.data?.bySource),
    [meta.data, summary.data],
  );
  const warnings = useMemo(
    () =>
      mergeWarnings(
        summary.data?.warnings,
        analysis.data?.warnings,
        map.data?.warnings,
        events.data?.warnings,
        meta.data?.warnings,
      ),
    [summary.data, analysis.data, map.data, events.data, meta.data],
  );
  const undatedTotal = useMemo(
    () => sumUndated(meta.data?.sources ?? [], filters),
    [meta.data, filters],
  );
  const sourceNames = useMemo(() => sourceNameMap(meta.data?.sources ?? []), [meta.data]);
  const areaNames = useMemo(() => {
    const names: Record<string, string> = {};
    for (const feat of currentGeography?.features ?? []) {
      names[feat.id] = feat.name;
    }
    for (const area of map.data?.areas ?? []) {
      if (!names[area.id] && area.name) {
        names[area.id] = area.name;
      }
    }
    return names;
  }, [currentGeography, map.data]);

  const chips = useMemo(
    () => activeFilterChips(filters, { catalog, sourceNames, areaNames }),
    [filters, catalog, sourceNames, areaNames],
  );

  const focusNonceRef = useRef(0);

  useEffect(() => {
    if (rangeError || map.error) {
      setFocus(null);
      return;
    }

    // Obsolete focus after scope changes
    if (focus && focus.scopeKey && focus.scopeKey !== query) {
      setFocus(null);
      return;
    }

    if (map.data !== null && !map.loading && !map.stale) {
      if (map.data.total === 0) {
        setFocus(null);
        return;
      }

      if (mapMode === 'clusters' && focus && focus.cellSize !== undefined) {
        const clusters = map.data.clusters ?? [];
        const anchorLat = focus.anchorLat ?? focus.latitude;
        const anchorLng = focus.anchorLng ?? focus.longitude;
        const resolved = resolveClusterForAnchor(
          clusters,
          anchorLat,
          anchorLng,
          map.data.cellSize ?? 0.01,
          focus.anchorCellSize ?? focus.cellSize,
        );

        if (!resolved) {
          setFocus(null);
        } else if (
          resolved.key !== focus.id ||
          resolved.latitude !== focus.latitude ||
          resolved.longitude !== focus.longitude ||
          (map.data.cellSize ?? 0.01) !== focus.cellSize
        ) {
          // Same-scope resolution change: update selection in place without replaying viewport movement (same nonce)
          setFocus((current) =>
            current
              ? {
                  ...current,
                  id: resolved.key,
                  latitude: resolved.latitude,
                  longitude: resolved.longitude,
                  cellSize: map.data?.cellSize ?? 0.01,
                  label: `${resolved.latitude.toFixed(4)}, ${resolved.longitude.toFixed(4)}`,
                }
              : null,
          );
        }
      }
    }
  }, [rangeError, map.error, map.data, map.loading, map.stale, mapMode, query, focus]);

  const focusRecord = useCallback(
    (event: AtlasEvent) => {
      if (rangeError || !events.data || events.loading || events.stale || events.error) return;
      if (event.latitude === null || event.longitude === null) return;
      if (!events.data.events.some((item) => item.id === event.id)) return;
      focusNonceRef.current += 1;
      setFocus({
        id: event.id,
        latitude: event.latitude,
        longitude: event.longitude,
        anchorLat: event.latitude,
        anchorLng: event.longitude,
        scopeKey: query,
        label: event.block ?? event.recordType,
        nonce: Date.now() * 1000 + (focusNonceRef.current % 1000),
      });
    },
    [rangeError, events.data, events.loading, events.stale, events.error, query],
  );

  const focusArea = useCallback(
    (cluster: MapCluster, clusterCellSize: number) => {
      if (
        rangeError ||
        !map.data ||
        map.loading ||
        map.stale ||
        map.error ||
        map.data.mode !== mapMode
      ) {
        return;
      }
      focusNonceRef.current += 1;
      setFocus({
        id: cluster.key,
        latitude: cluster.latitude,
        longitude: cluster.longitude,
        anchorLat: cluster.latitude,
        anchorLng: cluster.longitude,
        anchorCellSize: clusterCellSize,
        scopeKey: query,
        label: `${cluster.latitude.toFixed(4)}, ${cluster.longitude.toFixed(4)}`,
        cellSize: clusterCellSize,
        nonce: Date.now() * 1000 + (focusNonceRef.current % 1000),
      });
    },
    [rangeError, map.data, map.loading, map.stale, map.error, mapMode, query],
  );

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
        filterTriggerRef={filterTriggerRef}
      />

      <div className="layout">
        <FilterPanel
          filters={filters}
          onChange={updateFilters}
          catalog={catalog}
          sources={meta.data?.sources ?? []}
          sourceCatalog={sourceCatalog}
          today={today}
          open={filtersOpen}
          onClose={() => setFiltersOpen(false)}
          undatedTotal={undatedTotal}
          rangeError={rangeError}
          triggerRef={filterTriggerRef}
          geographyFeatures={currentGeography?.features ?? []}
          boundaryScheme={boundaryScheme}
          onBoundarySchemeChange={handleBoundarySchemeChange}
        />

        <main className="content" id="main-content">
          {rangeError ? (
            <div className="panel">
              <p className="field-error" role="alert">
                {rangeError} Nothing was requested from the API with this range.
              </p>
            </div>
          ) : null}

          <div className="overview-stack">
            <HeadlineStats
              summary={summary.data}
              loading={summary.loading}
              stale={summary.stale}
              error={summary.error}
              onRetry={summary.reload}
              emptySelection={emptySelection}
              emptyReason={emptyReason}
              chips={chips}
              onChangeFilters={updateFilters}
            />

            <CoverageStrip
              meta={meta.data}
              loading={meta.loading}
              error={meta.error}
              onOpenMethodology={() => setMethodologyOpen(true)}
            />

            <WarningList warnings={warnings} compact />

            <PeriodNavigator
              filters={filters}
              onChange={updateFilters}
              dateRangeFrom={meta.data?.dateRange.from}
              dateRangeTo={meta.data?.dateRange.to}
              referenceYear={Number(today.slice(0, 4))}
              recentDays={recentDays}
              onRecentWindow={handleRecentWindow}
              today={today}
            />
          </div>

          <MapPanel
            data={map.data}
            loading={map.loading}
            stale={map.stale}
            error={map.error}
            onRetry={map.reload}
            mode={mapMode}
            onModeChange={handleModeChange}
            boundaryScheme={boundaryScheme}
            onBoundarySchemeChange={handleBoundarySchemeChange}
            colorScale={colorScale}
            onColorScaleChange={setColorScale}
            geography={currentGeography}
            geographyLoading={currentGeographyLoading}
            geographyError={currentGeographyError}
            onRetryGeography={handleRetryGeography}
            selectedAreaIds={filters.areas}
            selectedAreaScheme={filters.areaScheme ?? boundaryScheme}
            onApplyAreas={handleApplyAreas}
            zoom={mapZoom}
            onZoomChange={handleZoomChange}
            cellSize={cellSize}
            onCellSizeChange={setCellSize}
            theme={theme}
            catalog={catalog}
            sourceNames={sourceNames}
            focus={focus}
            onFocusArea={focusArea}
            onClearFocus={() => setFocus(null)}
            bbox={filters.bbox}
            onApplyBbox={(nextBbox) => updateFilters({ ...filters, bbox: nextBbox })}
            unmapped={summary.data?.unmapped ?? 0}
            emptySelection={emptySelection}
            emptyReason={emptyReason}
          />

          {recentDays !== null && recentRange ? (
            <RecentCpdStatus
              days={recentDays}
              from={recentRange.from}
              to={recentRange.to}
              source={findCpdSource(meta.data?.sources)}
              metaLoading={meta.loading}
              metaError={meta.error}
              selectedTotal={summary.loading || !summary.data ? null : summary.data.total}
              mapMode={mapMode}
              boundaryScheme={boundaryScheme}
              localReadAt={localReadAt}
            />
          ) : null}

          <AnalysisPanel
            data={analysis.data}
            loading={analysis.loading}
            stale={analysis.stale}
            error={analysis.error}
            responseUrl={analysis.responseUrl}
            onRetry={analysis.reload}
            sources={meta.data?.sources ?? []}
            sourceNames={sourceNames}
            catalog={catalog}
            filters={filters}
            theme={theme}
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
            emptyReason={emptyReason}
          />

          <MethodologyPanel
            meta={meta.data}
            loading={meta.loading}
            error={meta.error}
            onRetry={meta.reload}
            open={methodologyOpen}
            onOpenChange={setMethodologyOpen}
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
