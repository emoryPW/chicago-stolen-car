import { useEffect, useMemo, useRef } from 'react';
import * as L from 'leaflet';
import { Crosshair, Layers, MapPin } from 'lucide-react';
import type { MapMode, MapResponse } from '../types/api';
import type { FocusRequest } from '../types/ui';
import type { ResolvedTheme } from '../hooks/useTheme';
import type { TypeCatalogEntry } from '../lib/typeCatalog';
import { typeColor, typeStyle, heatBuckets, heatBucketIndex, heatRamp, heatLegend, PRIMARY_TYPE_CODES } from '../lib/palette';
import { CHICAGO_CENTER, DEFAULT_ZOOM, boundsOf, cellBounds, cellCenter, describeCellSize, locationMethodLabel } from '../lib/geo';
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
  cellSize: number;
  onCellSizeChange: (size: number) => void;
  theme: ResolvedTheme;
  catalog: TypeCatalogEntry[];
  sourceNames: Record<string, string>;
  focus: FocusRequest | null;
  unmapped: number;
}

const SURFACE: Record<ResolvedTheme, string> = { light: '#fcfcfb', dark: '#1a1a19' };
const CELL_CHOICES = [0.002, 0.005, 0.01, 0.02, 0.05];
const POINT_CAP_NOTE = 'server point cap';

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

export default function MapPanel({
  data,
  loading,
  stale,
  error,
  onRetry,
  mode,
  onModeChange,
  cellSize,
  onCellSizeChange,
  theme,
  catalog,
  sourceNames,
  focus,
  unmapped,
}: MapPanelProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const pointsLayer = useRef<L.LayerGroup | null>(null);
  const cellsLayer = useRef<L.LayerGroup | null>(null);
  const focusLayer = useRef<L.LayerGroup | null>(null);
  const hasFitted = useRef(false);

  const activeCellSize = data?.cellSize ?? cellSize;
  const maxCellCount = useMemo(
    () => (data?.cells ?? []).reduce((max, cell) => Math.max(max, cell.count), 0),
    [data],
  );
  const legend = useMemo(() => heatLegend(maxCellCount, theme), [maxCellCount, theme]);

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
    pointsLayer.current = L.layerGroup().addTo(map);
    focusLayer.current = L.layerGroup().addTo(map);
    mapRef.current = map;

    // Keep the canvas correct when the layout reflows (sidebar sheet, rotation).
    const observer =
      typeof ResizeObserver === 'undefined'
        ? null
        : new ResizeObserver(() => map.invalidateSize({ animate: false }));
    observer?.observe(element);

    return () => {
      observer?.disconnect();
      map.remove();
      hasFitted.current = false; // a remount (StrictMode, route change) refits once
      mapRef.current = null;
      pointsLayer.current = null;
      cellsLayer.current = null;
      focusLayer.current = null;
    };
  }, []);

  // --- points -------------------------------------------------------------
  useEffect(() => {
    const layer = pointsLayer.current;
    if (!layer) return;
    layer.clearLayers();
    if (!data || data.mode !== 'points') return;

    for (const point of data.points) {
      const marker = L.circleMarker([point.latitude, point.longitude], {
        radius: 5,
        weight: 2,
        color: SURFACE[theme],
        opacity: 1,
        fillColor: typeColor(point.recordType, theme),
        fillOpacity: 0.9,
      });
      marker.bindPopup(() =>
        buildPopup(`${typeLabel(point.recordType, catalog)} (${point.recordType})`, [
          ['Event date', formatEventDate(point.occurredAt)],
          ['Block', point.block ?? 'Not published'],
          ['Source', sourceName(point.source, sourceNames)],
          ['Location', locationMethodLabel(point.locationMethod)],
        ]),
      );
      layer.addLayer(marker);
    }
  }, [data, theme, catalog, sourceNames]);

  // --- heat grid ----------------------------------------------------------
  useEffect(() => {
    const layer = cellsLayer.current;
    if (!layer) return;
    layer.clearLayers();
    if (!data || data.mode !== 'heatmap') return;

    const buckets = heatBuckets(maxCellCount);
    const colors = heatRamp(buckets.length, theme);

    for (const cell of data.cells) {
      const index = heatBucketIndex(cell.count, buckets);
      const rectangle = L.rectangle(cellBounds(cell, activeCellSize), {
        stroke: false,
        fillColor: colors[index] ?? colors[colors.length - 1],
        fillOpacity: 0.72,
        interactive: true,
      });
      const [lat, lng] = cellCenter(cell);
      rectangle.bindTooltip(
        buildPopup(`${formatCount(cell.count)} records in this cell`, [
          ['Cell centre', `${lat.toFixed(4)}, ${lng.toFixed(4)}`],
          ['Cell size', `${activeCellSize}°`],
        ]),
        { direction: 'top', opacity: 1 },
      );
      layer.addLayer(rectangle);
    }
  }, [data, theme, activeCellSize, maxCellCount]);

  // --- first fit ----------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !data || hasFitted.current) return;
    const bounds = boundsOf(data.mode === 'points' ? data.points : data.cells);
    if (!bounds) return;
    map.fitBounds(bounds, { padding: [24, 24], maxZoom: 15 });
    hasFitted.current = true;
  }, [data]);

  // --- focus one record ---------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    const layer = focusLayer.current;
    if (!map || !layer) return;
    layer.clearLayers();
    if (!focus) return;

    const marker = L.circleMarker([focus.latitude, focus.longitude], {
      radius: 11,
      weight: 3,
      color: theme === 'dark' ? '#3987e5' : '#1c5cab',
      fill: false,
      className: 'focus-ring',
    });
    layer.addLayer(marker);
    map.setView([focus.latitude, focus.longitude], Math.max(map.getZoom(), 16), {
      animate: !window.matchMedia('(prefers-reduced-motion: reduce)').matches,
    });
    containerRef.current?.scrollIntoView({
      behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
      block: 'nearest',
    });
  }, [focus, theme]);

  const fitToResults = () => {
    const map = mapRef.current;
    if (!map || !data) return;
    const bounds = boundsOf(data.mode === 'points' ? data.points : data.cells);
    if (bounds) map.fitBounds(bounds, { padding: [24, 24], maxZoom: 15 });
  };

  const mappedTotal = data?.total ?? 0;
  const nothingToDraw =
    data !== null && (data.mode === 'points' ? data.points.length === 0 : data.cells.length === 0);

  return (
    <section className="panel map-panel" aria-labelledby="map-title">
      <div className="panel__head">
        <div>
          <h2 className="panel__title" id="map-title">
            Where the records are
          </h2>
          <p className="panel__sub">
            {mode === 'points'
              ? 'One marker per mapped source record, at block-level or block-centroid accuracy.'
              : 'Aggregated counts per approximate degree cell, over every mapped record that matches the filters.'}
          </p>
        </div>

        <div className="map-panel__controls">
          <div className="segmented" role="group" aria-label="Map mode">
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
              <Layers size={15} aria-hidden="true" /> Heatmap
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

          <button type="button" className="button button--quiet" onClick={fitToResults}>
            <Crosshair size={15} aria-hidden="true" /> Fit to results
          </button>
        </div>
      </div>

      <div className={`map-shell${stale ? ' is-stale' : ''}`}>
        <div
          ref={containerRef}
          className="map-canvas"
          role="application"
          aria-label="Map of matching vehicle records. The records table below lists the same data without a map."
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
                unmapped > 0
                  ? `${formatCount(unmapped)} matching ${unmapped === 1 ? 'record has' : 'records have'} no usable location and cannot be drawn. They are still counted and listed below.`
                  : 'Widen the filters, or check the coverage panel to see what has been imported.'
              }
            />
          </div>
        ) : null}
      </div>

      <div className="map-footnotes">
        {mode === 'points' ? (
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
                      {code === 'OTHER' ? 'Other / unrecognised codes' : `${typeLabel(code, catalog)} (${code})`}
                    </span>
                  </span>
                );
              })}
            </div>
            <p className="footnote">
              {data?.truncated
                ? `Showing ${formatCount(data.points.length)} of ${formatCount(mappedTotal)} mapped matching records (${POINT_CAP_NOTE}). Switch to the heatmap to see every mapped record.`
                : `Showing all ${formatCount(data?.points.length ?? 0)} mapped matching records.`}{' '}
              Colour repeats the record type shown in every popup and in the table; it is never the
              only cue.
            </p>
          </>
        ) : (
          <>
            {legend.length > 0 ? (
              <div className="legend legend--ramp" aria-label="Records per cell">
                <span className="legend__caption">Records per cell</span>
                {legend.map((stop) => (
                  <span className="legend__item" key={stop.label}>
                    <span className="swatch swatch--block" style={{ background: stop.color }} aria-hidden="true" />
                    <span className="legend__label">{stop.label}</span>
                  </span>
                ))}
              </div>
            ) : null}
            <p className="footnote">
              {formatCount(data?.cells.length ?? 0)} cells covering {formatCount(mappedTotal)} mapped
              records. {describeCellSize(activeCellSize)}. Cells are a plain degree grid, not census tracts
              or beats, and they are aggregated from every matching mapped record — not just the
              capped sample drawn in points mode. Counts are raw record counts: they are not adjusted
              for population, parked-vehicle density or reporting rates, and they do not show where
              vehicles are now.
            </p>
          </>
        )}
        <p className="footnote">
          Positions are approximate. Official crime rows use the publisher's block-level
          coordinates; Find My Car rows are placed at a locally derived hundred-block centroid. The
          Atlas never maps pound or storage addresses.
        </p>
      </div>
    </section>
  );
}
