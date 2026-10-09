import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as L from 'leaflet';
import { ChevronLeft, ChevronRight, CircleDot, Crosshair, Layers, MapPin } from 'lucide-react';
import type { MapCluster, MapMode, MapResponse } from '../types/api';
import type { FocusRequest } from '../types/ui';
import type { ResolvedTheme } from '../hooks/useTheme';
import type { TypeCatalogEntry } from '../lib/typeCatalog';
import {
  PRIMARY_TYPE_CODES,
  heatBucketIndex,
  heatBuckets,
  heatLegend,
  heatRamp,
  typeColor,
  typeStyle,
} from '../lib/palette';
import {
  CHICAGO_CENTER,
  DEFAULT_ZOOM,
  UNMAPPED_REASONS,
  boundsOf,
  canFitClusterLabel,
  cellBounds,
  cellCenter,
  clusterBubbleRadius,
  clusterHaloRadius,
  clusterHitRadius,
  clusterSizeLegend,
  createZoomReporter,
  describeCellSize,
  groupByPosition,
  locationMethodLabel,
  markerRadius,
} from '../lib/geo';
import {
  clusterPopupRows,
  clusterPopupTitle,
  clusterPrimaryType,
  describeClusterMap,
  describePointSample,
  formatAreaShare,
  groupPopupRows,
  groupPopupTitle,
  isMixedGroup,
  positionIsDrawn,
} from '../lib/mapSample';
import { formatCount, formatEventDate } from '../lib/format';
import { sourceName } from '../lib/sources';
import { typeLabel } from '../lib/typeCatalog';
import StateBlock from './StateBlock';

interface MapPanelProps {
  data: MapResponse | null;
  loading: boolean;
  stale: boolean;
  error: string | null;
  onRetry: () => void;
  mode: MapMode;
  onModeChange: (mode: MapMode) => void;
  zoom?: number;
  onZoomChange?: (zoom: number) => void;
  cellSize: number;
  onCellSizeChange: (size: number) => void;
  theme: ResolvedTheme;
  catalog: TypeCatalogEntry[];
  sourceNames: Record<string, string>;
  focus: FocusRequest | null;
  onFocusArea?: (cluster: MapCluster, cellSize: number) => void;
  unmapped: number;
  emptySelection?: boolean;
  emptyReason?: string | null;
}

const SURFACE: Record<ResolvedTheme, string> = { light: '#fcfcfb', dark: '#1a1a19' };
const CELL_CHOICES = [0.002, 0.005, 0.01, 0.02, 0.05];
/** Mirrors --ink-2: the hollow ring that marks a position holding several record types in Points mode. */
const MIXED_RING: Record<ResolvedTheme, string> = { light: '#52514e', dark: '#c3c2b7' };
/** Neutral fill for mixed-type area bubbles in Areas mode. */
const MIXED_AREA_FILL: Record<ResolvedTheme, string> = { light: '#636b74', dark: '#7c8691' };
const AREA_PAGE_SIZE = 10;

/** Popups are built as DOM nodes: block text and source names are untrusted data. */
function buildPopup(title: string, rows: [string, string][]): HTMLElement {
  const root = document.createElement('div');
  root.className = 'map-popup';

  const heading = document.createElement('p');
  heading.className = 'map-popup__title';
  heading.textContent = title;
  root.appendChild(heading);

  const list = document.createElement('dl');
  list.className = 'map-popup__rows';
  for (const [label, value] of rows) {
    const dt = document.createElement('dt');
    dt.textContent = label;
    const dd = document.createElement('dd');
    dd.textContent = value;
    list.appendChild(dt);
    list.appendChild(dd);
  }
  root.appendChild(list);
  return root;
}

function buildClusterLabelIcon(labelText: string): L.DivIcon {
  const span = document.createElement('span');
  span.className = 'cluster-label__text';
  span.textContent = labelText;
  return L.divIcon({
    className: 'cluster-label',
    html: span,
    iconSize: [0, 0],
  });
}

export default function MapPanel({
  data,
  loading,
  stale,
  error,
  onRetry,
  mode,
  onModeChange,
  zoom = DEFAULT_ZOOM,
  onZoomChange,
  cellSize,
  onCellSizeChange,
  theme,
  catalog,
  sourceNames,
  focus,
  onFocusArea,
  unmapped,
  emptySelection = false,
  emptyReason = null,
}: MapPanelProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const clustersLayer = useRef<L.LayerGroup | null>(null);
  const pointsLayer = useRef<L.LayerGroup | null>(null);
  const cellsLayer = useRef<L.LayerGroup | null>(null);
  const focusLayer = useRef<L.LayerGroup | null>(null);
  const focusRenderer = useRef<L.SVG | null>(null);
  const clusterHitMarkers = useRef<Map<string, L.CircleMarker>>(new Map());
  const hasFitted = useRef(false);
  const consumedFocusNonceRef = useRef<number | null>(null);
  const onZoomChangeRef = useRef(onZoomChange);
  onZoomChangeRef.current = onZoomChange;
  const zoomReporterRef = useRef(
    createZoomReporter((nextZoom) => {
      onZoomChangeRef.current?.(nextZoom);
    }, DEFAULT_ZOOM),
  );

  const reportCurrentZoom = useCallback((targetMap: L.Map | null = mapRef.current) => {
    if (!targetMap) return;
    zoomReporterRef.current.report(targetMap.getZoom());
  }, []);

  const isInteractive = Boolean(data && !loading && !stale && !error && data.mode === mode);

  const [areaOffset, setAreaOffset] = useState(0);

  useEffect(() => {
    setAreaOffset(0);
  }, [data, stale, error, mode]);

  const activeCellSize = data?.cellSize ?? (mode === 'clusters' ? 0.01 : cellSize);
  const maxCellCount = useMemo(
    () => (data?.cells ?? []).reduce((max, cell) => Math.max(max, cell.count), 0),
    [data],
  );
  const legend = useMemo(() => heatLegend(maxCellCount, theme), [maxCellCount, theme]);

  const clusters = useMemo(
    () => (data && !error && data.mode === 'clusters' ? (data.clusters ?? []) : []),
    [data, error],
  );
  const orderedClusters = useMemo(
    () => [...clusters].sort((a, b) => b.count - a.count || a.key.localeCompare(b.key)),
    [clusters],
  );
  const maxClusterCount = useMemo(
    () => clusters.reduce((max, cluster) => Math.max(max, cluster.count), 0),
    [clusters],
  );
  const sizeLegend = useMemo(() => clusterSizeLegend(maxClusterCount), [maxClusterCount]);
  const hasMixedCluster = useMemo(
    () => clusters.some((cluster) => clusterPrimaryType(cluster) === null),
    [clusters],
  );

  // Records on one exact coordinate become one marker in Points mode.
  const groups = useMemo(
    () => (data && !error && data.mode === 'points' ? groupByPosition(data.points) : []),
    [data, error],
  );
  const hasMixedGroup = useMemo(() => groups.some((group) => isMixedGroup(group.items)), [groups]);

  // --- map instance -------------------------------------------------------
  useEffect(() => {
    const element = containerRef.current;
    if (!element || mapRef.current) return;

    const map = L.map(element, {
      center: CHICAGO_CENTER,
      zoom: DEFAULT_ZOOM,
      preferCanvas: true,
      zoomControl: true,
      worldCopyJump: false,
    });

    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution:
        '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> contributors',
    }).addTo(map);

    cellsLayer.current = L.layerGroup().addTo(map);
    clustersLayer.current = L.layerGroup().addTo(map);
    pointsLayer.current = L.layerGroup().addTo(map);
    focusRenderer.current = L.svg().addTo(map);
    focusLayer.current = L.layerGroup().addTo(map);
    mapRef.current = map;
    zoomReporterRef.current.reset(map.getZoom());

    const handleZoomEnd = () => {
      zoomReporterRef.current.report(map.getZoom());
    };
    map.on('zoomend', handleZoomEnd);

    // Keep the canvas correct when the layout reflows (sidebar sheet, rotation).
    const observer =
      typeof ResizeObserver === 'undefined'
        ? null
        : new ResizeObserver(() => map.invalidateSize({ animate: false }));
    observer?.observe(element);

    return () => {
      map.off('zoomend', handleZoomEnd);
      observer?.disconnect();
      map.remove();
      hasFitted.current = false;
      consumedFocusNonceRef.current = null;
      zoomReporterRef.current.reset(DEFAULT_ZOOM);
      mapRef.current = null;
      clustersLayer.current = null;
      pointsLayer.current = null;
      cellsLayer.current = null;
      focusLayer.current = null;
      focusRenderer.current = null;
      clusterHitMarkers.current.clear();
    };
  }, []);

  // --- areas (clusters) ---------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    const layer = clustersLayer.current;
    if (!layer) return;
    if (!isInteractive) {
      map?.closePopup();
      focusLayer.current?.clearLayers();
    }
    layer.clearLayers();
    clusterHitMarkers.current.clear();
    if (!data || error || mode !== 'clusters' || data.mode !== 'clusters') return;

    const labeledCoords: { lat: number; lng: number }[] = [];
    const minLabelSeparation = Math.max(activeCellSize * 1.35, 0.012);

    for (const cluster of orderedClusters) {
      const visibleRadius = clusterBubbleRadius(cluster.count, maxClusterCount);
      const haloRadius = clusterHaloRadius(visibleRadius);
      const hitRadius = clusterHitRadius(visibleRadius);
      const primaryType = clusterPrimaryType(cluster);
      const fillColor = primaryType ? typeColor(primaryType, theme) : MIXED_AREA_FILL[theme];

      if (haloRadius > 0) {
        const halo = L.circleMarker([cluster.latitude, cluster.longitude], {
          radius: haloRadius,
          stroke: false,
          fillColor,
          fillOpacity: 0.16,
          interactive: false,
        });
        layer.addLayer(halo);
      }

      const bubble = L.circleMarker([cluster.latitude, cluster.longitude], {
        radius: visibleRadius,
        weight: 1.5,
        color: SURFACE[theme],
        opacity: 0.96,
        fillColor,
        fillOpacity: 0.86,
        interactive: false,
      });
      layer.addLayer(bubble);

      const formattedCount = formatCount(cluster.count);
      const tooCloseToExistingLabel = labeledCoords.some(
        (coord) =>
          Math.hypot(coord.lat - cluster.latitude, coord.lng - cluster.longitude) <
          minLabelSeparation,
      );
      if (!tooCloseToExistingLabel && canFitClusterLabel(visibleRadius, formattedCount)) {
        labeledCoords.push({ lat: cluster.latitude, lng: cluster.longitude });
        const labelMarker = L.marker([cluster.latitude, cluster.longitude], {
          icon: buildClusterLabelIcon(formattedCount),
          interactive: false,
          keyboard: false,
        });
        layer.addLayer(labelMarker);
      }

      if (isInteractive) {
        const hitTarget = L.circleMarker([cluster.latitude, cluster.longitude], {
          radius: hitRadius,
          stroke: false,
          fillColor: '#000',
          fillOpacity: 0.001,
          interactive: true,
        });
        const buildClusterNode = () =>
          buildPopup(
            clusterPopupTitle(cluster.count),
            clusterPopupRows(
              cluster,
              activeCellSize,
              data.requestedCellSize,
              data.coarsened,
              catalog,
              sourceNames,
            ),
          );
        hitTarget.bindPopup(buildClusterNode);
        hitTarget.bindTooltip(buildClusterNode, { direction: 'top', opacity: 1 });
        layer.addLayer(hitTarget);
        clusterHitMarkers.current.set(cluster.key, hitTarget);
      }
    }
  }, [
    data,
    isInteractive,
    error,
    mode,
    orderedClusters,
    maxClusterCount,
    activeCellSize,
    theme,
    catalog,
    sourceNames,
  ]);

  // --- points -------------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    const layer = pointsLayer.current;
    if (!layer) return;
    if (!isInteractive) {
      map?.closePopup();
      focusLayer.current?.clearLayers();
    }
    layer.clearLayers();
    if (!data || error || mode !== 'points' || data.mode !== 'points') return;

    const ordered = [...groups].sort((a, b) => b.items.length - a.items.length);
    for (const group of ordered) {
      const first = group.items[0];
      const mixed = isMixedGroup(group.items);
      const r = markerRadius(group.items.length);
      const primaryColor = typeColor(first.recordType, theme);

      if (group.items.length > 1) {
        const halo = L.circleMarker([group.latitude, group.longitude], {
          radius: r + 3,
          stroke: false,
          fillColor: mixed ? MIXED_RING[theme] : primaryColor,
          fillOpacity: 0.16,
          interactive: false,
        });
        layer.addLayer(halo);
      }

      const marker = L.circleMarker([group.latitude, group.longitude], {
        radius: r,
        weight: mixed ? 3 : 2,
        color: mixed ? MIXED_RING[theme] : SURFACE[theme],
        opacity: 1,
        fillColor: mixed ? SURFACE[theme] : primaryColor,
        fillOpacity: 0.9,
        interactive: isInteractive,
      });
      if (isInteractive) {
        marker.bindPopup(() =>
          group.items.length === 1
            ? buildPopup(`${typeLabel(first.recordType, catalog)} (${first.recordType})`, [
                ['Event date', formatEventDate(first.occurredAt)],
                ['Block', first.block ?? 'Not published'],
                ['Source', sourceName(first.source, sourceNames)],
                ['Location', locationMethodLabel(first.locationMethod)],
              ])
            : buildPopup(
                groupPopupTitle(group.items.length, data.truncated),
                groupPopupRows(group.items, catalog, sourceNames),
              ),
        );
      }
      layer.addLayer(marker);
    }
  }, [data, isInteractive, error, mode, groups, theme, catalog, sourceNames]);

  // --- heat grid ----------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    const layer = cellsLayer.current;
    if (!layer) return;
    if (!isInteractive) {
      map?.closePopup();
      focusLayer.current?.clearLayers();
    }
    layer.clearLayers();
    if (!data || error || mode !== 'heatmap' || data.mode !== 'heatmap') return;

    const buckets = heatBuckets(maxCellCount);
    const colors = heatRamp(buckets.length, theme);

    for (const cell of data.cells) {
      const index = heatBucketIndex(cell.count, buckets);
      const rectangle = L.rectangle(cellBounds(cell, activeCellSize), {
        stroke: false,
        fillColor: colors[index] ?? colors[colors.length - 1],
        fillOpacity: 0.72,
        interactive: isInteractive,
      });
      if (isInteractive) {
        const [lat, lng] = cellCenter(cell);
        rectangle.bindTooltip(
          buildPopup(`${formatCount(cell.count)} records in this cell`, [
            ['Cell centre', `${lat.toFixed(4)}, ${lng.toFixed(4)}`],
            ['Cell size', `${activeCellSize}°`],
          ]),
          { direction: 'top', opacity: 1 },
        );
      }
      layer.addLayer(rectangle);
    }
  }, [data, isInteractive, error, mode, theme, activeCellSize, maxCellCount]);

  const currentItemsForBounds = useCallback((response: MapResponse | null) => {
    if (!response) return [];
    if (response.mode === 'clusters') return response.clusters ?? [];
    if (response.mode === 'points') return response.points;
    return response.cells;
  }, []);

  const nothingToDraw =
    data !== null &&
    (data.mode === 'clusters'
      ? (data.clusters ?? []).length === 0
      : data.mode === 'points'
        ? data.points.length === 0
        : data.cells.length === 0);

  const hasCurrentBounds = useMemo(
    () => (isInteractive && data ? boundsOf(currentItemsForBounds(data)) !== null : false),
    [isInteractive, data, currentItemsForBounds],
  );

  // --- first fit ----------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !isInteractive || !data || hasFitted.current) return;
    const bounds = boundsOf(currentItemsForBounds(data));
    if (!bounds) return;
    hasFitted.current = true;
    map.fitBounds(bounds, { padding: [24, 24], maxZoom: 15 });
    reportCurrentZoom(map);
  }, [data, isInteractive, currentItemsForBounds, reportCurrentZoom]);

  // --- focus viewport movement (consumed once per request) ----------------
  useEffect(() => {
    if (!focus) {
      consumedFocusNonceRef.current = null;
      return;
    }
    if (consumedFocusNonceRef.current === focus.nonce) return;
    const map = mapRef.current;
    if (!map || !isInteractive || nothingToDraw) return;
    if (focus.cellSize && mode !== 'clusters') return;

    consumedFocusNonceRef.current = focus.nonce;
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    map.setView(
      [focus.latitude, focus.longitude],
      Math.max(map.getZoom(), focus.cellSize ? 14 : 16),
      {
        animate: !reduceMotion,
      },
    );
    reportCurrentZoom(map);

    containerRef.current?.scrollIntoView({
      behavior: reduceMotion ? 'auto' : 'smooth',
      block: 'nearest',
    });
  }, [focus, isInteractive, nothingToDraw, mode, reportCurrentZoom]);

  // --- focus presentation (ring, cell bounds, popup when current) ---------
  useEffect(() => {
    const layer = focusLayer.current;
    if (!layer) return;
    layer.clearLayers();
    if (!focus || !isInteractive || nothingToDraw) return;
    if (focus.cellSize && mode !== 'clusters') return;

    const strokeColor = theme === 'dark' ? '#3987e5' : '#1c5cab';

    if (focus.cellSize && focus.cellSize > 0) {
      const box = L.rectangle(cellBounds(focus, focus.cellSize), {
        renderer: focusRenderer.current ?? undefined,
        weight: 2,
        color: strokeColor,
        dashArray: '4 4',
        fill: false,
        interactive: false,
      });
      layer.addLayer(box);
    }

    const marker = L.circleMarker([focus.latitude, focus.longitude], {
      renderer: focusRenderer.current ?? undefined,
      radius: 13,
      weight: 3,
      color: strokeColor,
      fill: false,
      interactive: false,
      className: 'focus-ring',
    });

    if (
      mode === 'points' &&
      !focus.cellSize &&
      !positionIsDrawn(groups, focus.latitude, focus.longitude)
    ) {
      marker.bindTooltip(
        'This record is not among the markers drawn; the ring marks its position.',
        {
          permanent: true,
          direction: 'top',
          opacity: 1,
        },
      );
    }
    layer.addLayer(marker);

    const hitMarker = clusterHitMarkers.current.get(focus.id);
    hitMarker?.openPopup();
  }, [focus, isInteractive, nothingToDraw, mode, theme, groups, data]);

  const fitToResults = () => {
    const map = mapRef.current;
    if (!map || !isInteractive || !data) return;
    const bounds = boundsOf(currentItemsForBounds(data));
    if (!bounds) return;
    map.fitBounds(bounds, { padding: [24, 24], maxZoom: 15 });
    reportCurrentZoom(map);
  };

  const handleShowArea = (cluster: MapCluster) => {
    if (!isInteractive) return;
    if (onFocusArea) {
      onFocusArea(cluster, activeCellSize);
      return;
    }
    const map = mapRef.current;
    if (!map) return;
    map.setView([cluster.latitude, cluster.longitude], Math.max(map.getZoom(), 14), {
      animate: !window.matchMedia('(prefers-reduced-motion: reduce)').matches,
    });
    reportCurrentZoom(map);
    clusterHitMarkers.current.get(cluster.key)?.openPopup();
  };

  const mappedTotal = data?.total ?? 0;

  const effectiveAreaOffset = isInteractive ? areaOffset : 0;
  const areaTotal = orderedClusters.length;
  const areaFirst = areaTotal === 0 ? 0 : effectiveAreaOffset + 1;
  const areaLast = Math.min(effectiveAreaOffset + AREA_PAGE_SIZE, areaTotal);
  const pageClusters = orderedClusters.slice(
    effectiveAreaOffset,
    effectiveAreaOffset + AREA_PAGE_SIZE,
  );
  const canAreaPrev = isInteractive && effectiveAreaOffset > 0;
  const canAreaNext = isInteractive && effectiveAreaOffset + AREA_PAGE_SIZE < areaTotal;

  return (
    <section
      className={`panel map-panel${stale ? ' is-stale' : ''}`}
      aria-labelledby="map-title"
      aria-busy={loading || stale}
    >
      <div className="panel__head">
        <div>
          <div className="analysis-panel__title-row">
            <h2 className="panel__title" id="map-title">
              Where the records are
            </h2>
            {stale ? (
              <span className="updating-pill" role="status">
                Updating for current filters…
              </span>
            ) : null}
          </div>
          <p className="panel__sub">
            {mode === 'clusters'
              ? 'Full-population area aggregates over every matching mapped record; visible circle area encodes record count.'
              : mode === 'points'
                ? 'Mapped source records at block-level or block-centroid accuracy; records at the same position share one marker.'
                : 'Aggregated counts per approximate degree cell, over every mapped record that matches the filters.'}
          </p>
        </div>

        <div className="map-panel__controls">
          <div className="segmented" role="group" aria-label="Map mode">
            <button
              type="button"
              className="segmented__option"
              aria-pressed={mode === 'clusters'}
              onClick={() => onModeChange('clusters')}
            >
              <CircleDot size={15} aria-hidden="true" /> Areas
            </button>
            <button
              type="button"
              className="segmented__option"
              aria-pressed={mode === 'points'}
              onClick={() => onModeChange('points')}
            >
              <MapPin size={15} aria-hidden="true" /> Points
            </button>
            <button
              type="button"
              className="segmented__option"
              aria-pressed={mode === 'heatmap'}
              onClick={() => onModeChange('heatmap')}
            >
              <Layers size={15} aria-hidden="true" /> Count grid
            </button>
          </div>

          {mode === 'heatmap' ? (
            <label className="field field--inline">
              <span className="field__label">Cell</span>
              <select
                value={cellSize}
                onChange={(event) => onCellSizeChange(Number(event.target.value))}
              >
                {CELL_CHOICES.map((choice) => (
                  <option key={choice} value={choice}>
                    {choice}°
                  </option>
                ))}
              </select>
            </label>
          ) : null}

          <button
            type="button"
            className="button button--quiet"
            disabled={!hasCurrentBounds}
            onClick={fitToResults}
          >
            <Crosshair size={15} aria-hidden="true" /> Fit to results
          </button>
        </div>
      </div>

      {isInteractive &&
      !nothingToDraw &&
      mode === 'clusters' &&
      data?.mode === 'clusters' &&
      data.coarsened ? (
        <p className="map-resolution-banner" role="status">
          <strong>Coarsened area resolution:</strong> Requested{' '}
          {data.requestedCellSize ?? activeCellSize}° at zoom {zoom}, rendered at{' '}
          <strong>{activeCellSize}°</strong> so all {formatCount(data.total)} mapped records fit
          within {formatCount(data.maxClusters ?? 1200)} areas without dropping records. Zooming in
          alone will not produce finer areas while the selected population requires coarsening.
        </p>
      ) : null}

      <div className={`map-shell${stale ? ' is-stale' : ''}`}>
        <div
          ref={containerRef}
          className="map-canvas"
          role="application"
          aria-label="Map of matching vehicle records. The tables below list the same data without a map."
        />
        {error ? (
          <div className="map-overlay">
            <StateBlock
              kind="error"
              title="Map data could not be loaded"
              detail={error}
              action={
                <button type="button" className="button" onClick={onRetry}>
                  Try again
                </button>
              }
            />
          </div>
        ) : null}
        {!error && loading && !data ? (
          <div className="map-overlay">
            <StateBlock kind="loading" title="Loading map data…" />
          </div>
        ) : null}
        {!error && !loading && nothingToDraw ? (
          <div className="map-overlay">
            <StateBlock
              kind="empty"
              title="No mapped records match these filters"
              detail={
                emptySelection && emptyReason
                  ? `${emptyReason} Choose at least one option in each filter dimension.`
                  : unmapped > 0
                    ? `${formatCount(unmapped)} matching ${
                        unmapped === 1 ? 'record is' : 'records are'
                      } not mapped, so there is nothing to draw. ${UNMAPPED_REASONS} They are still counted and listed below.`
                    : 'Widen the filters, or check the coverage panel to see what has been imported.'
              }
            />
          </div>
        ) : null}
      </div>

      <div className="map-footnotes">
        {mode === 'clusters' ? (
          <>
            <div className="map-legends-row">
              <div className="legend" aria-label="Area colours">
                {[...PRIMARY_TYPE_CODES, 'OTHER'].map((code) => {
                  const style = typeStyle(code === 'OTHER' ? '__other__' : code);
                  return (
                    <span className="legend__item" key={code}>
                      <span
                        className="swatch swatch--dot"
                        style={{
                          background: `var(--series-${style.primary ? code.toLowerCase() : 'other'})`,
                        }}
                        aria-hidden="true"
                      />
                      <span className="legend__label">
                        {code === 'OTHER'
                          ? 'Other / unrecognised codes (pure)'
                          : `${typeLabel(code, catalog)} (${code} only)`}
                      </span>
                    </span>
                  );
                })}
                {isInteractive && hasMixedCluster ? (
                  <span className="legend__item">
                    <span
                      className="swatch swatch--dot swatch--mixed-area"
                      style={{ background: MIXED_AREA_FILL[theme] }}
                      aria-hidden="true"
                    />
                    <span className="legend__label">Mixed record types in area</span>
                  </span>
                ) : null}
              </div>

              {isInteractive && sizeLegend.length > 0 ? (
                <div className="legend legend--sizes" aria-label="Area bubble size scale">
                  <span className="legend__caption">Records per area (bubble area scale)</span>
                  {sizeLegend.map((stop) => {
                    const d = Math.max(4, Math.round(stop.radius * 2));
                    return (
                      <span className="legend__item legend__item--size" key={stop.count}>
                        <svg
                          width={d + 4}
                          height={d + 4}
                          viewBox={`0 0 ${d + 4} ${d + 4}`}
                          aria-hidden="true"
                          className="legend__bubble-svg"
                        >
                          <circle
                            cx={(d + 4) / 2}
                            cy={(d + 4) / 2}
                            r={Math.max(1.5, stop.radius)}
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="1.5"
                          />
                        </svg>
                        <span className="legend__label">{stop.label}</span>
                      </span>
                    );
                  })}
                </div>
              ) : null}
            </div>

            {stale ? (
              <p className="footnote">
                Updating map resolution and record counts for current filters…
              </p>
            ) : isInteractive && !nothingToDraw ? (
              <p className="footnote">{describeClusterMap(data)}</p>
            ) : null}

            {!error && data?.mode === 'clusters' && orderedClusters.length > 0 ? (
              <div className={`area-table-block${stale ? ' is-stale' : ''}`}>
                <div
                  className="table-scroll table-scroll--areas"
                  role="region"
                  tabIndex={0}
                  aria-busy={loading || stale}
                  aria-label={`Aggregate areas ${areaFirst} to ${areaLast} of ${formatCount(
                    areaTotal,
                  )}, sorted by record count`}
                >
                  <table className="data-table data-table--areas">
                    <caption className="visually-hidden">
                      Aggregate map areas {areaFirst} to {areaLast} of {formatCount(areaTotal)}
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">Area centre ({activeCellSize}°)</th>
                        <th scope="col" className="num">
                          Mapped records
                        </th>
                        <th scope="col">Record types</th>
                        <th scope="col">Sources</th>
                        <th scope="col" className="cell-action">
                          <span className="visually-hidden">Map action</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {pageClusters.map((cluster) => {
                        const typeBreakdown = [...cluster.byType]
                          .filter((item) => item.count > 0)
                          .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code))
                          .map(
                            (item) =>
                              `${typeLabel(item.code, catalog)} (${item.code}): ${formatCount(
                                item.count,
                              )}`,
                          )
                          .join(' · ');
                        const sourceBreakdown = [...cluster.bySource]
                          .filter((item) => item.count > 0)
                          .sort((a, b) => b.count - a.count || a.id.localeCompare(b.id))
                          .map(
                            (item) =>
                              `${sourceName(item.id, sourceNames)}: ${formatCount(item.count)}`,
                          )
                          .join(' · ');

                        return (
                          <tr key={cluster.key}>
                            <th scope="row" data-label="Area centre">
                              <code>
                                {cluster.latitude.toFixed(4)}, {cluster.longitude.toFixed(4)}
                              </code>
                            </th>
                            <td className="num" data-label="Mapped records">
                              <strong>{formatCount(cluster.count)}</strong>{' '}
                              <span className="muted">
                                ({formatAreaShare(cluster.count, mappedTotal)})
                              </span>
                            </td>
                            <td data-label="Record types">{typeBreakdown || '—'}</td>
                            <td data-label="Sources">{sourceBreakdown || '—'}</td>
                            <td className="cell-action" data-label="Map">
                              <button
                                type="button"
                                className="button button--quiet"
                                disabled={!isInteractive}
                                onClick={() => handleShowArea(cluster)}
                              >
                                <Crosshair size={13} aria-hidden="true" /> Show area
                                <span className="visually-hidden">
                                  {' '}
                                  at {cluster.latitude.toFixed(4)}, {cluster.longitude.toFixed(4)}
                                </span>
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>

                {areaTotal > AREA_PAGE_SIZE ? (
                  <div className="pager pager--compact">
                    <p className="pager__status" role="status">
                      Showing {formatCount(areaFirst)}–{formatCount(areaLast)} of{' '}
                      {formatCount(areaTotal)} areas
                    </p>
                    <div className="pager__buttons">
                      <button
                        type="button"
                        className="button button--quiet"
                        disabled={!canAreaPrev}
                        onClick={() => {
                          if (!isInteractive) return;
                          setAreaOffset((current) => Math.max(0, current - AREA_PAGE_SIZE));
                        }}
                      >
                        <ChevronLeft size={14} aria-hidden="true" /> Previous areas
                      </button>
                      <button
                        type="button"
                        className="button button--quiet"
                        disabled={!canAreaNext}
                        onClick={() => {
                          if (!isInteractive) return;
                          setAreaOffset((current) => current + AREA_PAGE_SIZE);
                        }}
                      >
                        Next areas <ChevronRight size={14} aria-hidden="true" />
                      </button>
                    </div>
                  </div>
                ) : null}
              </div>
            ) : null}
          </>
        ) : mode === 'points' ? (
          <>
            <div className="legend" aria-label="Point colours">
              {[...PRIMARY_TYPE_CODES, 'OTHER'].map((code) => {
                const style = typeStyle(code === 'OTHER' ? '__other__' : code);
                return (
                  <span className="legend__item" key={code}>
                    <span
                      className="swatch swatch--dot"
                      style={{
                        background: `var(--series-${style.primary ? code.toLowerCase() : 'other'})`,
                      }}
                      aria-hidden="true"
                    />
                    <span className="legend__label">
                      {code === 'OTHER'
                        ? 'Other / unrecognised codes'
                        : `${typeLabel(code, catalog)} (${code})`}
                    </span>
                  </span>
                );
              })}
              {isInteractive && hasMixedGroup ? (
                <span className="legend__item">
                  <span className="swatch swatch--dot swatch--ring" aria-hidden="true" />
                  <span className="legend__label">Several record types at one position</span>
                </span>
              ) : null}
            </div>
            {stale ? (
              <p className="footnote">Updating map for current filters…</p>
            ) : isInteractive && !nothingToDraw ? (
              <p className="footnote">
                {describePointSample(data, groups.length)} Colour repeats the record type shown in
                every popup and in the table; it is never the only cue.
              </p>
            ) : null}
          </>
        ) : (
          <>
            {isInteractive && legend.length > 0 ? (
              <div className="legend legend--ramp" aria-label="Records per cell">
                <span className="legend__caption">Records per cell</span>
                {legend.map((stop) => (
                  <span className="legend__item" key={stop.label}>
                    <span
                      className="swatch swatch--block"
                      style={{ background: stop.color }}
                      aria-hidden="true"
                    />
                    <span className="legend__label">{stop.label}</span>
                  </span>
                ))}
              </div>
            ) : null}
            {stale ? (
              <p className="footnote">Updating map for current filters…</p>
            ) : isInteractive && !nothingToDraw ? (
              <p className="footnote">
                {formatCount(data?.cells.length ?? 0)} cells covering {formatCount(mappedTotal)}{' '}
                mapped records. {describeCellSize(activeCellSize)}. Cells are a plain degree grid,
                not census tracts or beats, and they are aggregated from every matching mapped
                record — not just the sample drawn in points mode. Counts are raw record counts:
                they are not adjusted for population, parked-vehicle density or reporting rates, and
                they do not show where vehicles are now.
              </p>
            ) : null}
          </>
        )}
        <p className="footnote">
          Positions are approximate. Official crime rows sit at the publisher&apos;s block-level
          coordinates or, where the publisher gives none, at a hundred-block centroid derived
          locally from other official reports on the same block; Find My Car rows always sit at
          such a centroid. Each popup and the table say which. The Atlas never maps pound or
          storage addresses.
        </p>
      </div>
    </section>
  );
}
