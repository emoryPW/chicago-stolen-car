import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as L from 'leaflet';
import {
  ChevronLeft,
  ChevronRight,
  CircleDot,
  Crosshair,
  Filter,
  Layers,
  MapPin,
  X,
} from 'lucide-react';
import type {
  AdministrativeAreaCount,
  BoundingBox,
  GeographyFeature,
  GeographyResponse,
  GeographyScheme,
  MapCluster,
  MapMode,
  MapResponse,
} from '../types/api';
import type { FocusRequest } from '../types/ui';
import type { ResolvedTheme } from '../hooks/useTheme';
import type { TypeCatalogEntry } from '../lib/typeCatalog';
import type { ColorScaleMode } from '../lib/palette';
import {
  PRIMARY_TYPE_CODES,
  evaluateContinuousColor,
  formatPercentileRank,
  heatBucketIndex,
  heatBuckets,
  heatLegend,
  heatRamp,
  typeColor,
  typeStyle,
} from '../lib/palette';
import type { ScreenPoint } from '../lib/geo';
import {
  CHICAGO_CENTER,
  DEFAULT_ZOOM,
  UNMAPPED_REASONS,
  boundsFromFeatureBbox,
  boundsOf,
  boundsOfFeatures,
  canFitClusterLabel,
  cellBounds,
  cellCenter,
  centerFromFeatureBbox,
  clampMapZoom,
  clusterBubbleRadius,
  clusterHitRadius,
  clusterSizeLegend,
  computeClusterMaxRadius,
  createZoomReporter,
  describeCellSize,
  formatAdministrativeAreaName,
  groupByPosition,
  hasScreenCollision,
  locationMethodLabel,
  markerRadius,
  zoomRequestedCellSize,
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
import CountLegend from './CountLegend';
import StateBlock from './StateBlock';

interface MapPanelProps {
  data: MapResponse | null;
  loading: boolean;
  stale: boolean;
  error: string | null;
  onRetry: () => void;
  mode: MapMode;
  onModeChange: (mode: MapMode) => void;
  boundaryScheme?: GeographyScheme;
  onBoundarySchemeChange?: (scheme: GeographyScheme) => void;
  colorScale?: ColorScaleMode;
  onColorScaleChange?: (scale: ColorScaleMode) => void;
  geography?: GeographyResponse | null;
  geographyLoading?: boolean;
  geographyError?: string | null;
  onRetryGeography?: () => void;
  selectedAreaIds?: readonly string[] | null;
  selectedAreaScheme?: GeographyScheme;
  onApplyAreas?: (areas: readonly string[] | null, scheme: GeographyScheme) => void;
  zoom?: number;
  onZoomChange?: (zoom: number) => void;
  cellSize: number;
  onCellSizeChange: (size: number) => void;
  theme: ResolvedTheme;
  catalog: TypeCatalogEntry[];
  sourceNames: Record<string, string>;
  focus: FocusRequest | null;
  onFocusArea?: (cluster: MapCluster, cellSize: number) => void;
  onClearFocus?: () => void;
  bbox?: BoundingBox | null;
  onApplyBbox?: (bbox: BoundingBox | null) => void;
  unmapped: number;
  emptySelection?: boolean;
  emptyReason?: string | null;
}

const SURFACE: Record<ResolvedTheme, string> = { light: '#fcfcfb', dark: '#1a1a19' };
const CELL_CHOICES = [0.002, 0.005, 0.01, 0.02, 0.05];
/** Mirrors --ink-2: the hollow ring that marks a position holding several record types in Points mode. */
const MIXED_RING: Record<ResolvedTheme, string> = { light: '#52514e', dark: '#c3c2b7' };
/** Neutral fill for mixed-type area bubbles in Grid bubbles mode. */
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

export interface InspectionPanIntent {
  center: [number, number];
  areaId: string;
  scheme: GeographyScheme;
  dataRef: MapResponse | null;
}

export interface InspectionPanController {
  onZoomStart: () => void;
  onZoomEnd: (
    applyPan: (center: [number, number]) => void,
    canApply?: (intent: InspectionPanIntent) => boolean,
  ) => boolean;
  requestInspectionPan: (
    intent: InspectionPanIntent,
    immediatePan: (center: [number, number]) => void,
  ) => void;
  clearPendingIntent: () => void;
  isZooming: () => boolean;
  getPendingIntent: () => InspectionPanIntent | null;
}

export function createInspectionPanTracker(): InspectionPanController {
  let isZooming = false;
  let pendingIntent: InspectionPanIntent | null = null;

  return {
    onZoomStart() {
      isZooming = true;
    },
    onZoomEnd(applyPan, canApply) {
      isZooming = false;
      const intent = pendingIntent;
      if (!intent) return false;
      pendingIntent = null;
      if (canApply && !canApply(intent)) return false;
      applyPan(intent.center);
      return true;
    },
    requestInspectionPan(intent, immediatePan) {
      if (isZooming) {
        pendingIntent = intent;
      } else {
        pendingIntent = null;
        immediatePan(intent.center);
      }
    },
    clearPendingIntent() {
      pendingIntent = null;
    },
    isZooming() {
      return isZooming;
    },
    getPendingIntent() {
      return pendingIntent;
    },
  };
}

export function isFreshOpenInspection(
  pending: InspectionPanIntent | null,
  current: {
    inspectedAreaId?: string | null;
    isStale: boolean;
    isLoading: boolean;
    hasError: boolean;
    mode: MapMode;
    boundaryScheme: GeographyScheme;
    data: MapResponse | null;
  },
): boolean {
  if (!pending) return false;
  return (
    current.mode === 'districts' &&
    !current.isStale &&
    !current.isLoading &&
    !current.hasError &&
    current.boundaryScheme === pending.scheme &&
    current.data === pending.dataRef &&
    current.inspectedAreaId === pending.areaId
  );
}

/**
 * Pre-marks `onZoomStart` before `map.fitBounds(bounds, { padding: [24, 24], maxZoom })`
 * ONLY when the fitted target zoom differs from the map's current zoom.
 * In Leaflet, `fitBounds` with `padding: [24, 24]` subtracts 24px on each side (48px total
 * width and 48px total height) via `getBoundsZoom(bounds, false, L.point(48, 48))` and caps
 * at `maxZoom`. If the resulting zoom matches `map.getZoom()`, Leaflet only pans without
 * firing `zoomstart` or `zoomend`, so pre-marking `onZoomStart` would leave a phantom
 * zooming flag. When the zoom does differ, pre-marking covers the window before Leaflet's
 * delayed native `zoomstart` event fires.
 */
export function prepareBoundsFitZoom(
  map: Pick<L.Map, 'getBoundsZoom' | 'getZoom'> | null | undefined,
  bounds: L.LatLngBoundsExpression,
  maxZoom: number,
  tracker: InspectionPanController | null | undefined,
): boolean {
  if (
    !map ||
    !tracker ||
    typeof map.getBoundsZoom !== 'function' ||
    typeof map.getZoom !== 'function'
  ) {
    return false;
  }
  const paddingPoint =
    typeof L.point === 'function'
      ? L.point(48, 48)
      : ([48, 48] as unknown as L.Point);
  const targetZoom = Math.min(
    map.getBoundsZoom(bounds, false, paddingPoint),
    maxZoom,
  );
  const currentZoom = map.getZoom();
  if (
    Number.isFinite(targetZoom) &&
    Number.isFinite(currentZoom) &&
    Math.abs(targetZoom - currentZoom) > 1e-4
  ) {
    tracker.onZoomStart();
    return true;
  }
  return false;
}

export default function MapPanel({
  data,
  loading,
  stale,
  error,
  onRetry,
  mode,
  onModeChange,
  boundaryScheme = 'police',
  onBoundarySchemeChange,
  colorScale = 'log',
  onColorScaleChange,
  geography = null,
  geographyLoading = false,
  geographyError = null,
  onRetryGeography,
  selectedAreaIds = null,
  selectedAreaScheme = 'police',
  onApplyAreas,
  zoom = DEFAULT_ZOOM,
  onZoomChange,
  cellSize,
  onCellSizeChange,
  theme,
  catalog,
  sourceNames,
  focus,
  onFocusArea,
  onClearFocus,
  bbox = null,
  onApplyBbox,
  unmapped,
  emptySelection = false,
  emptyReason = null,
}: MapPanelProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const districtsLayer = useRef<L.LayerGroup | null>(null);
  const clustersLayer = useRef<L.LayerGroup | null>(null);
  const pointsLayer = useRef<L.LayerGroup | null>(null);
  const cellsLayer = useRef<L.LayerGroup | null>(null);
  const focusLayer = useRef<L.LayerGroup | null>(null);
  const focusRenderer = useRef<L.SVG | null>(null);
  const clusterHitMarkers = useRef<Map<string, L.CircleMarker>>(new Map());
  const districtLayers = useRef<Map<string, L.GeoJSON>>(new Map());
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

  const panTrackerRef = useRef<InspectionPanController | null>(null);
  if (!panTrackerRef.current) {
    panTrackerRef.current = createInspectionPanTracker();
  }

  const isDistrictsMode = mode === 'districts';

  const hasMatchedDataScheme =
    !isDistrictsMode ||
    Boolean(data && data.mode === 'districts' && data.geography?.scheme === boundaryScheme);

  const hasMatchedGeoScheme =
    !isDistrictsMode || !geography || geography.scheme === boundaryScheme;

  const hasMatchedGeoVersion =
    !isDistrictsMode ||
    !geography ||
    !data?.geography ||
    (geography.scheme === boundaryScheme &&
      data.geography.scheme === boundaryScheme &&
      data.geography.version === geography.version);

  const districtIntegrityError =
    isDistrictsMode && !error && !geographyError
      ? !hasMatchedGeoScheme && !geographyLoading
        ? `Boundary geometry scheme (${geography?.scheme}) does not match selected scheme (${boundaryScheme}).`
        : !hasMatchedDataScheme && data && data.mode === 'districts' && !loading && !stale
          ? `Map area counts scheme (${data.geography?.scheme ?? 'unknown'}) does not match selected scheme (${boundaryScheme}).`
          : !hasMatchedGeoVersion && !loading && !stale && !geographyLoading
            ? `Boundary geometry version (${geography?.version}) does not match map counts version (${data?.geography?.version}).`
            : null
      : null;

  const activeError =
    error ?? (isDistrictsMode ? geographyError ?? districtIntegrityError : null);
  const activeLoading = loading || (isDistrictsMode && geographyLoading);

  const isInteractive = Boolean(
    data &&
      !activeLoading &&
      !stale &&
      !activeError &&
      data.mode === mode &&
      hasMatchedDataScheme &&
      hasMatchedGeoScheme &&
      hasMatchedGeoVersion,
  );

  const [areaOffset, setAreaOffset] = useState(0);
  const [areasOpen, setAreasOpen] = useState(false);
  const [districtOffset, setDistrictOffset] = useState(0);
  const [districtsOpen, setDistrictsOpen] = useState(false);
  const [heatmapCellsOpen, setHeatmapCellsOpen] = useState(false);
  const [heatmapCellOffset, setHeatmapCellOffset] = useState(0);
  const [areaColorMode, setAreaColorMode] = useState<'count' | 'types'>('count');
  const [inspectedCluster, setInspectedCluster] = useState<MapCluster | null>(null);
  const [inspectedDistrictState, setInspectedDistrictState] = useState<{
    area: AdministrativeAreaCount;
    dataRef: MapResponse | null;
    scheme: GeographyScheme;
    becameStale: boolean;
  } | null>(null);

  const staleRef = useRef(stale);
  staleRef.current = stale;
  const loadingRef = useRef(activeLoading);
  loadingRef.current = activeLoading;
  const activeErrorRef = useRef(activeError);
  activeErrorRef.current = activeError;
  const modeRef = useRef(mode);
  modeRef.current = mode;
  const boundarySchemeRef = useRef(boundaryScheme);
  boundarySchemeRef.current = boundaryScheme;
  const dataRef = useRef(data);
  dataRef.current = data;
  const inspectedDistrictStateRef = useRef(inspectedDistrictState);
  inspectedDistrictStateRef.current = inspectedDistrictState;

  useEffect(() => {
    if (stale || activeLoading || activeError) {
      panTrackerRef.current?.clearPendingIntent();
    }
  }, [stale, activeLoading, activeError]);

  useEffect(() => {
    panTrackerRef.current?.clearPendingIntent();
  }, [data, boundaryScheme, mode]);

  const [mapWidth, setMapWidth] = useState(1024);

  useEffect(() => {
    const el = containerRef.current;
    if (el && el.clientWidth > 0) setMapWidth(el.clientWidth);
  }, []);

  useEffect(() => {
    setAreaOffset(0);
    setDistrictOffset(0);
    setHeatmapCellOffset(0);
  }, [data, stale, activeError, mode, boundaryScheme]);

  const activeCellSize = data?.cellSize ?? (mode === 'clusters' ? 0.01 : cellSize);
  const maxBubbleRadius = useMemo(
    () =>
      computeClusterMaxRadius({
        cellSize: activeCellSize,
        zoom,
        viewportWidth: mapWidth,
      }),
    [activeCellSize, zoom, mapWidth],
  );

  // --- Official Administrative Districts (Areas Mode) Data Prep ---
  const joinedAreas = useMemo(() => {
    if (mode !== 'districts' || !data || data.mode !== 'districts') return [];
    if (!data.geography || data.geography.scheme !== boundaryScheme) return [];
    if (geography) {
      if (geography.scheme !== boundaryScheme) return [];
      if (geography.version !== data.geography.version) return [];
    }
    const areaCounts = data.areas ?? [];
    const areaMap = new Map<string, AdministrativeAreaCount>(areaCounts.map((a) => [a.id, a]));
    const features = geography ? geography.features : [];

    if (features.length > 0) {
      return features.map((feat) => {
        const area = areaMap.get(feat.id);
        return {
          id: feat.id,
          name: feat.name,
          count: area ? area.count : 0,
          byType: area ? area.byType : [],
          bySource: area ? area.bySource : [],
          feature: feat,
        };
      });
    }

    // Fallback when geography features are still loading or omitted in unit tests
    if (geographyLoading) return [];
    return areaCounts.map((area) => ({
      ...area,
      feature: undefined as GeographyFeature | undefined,
    }));
  }, [mode, data, geography, geographyLoading, boundaryScheme]);

  const orderedDistricts = useMemo(() => {
    return [...joinedAreas].sort((a, b) => {
      if (b.count !== a.count) return b.count - a.count;
      const na = Number(a.id);
      const nb = Number(b.id);
      if (Number.isFinite(na) && Number.isFinite(nb)) return na - nb;
      return a.id.localeCompare(b.id);
    });
  }, [joinedAreas]);

  const positiveDistrictCounts = useMemo(
    () => joinedAreas.map((a) => a.count).filter((c) => c > 0),
    [joinedAreas],
  );
  const maxDistrictCount = useMemo(
    () => positiveDistrictCounts.reduce((m, c) => Math.max(m, c), 0),
    [positiveDistrictCounts],
  );
  const zeroDistrictCount = useMemo(
    () => joinedAreas.filter((a) => a.count === 0).length,
    [joinedAreas],
  );

  // Focus resolution for official districts
  const activeFocusDistrict = useMemo(() => {
    if (
      !focus ||
      !data ||
      activeError ||
      mode !== 'districts' ||
      data.mode !== 'districts' ||
      !hasMatchedDataScheme ||
      !hasMatchedGeoScheme ||
      !hasMatchedGeoVersion
    ) {
      return null;
    }
    const targetId = focus.areaId ?? focus.id;
    return orderedDistricts.find((item) => item.id === targetId) ?? null;
  }, [
    focus,
    data,
    activeError,
    mode,
    orderedDistricts,
    hasMatchedDataScheme,
    hasMatchedGeoScheme,
    hasMatchedGeoVersion,
  ]);

  const selectedDistrict = useMemo(() => {
    if (
      activeError ||
      mode !== 'districts' ||
      !data ||
      data.mode !== 'districts' ||
      !hasMatchedDataScheme ||
      !hasMatchedGeoScheme ||
      !hasMatchedGeoVersion
    ) {
      return null;
    }
    if (activeFocusDistrict) return activeFocusDistrict;
    if (!inspectedDistrictState) return null;
    if (inspectedDistrictState.scheme !== boundaryScheme) return null;
    if (stale) return inspectedDistrictState.area;
    if (activeLoading) return null;
    if (inspectedDistrictState.becameStale || inspectedDistrictState.dataRef !== data) return null;
    return (
      orderedDistricts.find((item) => item.id === inspectedDistrictState.area.id) ??
      inspectedDistrictState.area
    );
  }, [
    activeError,
    mode,
    data,
    hasMatchedDataScheme,
    hasMatchedGeoScheme,
    hasMatchedGeoVersion,
    activeFocusDistrict,
    inspectedDistrictState,
    boundaryScheme,
    stale,
    activeLoading,
    orderedDistricts,
  ]);

  useEffect(() => {
    if (
      activeError ||
      mode !== 'districts' ||
      !data ||
      data.mode !== 'districts' ||
      !hasMatchedDataScheme ||
      !hasMatchedGeoScheme ||
      !hasMatchedGeoVersion
    ) {
      setInspectedDistrictState(null);
      panTrackerRef.current?.clearPendingIntent();
      return;
    }
    if (activeFocusDistrict && !stale && !activeLoading) {
      setInspectedDistrictState({
        area: activeFocusDistrict,
        dataRef: data,
        scheme: boundaryScheme,
        becameStale: false,
      });
      return;
    }
    setInspectedDistrictState((current) => {
      if (!current) return null;
      if (current.scheme !== boundaryScheme) return null;
      if (stale) {
        return current.becameStale ? current : { ...current, becameStale: true };
      }
      if (activeLoading || current.becameStale || current.dataRef !== data) {
        return null;
      }
      return current;
    });
  }, [
    activeError,
    mode,
    data,
    hasMatchedDataScheme,
    hasMatchedGeoScheme,
    hasMatchedGeoVersion,
    activeFocusDistrict,
    stale,
    activeLoading,
    boundaryScheme,
  ]);

  // --- Heatmap Data Prep ---
  const positiveCellCounts = useMemo(
    () => (data?.cells ?? []).map((c) => c.count).filter((c) => c > 0),
    [data],
  );
  const maxCellCount = useMemo(
    () => positiveCellCounts.reduce((max, c) => Math.max(max, c), 0),
    [positiveCellCounts],
  );
  const legacyHeatLegend = useMemo(() => heatLegend(maxCellCount, theme), [maxCellCount, theme]);

  // --- Grid Bubbles (Clusters) Data Prep ---
  const clusters = useMemo(
    () => (data && !error && data.mode === 'clusters' ? data.clusters ?? [] : []),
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
  const clusterBuckets = useMemo(() => heatBuckets(maxClusterCount, 6), [maxClusterCount]);
  const clusterColors = useMemo(
    () => heatRamp(clusterBuckets.length, theme),
    [clusterBuckets, theme],
  );
  const sizeLegend = useMemo(
    () => clusterSizeLegend(maxClusterCount, maxBubbleRadius),
    [maxClusterCount, maxBubbleRadius],
  );
  const hasMixedCluster = useMemo(
    () => clusters.some((cluster) => clusterPrimaryType(cluster) === null),
    [clusters],
  );

  useEffect(() => {
    if (error || !data || (data.mode === 'clusters' && orderedClusters.length === 0)) {
      setAreasOpen(false);
    }
    if (error || !data || (data.mode === 'districts' && orderedDistricts.length === 0)) {
      setDistrictsOpen(false);
    }
  }, [error, data, orderedClusters.length, orderedDistricts.length]);

  const activeFocusCluster = useMemo(() => {
    if (!focus || !data || error || mode !== 'clusters' || data.mode !== 'clusters') return null;
    if (focus.cellSize && focus.cellSize !== activeCellSize) return null;
    return orderedClusters.find((item) => item.key === focus.id) ?? null;
  }, [focus, data, error, mode, orderedClusters, activeCellSize]);

  useEffect(() => {
    if (activeFocusCluster) {
      setInspectedCluster(activeFocusCluster);
    } else if (!stale && !loading) {
      setInspectedCluster(null);
    }
  }, [activeFocusCluster, stale, loading]);

  const selectedCluster = activeFocusCluster ?? (stale ? inspectedCluster : null);

  // Records on one exact coordinate become one marker in Points mode.
  const groups = useMemo(
    () => (data && !error && data.mode === 'points' ? groupByPosition(data.points) : []),
    [data, error],
  );
  const hasMixedGroup = useMemo(() => groups.some((group) => isMixedGroup(group.items)), [groups]);

  // --- Map Instance Initialization ---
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

    districtsLayer.current = L.layerGroup().addTo(map);
    cellsLayer.current = L.layerGroup().addTo(map);
    clustersLayer.current = L.layerGroup().addTo(map);
    pointsLayer.current = L.layerGroup().addTo(map);
    focusRenderer.current = L.svg().addTo(map);
    focusLayer.current = L.layerGroup().addTo(map);
    mapRef.current = map;
    zoomReporterRef.current.reset(map.getZoom());

    const handleZoomStart = () => {
      panTrackerRef.current?.onZoomStart();
    };
    map.on('zoomstart', handleZoomStart);

    const handleZoomEnd = () => {
      zoomReporterRef.current.report(map.getZoom());
      panTrackerRef.current?.onZoomEnd(
        (targetCenter) => {
          map.panTo(targetCenter, { animate: false });
        },
        (intent) =>
          isFreshOpenInspection(intent, {
            inspectedAreaId: inspectedDistrictStateRef.current?.becameStale
              ? null
              : inspectedDistrictStateRef.current?.area.id,
            isStale: staleRef.current,
            isLoading: loadingRef.current,
            hasError: Boolean(activeErrorRef.current),
            mode: modeRef.current,
            boundaryScheme: boundarySchemeRef.current,
            data: dataRef.current,
          }),
      );
    };
    map.on('zoomend', handleZoomEnd);

    const handleDragStart = () => {
      panTrackerRef.current?.clearPendingIntent();
    };
    map.on('dragstart', handleDragStart);

    const observer =
      typeof ResizeObserver === 'undefined'
        ? null
        : new ResizeObserver(() => {
            map.invalidateSize({ animate: false });
            if (element.clientWidth > 0) setMapWidth(element.clientWidth);
          });
    observer?.observe(element);

    return () => {
      map.off('zoomstart', handleZoomStart);
      map.off('zoomend', handleZoomEnd);
      map.off('dragstart', handleDragStart);
      panTrackerRef.current?.clearPendingIntent();
      observer?.disconnect();
      map.remove();
      hasFitted.current = false;
      consumedFocusNonceRef.current = null;
      zoomReporterRef.current.reset(DEFAULT_ZOOM);
      mapRef.current = null;
      districtsLayer.current = null;
      clustersLayer.current = null;
      pointsLayer.current = null;
      cellsLayer.current = null;
      focusLayer.current = null;
      focusRenderer.current = null;
      clusterHitMarkers.current.clear();
      districtLayers.current.clear();
    };
  }, []);

  // --- Render Official Administrative Polygons (Areas Mode) ---
  useEffect(() => {
    const map = mapRef.current;
    const layer = districtsLayer.current;
    if (!layer) return;
    if (!isInteractive || mode !== 'districts' || activeError) {
      layer.clearLayers();
      districtLayers.current.clear();
      return;
    }

    layer.clearLayers();
    districtLayers.current.clear();
    if (!data || activeError || data.mode !== 'districts') return;

    for (const item of joinedAreas) {
      if (!item.feature) continue;
      const feat = item.feature;
      const count = item.count;
      const sample = evaluateContinuousColor(count, colorScale, positiveDistrictCounts, theme);
      const isInspected = selectedDistrict?.id === item.id;
      const isFilterSelected =
        selectedAreaScheme === boundaryScheme &&
        Array.isArray(selectedAreaIds) &&
        selectedAreaIds.includes(item.id);

      const formattedName = formatAdministrativeAreaName(feat.id, feat.name, boundaryScheme);

      const geoJsonLayer = L.geoJSON(feat.geometry as unknown as GeoJSON.GeoJsonObject, {
        style: () => ({
          fillColor: sample.color,
          fillOpacity: sample.isZero ? (theme === 'dark' ? 0.22 : 0.35) : 0.74,
          color: isInspected
            ? theme === 'dark'
              ? '#86b6ef'
              : '#122b42'
            : isFilterSelected
              ? theme === 'dark'
                ? '#f4f6f8'
                : '#1c5cab'
              : theme === 'dark'
                ? 'rgba(255, 255, 255, 0.35)'
                : 'rgba(18, 43, 66, 0.35)',
          weight: isInspected ? 3.5 : isFilterSelected ? 2.5 : 1.25,
          dashArray: sample.isZero && !isInspected && !isFilterSelected ? '3 3' : undefined,
        }),
      });

      const buildPopupContent = () => {
        const rows: [string, string][] = [
          ['Mapped records', formatCount(count)],
          ['Share of assigned', formatAreaShare(count, data.geography?.assigned ?? data.total)],
          ['Share of mapped', formatAreaShare(count, data.total)],
          [
            'Scale rank',
            sample.isZero
              ? '0 (no records in selection)'
              : `${formatPercentileRank(sample.percentileRank ?? 0.5)} (${colorScale})`,
          ],
        ];

        if (item.byType.length > 0) {
          const typeList = item.byType
            .filter((t) => t.count > 0)
            .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code))
            .map((t) => `${typeLabel(t.code, catalog)} (${t.code}): ${formatCount(t.count)}`)
            .join(' · ');
          if (typeList) rows.push(['Record types', typeList]);
        }

        if (item.bySource.length > 0) {
          const srcList = item.bySource
            .filter((s) => s.count > 0)
            .sort((a, b) => b.count - a.count || a.id.localeCompare(b.id))
            .map((s) => `${sourceName(s.id, sourceNames)}: ${formatCount(s.count)}`)
            .join(' · ');
          if (srcList) rows.push(['Sources', srcList]);
        }

        return buildPopup(formattedName, rows);
      };

      geoJsonLayer.bindTooltip(buildPopupContent, {
        sticky: true,
        opacity: 1,
        direction: 'top',
      });

      geoJsonLayer.on('click', () => {
        handleInspectDistrict(item, feat);
      });

      layer.addLayer(geoJsonLayer);
      districtLayers.current.set(item.id, geoJsonLayer);
    }
  }, [
    data,
    joinedAreas,
    isInteractive,
    mode,
    colorScale,
    positiveDistrictCounts,
    theme,
    selectedDistrict,
    selectedAreaIds,
    selectedAreaScheme,
    boundaryScheme,
    catalog,
    sourceNames,
    activeError,
  ]);

  // --- Render Grid Bubbles (Clusters) ---
  useEffect(() => {
    const map = mapRef.current;
    const layer = clustersLayer.current;
    if (!layer) return;
    if (!isInteractive || mode !== 'clusters') {
      layer.clearLayers();
      clusterHitMarkers.current.clear();
      return;
    }

    layer.clearLayers();
    clusterHitMarkers.current.clear();
    if (!data || error || data.mode !== 'clusters') return;

    const placedScreenPoints: ScreenPoint[] = [];

    for (const cluster of orderedClusters) {
      const visibleRadius = clusterBubbleRadius(cluster.count, maxClusterCount, maxBubbleRadius);
      const hitRadius = clusterHitRadius(visibleRadius);

      let fillColor: string;
      if (areaColorMode === 'count') {
        const bucketIdx = heatBucketIndex(cluster.count, clusterBuckets);
        fillColor =
          clusterColors[bucketIdx] ?? clusterColors[clusterColors.length - 1] ?? '#2a78d6';
      } else {
        const primaryType = clusterPrimaryType(cluster);
        fillColor = primaryType ? typeColor(primaryType, theme) : MIXED_AREA_FILL[theme];
      }

      const bubble = L.circleMarker([cluster.latitude, cluster.longitude], {
        radius: visibleRadius,
        weight: 1,
        color: SURFACE[theme],
        opacity: 0.9,
        fillColor,
        fillOpacity: 0.88,
        interactive: false,
      });
      layer.addLayer(bubble);

      const formattedCount = formatCount(cluster.count);
      const screenPt =
        map && typeof map.latLngToContainerPoint === 'function'
          ? map.latLngToContainerPoint([cluster.latitude, cluster.longitude])
          : null;
      const screenCollides = screenPt
        ? hasScreenCollision({ x: screenPt.x, y: screenPt.y }, placedScreenPoints)
        : false;

      if (!screenCollides && canFitClusterLabel(visibleRadius, formattedCount)) {
        if (screenPt) {
          placedScreenPoints.push({ x: screenPt.x, y: screenPt.y });
        }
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
        hitTarget.on('click', () => {
          handleShowArea(cluster);
        });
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
    maxBubbleRadius,
    activeCellSize,
    areaColorMode,
    clusterBuckets,
    clusterColors,
    theme,
    catalog,
    sourceNames,
  ]);

  // --- Render Points Mode ---
  useEffect(() => {
    const layer = pointsLayer.current;
    if (!layer) return;
    if (!isInteractive || mode !== 'points') {
      layer.clearLayers();
      return;
    }

    layer.clearLayers();
    if (!data || error || data.mode !== 'points') return;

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

  // --- Render Heatmap Mode (Continuous Ramp) ---
  useEffect(() => {
    const layer = cellsLayer.current;
    if (!layer) return;
    if (!isInteractive || mode !== 'heatmap') {
      layer.clearLayers();
      return;
    }

    layer.clearLayers();
    if (!data || error || data.mode !== 'heatmap') return;

    for (const cell of data.cells) {
      const sample = evaluateContinuousColor(cell.count, colorScale, positiveCellCounts, theme);
      const rectangle = L.rectangle(cellBounds(cell, activeCellSize), {
        stroke: false,
        fillColor: sample.color,
        fillOpacity: sample.isZero ? 0.2 : 0.74,
        interactive: isInteractive,
      });
      if (isInteractive) {
        const [lat, lng] = cellCenter(cell);
        rectangle.bindTooltip(
          buildPopup(`${formatCount(cell.count)} records in this cell`, [
            ['Cell centre', `${lat.toFixed(4)}, ${lng.toFixed(4)}`],
            ['Cell size', `${activeCellSize}°`],
            [
              'Scale rank',
              sample.isZero
                ? '0'
                : `${formatPercentileRank(sample.percentileRank ?? 0.5)} (${colorScale})`,
            ],
          ]),
          { direction: 'top', opacity: 1 },
        );
      }
      layer.addLayer(rectangle);
    }
  }, [data, isInteractive, activeError, mode, theme, activeCellSize, colorScale, positiveCellCounts]);

  const currentItemsForBounds = useCallback(
    (response: MapResponse | null) => {
      if (!response) return [];
      if (response.mode === 'districts') {
        if (geography && geography.scheme === boundaryScheme && geography.features.length > 0) {
          return geography.features.map((f) => ({
            latitude: (f.bbox[1] + f.bbox[3]) / 2,
            longitude: (f.bbox[0] + f.bbox[2]) / 2,
          }));
        }
        return [];
      }
      if (response.mode === 'clusters') return response.clusters ?? [];
      if (response.mode === 'points') return response.points;
      return response.cells;
    },
    [geography, boundaryScheme],
  );

  const nothingToDraw =
    data !== null &&
    (data.mode === 'districts'
      ? data.total === 0 && (geography?.features ?? []).length === 0
      : data.mode === 'clusters'
        ? (data.clusters ?? []).length === 0
        : data.mode === 'points'
          ? data.points.length === 0
          : data.cells.length === 0);

  const hasCurrentBounds = useMemo(() => {
    if (!isInteractive || !data) return false;
    if (data.mode === 'districts') {
      if (geography && geography.scheme === boundaryScheme && geography.features.length > 0) {
        return boundsOfFeatures(geography.features) !== null;
      }
      return false;
    }
    return boundsOf(currentItemsForBounds(data)) !== null;
  }, [isInteractive, data, currentItemsForBounds, geography, boundaryScheme]);

  // --- First Fit ---
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !isInteractive || !data || hasFitted.current) return;
    if (data.mode === 'districts') {
      if (geography && geography.scheme === boundaryScheme && geography.features.length > 0) {
        const bounds = boundsOfFeatures(geography.features);
        if (bounds) {
          hasFitted.current = true;
          prepareBoundsFitZoom(map, bounds, 14, panTrackerRef.current);
          map.fitBounds(bounds, { padding: [24, 24], maxZoom: 14 });
          reportCurrentZoom(map);
        }
      }
      return;
    }
    const bounds = boundsOf(currentItemsForBounds(data));
    if (!bounds) return;
    hasFitted.current = true;
    prepareBoundsFitZoom(map, bounds, 15, panTrackerRef.current);
    map.fitBounds(bounds, { padding: [24, 24], maxZoom: 15 });
    reportCurrentZoom(map);
  }, [data, isInteractive, currentItemsForBounds, reportCurrentZoom, geography, boundaryScheme]);

  // --- Focus Viewport Movement ---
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

    if (focus.areaBbox) {
      const bounds = boundsFromFeatureBbox(focus.areaBbox);
      map.fitBounds(bounds, { padding: [32, 32], maxZoom: 14, animate: !reduceMotion });
    } else {
      map.setView(
        [focus.latitude, focus.longitude],
        Math.max(map.getZoom(), focus.cellSize ? 14 : 16),
        { animate: !reduceMotion },
      );
    }
    reportCurrentZoom(map);

    containerRef.current?.scrollIntoView({
      behavior: reduceMotion ? 'auto' : 'smooth',
      block: 'nearest',
    });
  }, [focus, isInteractive, nothingToDraw, mode, reportCurrentZoom]);

  // --- Focus Visual Ring / Presentation ---
  useEffect(() => {
    const layer = focusLayer.current;
    if (!layer) return;
    layer.clearLayers();
    if (!focus || !isInteractive || nothingToDraw) {
      mapRef.current?.closePopup();
      return;
    }
    if (focus.cellSize && mode !== 'clusters') {
      mapRef.current?.closePopup();
      return;
    }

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

    if (focus.cellSize && mode === 'clusters') {
      const currentMapZoom = mapRef.current
        ? clampMapZoom(mapRef.current.getZoom())
        : clampMapZoom(zoom);
      const expectedRequested = zoomRequestedCellSize(currentMapZoom);
      const dataMatchesZoom =
        currentMapZoom === clampMapZoom(zoom) &&
        (data?.requestedCellSize === undefined || data.requestedCellSize === expectedRequested);
      const focusMatchesData = focus.cellSize === activeCellSize;
      if (!dataMatchesZoom || !focusMatchesData) {
        return;
      }
    }

    const hitMarker = clusterHitMarkers.current.get(focus.id);
    hitMarker?.openPopup();
  }, [focus, isInteractive, nothingToDraw, mode, theme, groups, data, zoom, activeCellSize]);

  const fitToResults = () => {
    const map = mapRef.current;
    if (!map || !isInteractive || activeLoading || stale || !data) return;
    if (data.mode === 'districts') {
      if (geography && geography.scheme === boundaryScheme && geography.features.length > 0) {
        const bounds = boundsOfFeatures(geography.features);
        if (bounds) {
          panTrackerRef.current?.clearPendingIntent();
          prepareBoundsFitZoom(map, bounds, 14, panTrackerRef.current);
          map.fitBounds(bounds, { padding: [24, 24], maxZoom: 14 });
          reportCurrentZoom(map);
        }
      }
      return;
    }
    const bounds = boundsOf(currentItemsForBounds(data));
    if (!bounds) return;
    panTrackerRef.current?.clearPendingIntent();
    prepareBoundsFitZoom(map, bounds, 15, panTrackerRef.current);
    map.fitBounds(bounds, { padding: [24, 24], maxZoom: 15 });
    reportCurrentZoom(map);
  };

  const handleShowArea = (cluster: MapCluster) => {
    if (!isInteractive || activeLoading || stale) return;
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

  const handleInspectDistrict = (area: AdministrativeAreaCount, feat?: GeographyFeature) => {
    if (!isInteractive || activeLoading || stale || !data || data.mode !== 'districts') return;
    setInspectedDistrictState({
      area,
      dataRef: data,
      scheme: boundaryScheme,
      becameStale: false,
    });
    const map = mapRef.current;
    if (!map) return;
    if (feat) {
      const center = centerFromFeatureBbox(feat.bbox);
      panTrackerRef.current?.requestInspectionPan(
        {
          center,
          areaId: area.id,
          scheme: boundaryScheme,
          dataRef: data,
        },
        (targetCenter) => {
          map.panTo(targetCenter, {
            animate: false,
          });
        },
      );
    }
  };

  const applyVisibleArea = () => {
    const map = mapRef.current;
    if (!map || !isInteractive || activeLoading || stale || !onApplyBbox) return;
    const b = map.getBounds();
    const west = Math.max(-180, Math.min(180, Number(b.getWest().toFixed(5))));
    const south = Math.max(-90, Math.min(90, Number(b.getSouth().toFixed(5))));
    const east = Math.max(-180, Math.min(180, Number(b.getEast().toFixed(5))));
    const north = Math.max(-90, Math.min(90, Number(b.getNorth().toFixed(5))));
    if (west >= east || south >= north) return;
    onApplyBbox([west, south, east, north]);
  };

  const handleFilterToArea = (cluster: MapCluster) => {
    if (!isInteractive || activeLoading || stale || !onApplyBbox) return;
    const [[south, west], [north, east]] = cellBounds(cluster, activeCellSize);
    onApplyBbox([
      Number(west.toFixed(5)),
      Number(south.toFixed(5)),
      Number(east.toFixed(5)),
      Number(north.toFixed(5)),
    ]);
  };

  const mappedTotal = data?.total ?? 0;

  // Grid bubbles pagination
  const effectiveAreaOffset = isInteractive ? areaOffset : 0;
  const areaTotal = orderedClusters.length;
  const areaFirst = areaTotal === 0 ? 0 : effectiveAreaOffset + 1;
  const areaLast = Math.min(effectiveAreaOffset + AREA_PAGE_SIZE, areaTotal);
  const pageClusters = orderedClusters.slice(
    effectiveAreaOffset,
    effectiveAreaOffset + AREA_PAGE_SIZE,
  );
  const canAreaPrev = isInteractive && !activeLoading && !stale && effectiveAreaOffset > 0;
  const canAreaNext =
    isInteractive && !activeLoading && !stale && effectiveAreaOffset + AREA_PAGE_SIZE < areaTotal;

  // Official districts pagination
  const effectiveDistrictOffset = isInteractive ? districtOffset : 0;
  const districtTotal = orderedDistricts.length;
  const districtFirst = districtTotal === 0 ? 0 : effectiveDistrictOffset + 1;
  const districtLast = Math.min(effectiveDistrictOffset + AREA_PAGE_SIZE, districtTotal);
  const pageDistricts = orderedDistricts.slice(
    effectiveDistrictOffset,
    effectiveDistrictOffset + AREA_PAGE_SIZE,
  );
  const canDistrictPrev = isInteractive && !activeLoading && !stale && effectiveDistrictOffset > 0;
  const canDistrictNext =
    isInteractive && !activeLoading && !stale && effectiveDistrictOffset + AREA_PAGE_SIZE < districtTotal;

  // Heatmap cells pagination
  const cellsList = data?.cells ?? [];
  const effectiveCellOffset = isInteractive ? heatmapCellOffset : 0;
  const cellTotal = cellsList.length;
  const cellFirst = cellTotal === 0 ? 0 : effectiveCellOffset + 1;
  const cellLast = Math.min(effectiveCellOffset + AREA_PAGE_SIZE, cellTotal);
  const pageCells = cellsList.slice(effectiveCellOffset, effectiveCellOffset + AREA_PAGE_SIZE);
  const canCellPrev = isInteractive && !activeLoading && !stale && effectiveCellOffset > 0;
  const canCellNext =
    isInteractive && !activeLoading && !stale && effectiveCellOffset + AREA_PAGE_SIZE < cellTotal;

  const shortMapState =
    mode === 'districts'
      ? boundaryScheme === 'community'
        ? `${formatCount(joinedAreas.length)} community areas · all mapped matches.`
        : '23 official police boundary groups (22 districts + Source area 31) · all mapped matches.'
      : mode === 'clusters'
        ? isInteractive && !nothingToDraw && data?.mode === 'clusters' && data.coarsened
          ? `Grid bubbles · Coarser ${activeCellSize}° areas · all mapped matches.`
          : `Grid bubbles · ${activeCellSize}° areas · all mapped matches.`
        : mode === 'points'
          ? isInteractive && !nothingToDraw && data?.mode === 'points' && data.truncated
            ? `Points · ${formatCount(data.points.length)} of ${formatCount(data.total)} mapped records (sample).`
            : 'Points · all mapped matches.'
          : `${activeCellSize}° count grid · all mapped matches.`;

  return (
    <section
      className={`panel map-panel${stale ? ' is-stale' : ''}`}
      aria-labelledby="map-title"
      aria-busy={activeLoading || stale}
    >
      <div className="panel__head map-panel__head">
        <div className="map-panel__title-row">
          <h2 className="panel__title" id="map-title">
            Map
          </h2>
          <div className="map-panel__modes segmented" role="group" aria-label="Map mode">
            <button
              type="button"
              className="segmented__option"
              aria-pressed={mode === 'districts'}
              onClick={() => onModeChange('districts')}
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
              <Layers size={15} aria-hidden="true" /> Heatmap
            </button>
          </div>
        </div>

        <div className="map-panel__status-row">
          <p className="panel__sub map-panel__short-state">{shortMapState}</p>
          {stale ? (
            <span className="updating-pill" role="status">
              Updating for current filters…
            </span>
          ) : null}
        </div>
      </div>

      <div className={`map-shell${stale ? ' is-stale' : ''}`}>
        <div
          ref={containerRef}
          className="map-canvas"
          role="application"
          aria-label="Map of matching vehicle records. The tables below list the same data without a map."
        />
        {activeError ? (
          <div className="map-overlay">
            <StateBlock
              kind="error"
              title="Map data could not be loaded"
              detail={activeError}
              action={
                <button
                  type="button"
                  className="button"
                  onClick={() => {
                    if (isDistrictsMode && (geographyError || districtIntegrityError)) {
                      onRetryGeography?.();
                    }
                    if (error || districtIntegrityError || (!onRetryGeography && geographyError)) {
                      onRetry();
                    }
                  }}
                >
                  Try again
                </button>
              }
            />
          </div>
        ) : null}
        {!activeError && activeLoading && (!data || (isDistrictsMode && !stale && !geography && geographyLoading)) ? (
          <div className="map-overlay">
            <StateBlock kind="loading" title="Loading map data…" />
          </div>
        ) : null}
        {!activeError && !activeLoading && !stale && nothingToDraw ? (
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

      <div className="map-panel__appearance">
        <button
          type="button"
          className={`button button--quiet${mode === 'clusters' ? ' is-active' : ''}`}
          aria-pressed={mode === 'clusters'}
          onClick={() => onModeChange('clusters')}
        >
          <Layers size={15} aria-hidden="true" /> Grid bubbles
        </button>

        {mode === 'districts' ? (
          <>
            <label className="field field--inline">
              <span className="field__label">Boundary scheme</span>
              <select
                aria-label="Boundary scheme"
                value={boundaryScheme}
                onChange={(event) =>
                  onBoundarySchemeChange?.(event.target.value as GeographyScheme)
                }
              >
                <option value="police">Police districts</option>
                <option value="community">Community areas</option>
              </select>
            </label>

            <label className="field field--inline">
              <span className="field__label">Color scale</span>
              <select
                aria-label="Color scale"
                value={colorScale}
                onChange={(event) =>
                  onColorScaleChange?.(event.target.value as ColorScaleMode)
                }
              >
                <option value="log">Logarithmic count</option>
                <option value="percentile">Percentile</option>
              </select>
            </label>
          </>
        ) : null}

        {mode === 'heatmap' ? (
          <>
            <label className="field field--inline">
              <span className="field__label">Color scale</span>
              <select
                aria-label="Color scale"
                value={colorScale}
                onChange={(event) =>
                  onColorScaleChange?.(event.target.value as ColorScaleMode)
                }
              >
                <option value="log">Logarithmic count</option>
                <option value="percentile">Percentile</option>
              </select>
            </label>

            <label className="field field--inline">
              <span className="field__label">Cell</span>
              <select
                aria-label="Cell"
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
          </>
        ) : null}
      </div>

      <div className="map-actions-row">
        {onApplyBbox && mode !== 'districts' ? (
          <button
            type="button"
            className="button button--quiet"
            disabled={!isInteractive || activeLoading || stale}
            onClick={applyVisibleArea}
          >
            <Filter size={14} aria-hidden="true" /> Apply visible area
          </button>
        ) : null}

        {bbox && onApplyBbox ? (
          <button
            type="button"
            className="button button--quiet"
            disabled={!isInteractive || activeLoading || stale}
            onClick={() => onApplyBbox(null)}
          >
            <X size={14} aria-hidden="true" /> Clear area bounds
          </button>
        ) : null}

        <button
          type="button"
          className="button button--quiet"
          disabled={!hasCurrentBounds || !isInteractive || activeLoading || stale}
          onClick={fitToResults}
        >
          <Crosshair size={15} aria-hidden="true" /> Fit to results
        </button>

        {mode === 'clusters' ? (
          <div className="segmented" role="group" aria-label="Area colour encoding">
            <button
              type="button"
              className="segmented__option"
              aria-pressed={areaColorMode === 'count'}
              onClick={() => setAreaColorMode('count')}
            >
              Count
            </button>
            <button
              type="button"
              className="segmented__option"
              aria-pressed={areaColorMode === 'types'}
              onClick={() => setAreaColorMode('types')}
            >
              Types
            </button>
          </div>
        ) : null}
      </div>

      <div className="map-footnotes">
        {/* --- Footnotes for Official Districts (Areas Mode) --- */}
        {mode === 'districts' ? (
          <>
            <div className="map-legends-row">
              {isInteractive ? (
                <CountLegend
                  maxCount={maxDistrictCount}
                  theme={theme}
                  continuousScale={colorScale}
                  positiveCounts={positiveDistrictCounts}
                  zeroCount={zeroDistrictCount}
                  caption={
                    boundaryScheme === 'community'
                      ? 'Records per community area'
                      : 'Records per police boundary area'
                  }
                  ariaLabel="Official boundary record scale"
                />
              ) : null}
            </div>

            {stale ? (
              <p className="footnote">
                Updating official boundary record counts for current filters…
              </p>
            ) : null}

            {/* Official District Inspector */}
            {selectedDistrict ? (
              <div
                className={`area-inspector${stale ? ' is-stale' : ''}`}
                role="region"
                aria-label="Selected official area details"
              >
                <div className="area-inspector__head">
                  <div>
                    <h3 className="area-inspector__title">
                      Selected area:{' '}
                      <strong>
                        {formatAdministrativeAreaName(
                          selectedDistrict.id,
                          selectedDistrict.name,
                          boundaryScheme,
                        )}
                      </strong>
                    </h3>
                    <p className="area-inspector__sub">
                      <strong>{formatCount(selectedDistrict.count)}</strong> mapped records (
                      {formatAreaShare(
                        selectedDistrict.count,
                        data?.geography?.assigned ?? mappedTotal,
                      )}{' '}
                      of assigned, {formatAreaShare(selectedDistrict.count, mappedTotal)} of mapped)
                      ·{' '}
                      {boundaryScheme === 'community'
                        ? 'Official community area'
                        : selectedDistrict.id === '31'
                          ? 'Extra source boundary group (31ST)'
                          : 'Official police district'}
                    </p>
                  </div>
                  <div className="area-inspector__actions">
                    {onApplyAreas ? (
                      <button
                        type="button"
                        className="button button--quiet"
                        disabled={!isInteractive || activeLoading || stale}
                        onClick={() =>
                          onApplyAreas([selectedDistrict.id], boundaryScheme)
                        }
                      >
                        <Filter size={13} aria-hidden="true" /> Use this area
                      </button>
                    ) : null}
                    {selectedAreaIds &&
                    selectedAreaIds.includes(selectedDistrict.id) &&
                    selectedAreaScheme === boundaryScheme &&
                    onApplyAreas ? (
                      <button
                        type="button"
                        className="button button--quiet"
                        disabled={!isInteractive || activeLoading || stale}
                        onClick={() => onApplyAreas(null, boundaryScheme)}
                      >
                        <X size={13} aria-hidden="true" /> Clear area filter
                      </button>
                    ) : null}
                    <button
                      type="button"
                      className="button button--quiet"
                      disabled={!isInteractive || activeLoading || stale}
                      onClick={() => {
                        setInspectedDistrictState(null);
                        panTrackerRef.current?.clearPendingIntent();
                        onClearFocus?.();
                      }}
                    >
                      <X size={13} aria-hidden="true" /> Close inspector
                    </button>
                  </div>
                </div>
                <div className="area-inspector__body">
                  <div className="area-inspector__col">
                    <span className="area-inspector__label">Record types:</span>
                    <span className="area-inspector__value">
                      {[...selectedDistrict.byType]
                        .filter((item) => item.count > 0)
                        .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code))
                        .map(
                          (item) =>
                            `${typeLabel(item.code, catalog)} (${item.code}): ${formatCount(
                              item.count,
                            )}`,
                        )
                        .join(' · ') || '—'}
                    </span>
                  </div>
                  <div className="area-inspector__col">
                    <span className="area-inspector__label">Sources:</span>
                    <span className="area-inspector__value">
                      {[...selectedDistrict.bySource]
                        .filter((item) => item.count > 0)
                        .sort((a, b) => b.count - a.count || a.id.localeCompare(b.id))
                        .map(
                          (item) =>
                            `${sourceName(item.id, sourceNames)}: ${formatCount(item.count)}`,
                        )
                        .join(' · ') || '—'}
                    </span>
                  </div>
                </div>
              </div>
            ) : null}

            {/* Accessible Full-Count Table for Official Areas */}
            {!activeError && data?.mode === 'districts' && districtTotal > 0 ? (
              <details
                className={`area-table-block areas-disclosure${stale ? ' is-stale' : ''}`}
                open={districtsOpen}
                onToggle={(event) => setDistrictsOpen(event.currentTarget.open)}
              >
                <summary className="areas-disclosure__summary">
                  <ChevronRight size={14} aria-hidden="true" className="areas-disclosure__chevron" />
                  <span>
                    Browse all {formatCount(districtTotal)}{' '}
                    {boundaryScheme === 'community'
                      ? 'community areas'
                      : districtTotal === 23
                        ? 'police boundary groups (22 districts + Source area 31)'
                        : 'police boundary areas'}
                  </span>
                </summary>
                <div
                  className="table-scroll table-scroll--areas"
                  role="region"
                  tabIndex={0}
                  aria-busy={activeLoading || stale}
                  aria-label={`Official areas ${districtFirst} to ${districtLast} of ${formatCount(
                    districtTotal,
                  )}, sorted by record count`}
                >
                  <table className="data-table data-table--areas">
                    <caption className="visually-hidden">
                      Official administrative areas {districtFirst} to {districtLast} of{' '}
                      {formatCount(districtTotal)}
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">Area</th>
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
                      {pageDistricts.map((item) => {
                        const typeBreakdown = [...item.byType]
                          .filter((t) => t.count > 0)
                          .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code))
                          .map(
                            (t) =>
                              `${typeLabel(t.code, catalog)} (${t.code}): ${formatCount(t.count)}`,
                          )
                          .join(' · ');
                        const sourceBreakdown = [...item.bySource]
                          .filter((s) => s.count > 0)
                          .sort((a, b) => b.count - a.count || a.id.localeCompare(b.id))
                          .map(
                            (s) =>
                              `${sourceName(s.id, sourceNames)}: ${formatCount(s.count)}`,
                          )
                          .join(' · ');

                        const isInspected = selectedDistrict?.id === item.id;
                        const isFilterSelected =
                          selectedAreaScheme === boundaryScheme &&
                          Array.isArray(selectedAreaIds) &&
                          selectedAreaIds.includes(item.id);

                        return (
                          <tr
                            key={item.id}
                            className={isInspected ? 'is-selected' : isFilterSelected ? 'is-filtered' : ''}
                          >
                            <th scope="row" data-label="Area">
                              <strong>
                                {formatAdministrativeAreaName(item.id, item.name, boundaryScheme)}
                              </strong>
                            </th>
                            <td className="num" data-label="Mapped records">
                              <strong>{formatCount(item.count)}</strong>{' '}
                              <span className="muted">
                                ({formatAreaShare(item.count, data.geography?.assigned ?? mappedTotal)})
                              </span>
                            </td>
                            <td data-label="Record types">{typeBreakdown || '—'}</td>
                            <td data-label="Sources">{sourceBreakdown || '—'}</td>
                            <td className="cell-action" data-label="Map">
                              <div className="table-actions-inline">
                                <button
                                  type="button"
                                  className="button button--quiet"
                                  disabled={!isInteractive || activeLoading || stale}
                                  onClick={() => handleInspectDistrict(item, item.feature)}
                                >
                                  <Crosshair size={13} aria-hidden="true" /> Show area
                                  <span className="visually-hidden">
                                    {' '}
                                    {formatAdministrativeAreaName(item.id, item.name, boundaryScheme)}
                                  </span>
                                </button>
                                {onApplyAreas ? (
                                  <button
                                    type="button"
                                    className="button button--quiet"
                                    disabled={!isInteractive || activeLoading || stale}
                                    onClick={() => onApplyAreas([item.id], boundaryScheme)}
                                    title={`Filter Atlas to ${formatAdministrativeAreaName(item.id, item.name, boundaryScheme)}`}
                                  >
                                    <Filter size={13} aria-hidden="true" /> Use this area
                                  </button>
                                ) : null}
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>

                {districtTotal > AREA_PAGE_SIZE ? (
                  <div className="pager pager--compact">
                    <p className="pager__status" role="status">
                      Showing {formatCount(districtFirst)}–{formatCount(districtLast)} of{' '}
                      {formatCount(districtTotal)} areas
                    </p>
                    <div className="pager__buttons">
                      <button
                        type="button"
                        className="button button--quiet"
                        disabled={!canDistrictPrev}
                        onClick={() => {
                          if (!isInteractive || activeLoading || stale) return;
                          setDistrictOffset((cur) => Math.max(0, cur - AREA_PAGE_SIZE));
                        }}
                      >
                        <ChevronLeft size={14} aria-hidden="true" /> Previous areas
                      </button>
                      <button
                        type="button"
                        className="button button--quiet"
                        disabled={!canDistrictNext}
                        onClick={() => {
                          if (!isInteractive || activeLoading || stale) return;
                          setDistrictOffset((cur) => cur + AREA_PAGE_SIZE);
                        }}
                      >
                        Next areas <ChevronRight size={14} aria-hidden="true" />
                      </button>
                    </div>
                  </div>
                ) : null}
              </details>
            ) : null}

            {!activeError && hasMatchedDataScheme && hasMatchedGeoVersion && data?.geography ? (
              <div className="geography-accounting-bar" role="status">
                <span className="geography-accounting__item">
                  <strong>{formatCount(data.geography.assigned)}</strong> assigned to official areas
                </span>
                <span className="geography-accounting__sep">·</span>
                <span className="geography-accounting__item">
                  <strong>{formatCount(data.geography.outside)}</strong> outside boundaries
                </span>
                <span className="geography-accounting__sep">·</span>
                <span className="geography-accounting__item">
                  <strong>{formatCount(data.geography.unmapped)}</strong> unmapped (off map)
                </span>
                {zeroDistrictCount > 0 ? (
                  <>
                    <span className="geography-accounting__sep">·</span>
                    <span className="geography-accounting__item">
                      <strong>{formatCount(zeroDistrictCount)}</strong> areas with 0 records
                    </span>
                  </>
                ) : null}
              </div>
            ) : null}
          </>
        ) : mode === 'clusters' ? (
          <>
            <div className="map-legends-row">
              {areaColorMode === 'count' ? (
                isInteractive && maxClusterCount > 0 ? (
                  <CountLegend
                    maxCount={maxClusterCount}
                    theme={theme}
                    caption="Records per area"
                    ariaLabel="Area count colours"
                    sizeStops={sizeLegend}
                  />
                ) : null
              ) : (
                <>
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
                                r={stop.radius}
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
                </>
              )}
            </div>

            {stale ? (
              <p className="footnote">
                Updating map resolution and record counts for current filters…
              </p>
            ) : null}

            {selectedCluster ? (
              <div
                className={`area-inspector${stale ? ' is-stale' : ''}`}
                role="region"
                aria-label="Selected area details"
              >
                <div className="area-inspector__head">
                  <div>
                    <h3 className="area-inspector__title">
                      Selected area:{' '}
                      <code>
                        {selectedCluster.latitude.toFixed(4)}, {selectedCluster.longitude.toFixed(4)}
                      </code>
                    </h3>
                    <p className="area-inspector__sub">
                      <strong>{formatCount(selectedCluster.count)}</strong> mapped records (
                      {formatAreaShare(selectedCluster.count, mappedTotal)}) · {activeCellSize}° grid
                      area
                    </p>
                  </div>
                  <div className="area-inspector__actions">
                    {onApplyBbox ? (
                      <button
                        type="button"
                        className="button button--quiet"
                        disabled={!isInteractive || loading || stale}
                        onClick={() => handleFilterToArea(selectedCluster)}
                      >
                        <Filter size={13} aria-hidden="true" /> Filter to area
                      </button>
                    ) : null}
                    {onClearFocus ? (
                      <button
                        type="button"
                        className="button button--quiet"
                        disabled={!isInteractive || loading || stale}
                        onClick={onClearFocus}
                      >
                        <X size={13} aria-hidden="true" /> Close inspector
                      </button>
                    ) : null}
                  </div>
                </div>
                <div className="area-inspector__body">
                  <div className="area-inspector__col">
                    <span className="area-inspector__label">Record types:</span>
                    <span className="area-inspector__value">
                      {[...selectedCluster.byType]
                        .filter((item) => item.count > 0)
                        .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code))
                        .map(
                          (item) =>
                            `${typeLabel(item.code, catalog)} (${item.code}): ${formatCount(
                              item.count,
                            )}`,
                        )
                        .join(' · ') || '—'}
                    </span>
                  </div>
                  <div className="area-inspector__col">
                    <span className="area-inspector__label">Sources:</span>
                    <span className="area-inspector__value">
                      {[...selectedCluster.bySource]
                        .filter((item) => item.count > 0)
                        .sort((a, b) => b.count - a.count || a.id.localeCompare(b.id))
                        .map(
                          (item) =>
                            `${sourceName(item.id, sourceNames)}: ${formatCount(item.count)}`,
                        )
                        .join(' · ') || '—'}
                    </span>
                  </div>
                </div>
              </div>
            ) : null}

            {!error && data?.mode === 'clusters' && orderedClusters.length > 0 ? (
              <details
                className={`area-table-block areas-disclosure${stale ? ' is-stale' : ''}`}
                open={areasOpen}
                onToggle={(event) => setAreasOpen(event.currentTarget.open)}
              >
                <summary className="areas-disclosure__summary">
                  <ChevronRight size={14} aria-hidden="true" className="areas-disclosure__chevron" />
                  <span>Browse all {formatCount(areaTotal)} areas</span>
                </summary>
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
                                disabled={!isInteractive || loading || stale}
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
                          if (!isInteractive || loading || stale) return;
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
                          if (!isInteractive || loading || stale) return;
                          setAreaOffset((current) => current + AREA_PAGE_SIZE);
                        }}
                      >
                        Next areas <ChevronRight size={14} aria-hidden="true" />
                      </button>
                    </div>
                  </div>
                ) : null}
              </details>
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
          /* --- Heatmap Mode Footnotes --- */
          <>
            {isInteractive && maxCellCount > 0 ? (
              <CountLegend
                maxCount={maxCellCount}
                theme={theme}
                continuousScale={colorScale}
                positiveCounts={positiveCellCounts}
                caption="Records per cell"
                ariaLabel="Heatmap cell record scale"
              />
            ) : null}

            {stale ? (
              <p className="footnote">Updating map for current filters…</p>
            ) : isInteractive && !nothingToDraw ? (
              <p className="footnote">
                {formatCount(data?.cells.length ?? 0)} cells covering {formatCount(mappedTotal)}{' '}
                mapped records. {describeCellSize(activeCellSize)}. Cells are a plain degree grid,
                colored by {colorScale === 'percentile' ? 'empirical mid-rank percentile' : 'logarithmic count'}.
                Counts are raw record counts: they are not adjusted for population, parked-vehicle
                density, or reporting rates, and they do not show where vehicles are now.
              </p>
            ) : null}

            {/* Accessible table alternative for heatmap cells */}
            {!error && data?.mode === 'heatmap' && cellTotal > 0 ? (
              <details
                className={`area-table-block areas-disclosure${stale ? ' is-stale' : ''}`}
                open={heatmapCellsOpen}
                onToggle={(event) => setHeatmapCellsOpen(event.currentTarget.open)}
              >
                <summary className="areas-disclosure__summary">
                  <ChevronRight size={14} aria-hidden="true" className="areas-disclosure__chevron" />
                  <span>Browse all {formatCount(cellTotal)} count grid cells</span>
                </summary>
                <div
                  className="table-scroll table-scroll--areas"
                  role="region"
                  tabIndex={0}
                  aria-busy={loading || stale}
                  aria-label={`Heatmap cells ${cellFirst} to ${cellLast} of ${formatCount(
                    cellTotal,
                  )}`}
                >
                  <table className="data-table data-table--areas">
                    <caption className="visually-hidden">
                      Heatmap grid cells {cellFirst} to {cellLast} of {formatCount(cellTotal)}
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">Cell centre ({activeCellSize}°)</th>
                        <th scope="col" className="num">
                          Mapped records
                        </th>
                        <th scope="col">Share of mapped</th>
                      </tr>
                    </thead>
                    <tbody>
                      {pageCells.map((c, i) => (
                        <tr key={`${c.latitude}-${c.longitude}-${i}`}>
                          <th scope="row" data-label="Cell centre">
                            <code>
                              {c.latitude.toFixed(4)}, {c.longitude.toFixed(4)}
                            </code>
                          </th>
                          <td className="num" data-label="Mapped records">
                            <strong>{formatCount(c.count)}</strong>
                          </td>
                          <td data-label="Share of mapped">
                            {formatAreaShare(c.count, mappedTotal)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {cellTotal > AREA_PAGE_SIZE ? (
                  <div className="pager pager--compact">
                    <p className="pager__status" role="status">
                      Showing {formatCount(cellFirst)}–{formatCount(cellLast)} of{' '}
                      {formatCount(cellTotal)} cells
                    </p>
                    <div className="pager__buttons">
                      <button
                        type="button"
                        className="button button--quiet"
                        disabled={!canCellPrev}
                        onClick={() => {
                          if (!isInteractive || loading || stale) return;
                          setHeatmapCellOffset((cur) => Math.max(0, cur - AREA_PAGE_SIZE));
                        }}
                      >
                        <ChevronLeft size={14} aria-hidden="true" /> Previous cells
                      </button>
                      <button
                        type="button"
                        className="button button--quiet"
                        disabled={!canCellNext}
                        onClick={() => {
                          if (!isInteractive || loading || stale) return;
                          setHeatmapCellOffset((cur) => cur + AREA_PAGE_SIZE);
                        }}
                      >
                        Next cells <ChevronRight size={14} aria-hidden="true" />
                      </button>
                    </div>
                  </div>
                ) : null}
              </details>
            ) : null}
          </>
        )}

        <p className="footnote map-panel__caveat">
          Positions are approximate hundred-block occurrences (official block coordinates or local
          block centroids), never pound or storage addresses. Counts are source records, not unique
          incidents, rates, or current vehicle locations.
        </p>

        <details className="map-method">
          <summary className="map-method__summary">
            <ChevronRight size={14} aria-hidden="true" className="map-method__chevron" />
            <span>Map method</span>
          </summary>
          <div className="map-method__body">
            {isInteractive &&
            !nothingToDraw &&
            mode === 'clusters' &&
            data?.mode === 'clusters' &&
            data.coarsened ? (
              <p className="map-resolution-banner" role="status">
                <strong>Coarsened area resolution:</strong> Requested{' '}
                {data.requestedCellSize ?? activeCellSize}° at zoom {zoom}, rendered at{' '}
                <strong>{activeCellSize}°</strong> so all {formatCount(data.total)} mapped records
                fit within {formatCount(data.maxClusters ?? 1200)} areas without dropping records.
                Zooming in alone will not produce finer areas while the selected population requires
                coarsening.
              </p>
            ) : null}

            {isInteractive && !nothingToDraw && mode === 'clusters' ? (
              <p className="footnote">{describeClusterMap(data, maxBubbleRadius)}</p>
            ) : null}

            {mode === 'districts' ? (
              <p className="footnote">
                Official boundaries use public City of Chicago boundary snapshots: Police districts
                from dataset <code>24zt-jpfn</code> (22 numbered districts plus Source area 31,
                retained verbatim from the official shapefile without invented administrative
                meaning), and Community areas from dataset <code>igwz-8jzy</code> (77 statistical
                planning areas). Every registered area is reported, including zero counts.
              </p>
            ) : null}

            <p className="footnote">
              Official crime rows sit at the publisher&apos;s block-level coordinates or, where the
              publisher gives none, at a hundred-block centroid derived locally from other official
              reports on the same block; Find My Car rows always sit at such a centroid. Each popup
              and the table say which. The Atlas never maps pound or storage addresses.
            </p>
          </div>
        </details>
      </div>
    </section>
  );
}
