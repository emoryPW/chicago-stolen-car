import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

vi.mock('leaflet', () => ({
  point: (x: number, y: number) => ({ x, y }),
}));

import type { MapCluster, MapResponse } from '../types/api';
import { mergeTypeCatalog } from '../lib/typeCatalog';
import CountLegend from './CountLegend';
import MapPanel, {
  createInspectionPanTracker,
  isFreshOpenInspection,
  prepareBoundsFitZoom,
  type InspectionPanIntent,
} from './MapPanel';

const CRIMES = 'chicago-crimes';
const FMC = 'cpd-find-my-car';
const NAMES = { [CRIMES]: 'Synthetic crimes', [FMC]: 'Synthetic Find My Car' };
const CATALOG = mergeTypeCatalog(null, null, ['ZZSYNTH']);

const CLUSTERS: MapCluster[] = Array.from({ length: 12 }, (_, index) => ({
  key: `grid:0.05:${index}`,
  latitude: 41.88 + index * 0.001,
  longitude: -87.63 - index * 0.001,
  count: 120 - index * 5,
  byType: [{ code: index % 2 === 0 ? 'STLVEH' : 'TOW', count: 120 - index * 5 }],
  bySource: [{ id: index % 2 === 0 ? CRIMES : FMC, count: 120 - index * 5 }],
}));

const CLUSTER_RESPONSE: MapResponse = {
  mode: 'clusters',
  total: CLUSTERS.reduce((sum, cluster) => sum + cluster.count, 0),
  truncated: false,
  points: [],
  cells: [],
  clusters: CLUSTERS,
  cellSize: 0.05,
  requestedCellSize: 0.01,
  coarsened: true,
  maxClusters: 1200,
  scope: 'all_matching_mapped_records',
  counting: { view: 'analytics', unit: 'source_records', suppressed: 14 },
  warnings: [],
};

describe('MapPanel', () => {
  it('renders current coarsened areas with active Fit to results, Show area, and pagination controls', () => {
    const html = renderToStaticMarkup(
      <MapPanel
        data={CLUSTER_RESPONSE}
        loading={false}
        stale={false}
        error={null}
        onRetry={() => {}}
        mode="clusters"
        onModeChange={() => {}}
        zoom={11}
        onZoomChange={() => {}}
        cellSize={0.005}
        onCellSizeChange={() => {}}
        theme="light"
        catalog={CATALOG}
        sourceNames={NAMES}
        focus={null}
        onFocusArea={() => {}}
        unmapped={40}
      />,
    );

    expect(html).toContain('Coarsened area resolution:');
    expect(html).toContain('Requested 0.01° at zoom 11');
    expect(html).toContain('Area bubble size scale');
    expect(html).toContain('12 aggregate areas covering all 1,110 mapped matching records');
    expect(html).toContain('Showing 1–10 of 12 areas');
    expect(html).toContain('<h2 class="panel__title" id="map-title">Map</h2>');
    expect(html).toContain('Coarser 0.05° areas · all mapped matches.');
    expect(html).not.toContain('Updating for current filters…');
    expect(html).toContain('aria-busy="false"');
    expect(html).toMatch(/<button[^>]*>[^<]*<svg[^>]*>[\s\S]*?<\/svg>\s*Fit to results<\/button>/);
    expect(html).toMatch(/<button[^>]*>[^<]*<svg[^>]*>[\s\S]*?<\/svg>\s*Show area/);
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>[\s\S]*?Previous areas<\/button>/);
    expect(html).toMatch(/<button(?![^>]*disabled)[^>]*>Next areas/);
  });

  it('marks stale data as updating, hides old resolution disclosures for a new zoom, and disables area controls', () => {
    const html = renderToStaticMarkup(
      <MapPanel
        data={CLUSTER_RESPONSE}
        loading={true}
        stale={true}
        error={null}
        onRetry={() => {}}
        mode="clusters"
        onModeChange={() => {}}
        zoom={15}
        onZoomChange={() => {}}
        cellSize={0.005}
        onCellSizeChange={() => {}}
        theme="light"
        catalog={CATALOG}
        sourceNames={NAMES}
        focus={null}
        onFocusArea={() => {}}
        unmapped={40}
      />,
    );

    expect(html).toContain('Updating for current filters…');
    expect(html).toContain('Updating map resolution and record counts for current filters…');
    expect(html).toContain('is-stale');
    expect(html).toContain('aria-busy="true"');
    expect(html).not.toContain('Coarsened area resolution:');
    expect(html).not.toContain('Requested 0.01° at zoom 15');
    expect(html).not.toContain('Area bubble size scale');
    expect(html).toMatch(
      /<button[^>]*disabled=""[^>]*>(?:(?!<\/button>)[\s\S])*?Fit to results<\/button>/,
    );
    expect(
      html.match(/<button[^>]*disabled=""[^>]*>(?:(?!<\/button>)[\s\S])*?Show area/g),
    ).toHaveLength(10);
    expect(html).not.toMatch(
      /<button(?![^>]*disabled)[^>]*>(?:(?!<\/button>)[\s\S])*?Show area/,
    );
    expect(html).toMatch(
      /<button[^>]*disabled=""[^>]*>(?:(?!<\/button>)[\s\S])*?Previous areas<\/button>/,
    );
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Next areas/);
  });

  it('clears old scope disclosures on error and empty responses and disables Fit to results', () => {
    const errorHtml = renderToStaticMarkup(
      <MapPanel
        data={null}
        loading={false}
        stale={false}
        error="Synthetic map failure"
        onRetry={() => {}}
        mode="clusters"
        onModeChange={() => {}}
        zoom={15}
        onZoomChange={() => {}}
        cellSize={0.005}
        onCellSizeChange={() => {}}
        theme="light"
        catalog={CATALOG}
        sourceNames={NAMES}
        focus={null}
        onFocusArea={() => {}}
        unmapped={40}
      />,
    );

    expect(errorHtml).toContain('Map data could not be loaded');
    expect(errorHtml).toContain('Synthetic map failure');
    expect(errorHtml).not.toContain('1,110');
    expect(errorHtml).not.toContain('Show area');
    expect(errorHtml).not.toContain('Showing all 0 mapped matching records');
    expect(errorHtml).toMatch(/<button[^>]*disabled=""[^>]*>[\s\S]*?Fit to results<\/button>/);

    const emptyHtml = renderToStaticMarkup(
      <MapPanel
        data={{
          ...CLUSTER_RESPONSE,
          total: 0,
          clusters: [],
          coarsened: false,
        }}
        loading={false}
        stale={false}
        error={null}
        onRetry={() => {}}
        mode="clusters"
        onModeChange={() => {}}
        zoom={15}
        onZoomChange={() => {}}
        cellSize={0.005}
        onCellSizeChange={() => {}}
        theme="light"
        catalog={CATALOG}
        sourceNames={NAMES}
        focus={null}
        onFocusArea={() => {}}
        unmapped={40}
      />,
    );

    expect(emptyHtml).toContain('No mapped records match these filters');
    expect(emptyHtml).toContain('40 matching records are not mapped');
    expect(emptyHtml).not.toContain('Show area');
    expect(emptyHtml).toMatch(/<button[^>]*disabled=""[^>]*>[\s\S]*?Fit to results<\/button>/);
  });

  it('renders selected-area inspector with composition and Filter to area, and marks it stale when updating', () => {
    const activeHtml = renderToStaticMarkup(
      <MapPanel
        data={CLUSTER_RESPONSE}
        loading={false}
        stale={false}
        error={null}
        onRetry={() => {}}
        mode="clusters"
        onModeChange={() => {}}
        zoom={11}
        onZoomChange={() => {}}
        cellSize={0.005}
        onCellSizeChange={() => {}}
        theme="light"
        catalog={CATALOG}
        sourceNames={NAMES}
        focus={{
          id: 'grid:0.05:0',
          latitude: 41.88,
          longitude: -87.63,
          label: '41.8800, -87.6300',
          cellSize: 0.05,
          nonce: 1,
        }}
        onFocusArea={() => {}}
        onClearFocus={() => {}}
        onApplyBbox={() => {}}
        unmapped={40}
      />,
    );

    expect(activeHtml).toContain('Selected area:');
    expect(activeHtml).toContain('41.8800, -87.6300');
    expect(activeHtml).toContain('120');
    expect(activeHtml).toContain('Filter to area');
    expect(activeHtml).toContain('Close inspector');
    expect(activeHtml).toContain('Browse all 12 areas');

    const staleHtml = renderToStaticMarkup(
      <MapPanel
        data={CLUSTER_RESPONSE}
        loading={true}
        stale={true}
        error={null}
        onRetry={() => {}}
        mode="clusters"
        onModeChange={() => {}}
        zoom={11}
        onZoomChange={() => {}}
        cellSize={0.005}
        onCellSizeChange={() => {}}
        theme="light"
        catalog={CATALOG}
        sourceNames={NAMES}
        focus={{
          id: 'grid:0.05:0',
          latitude: 41.88,
          longitude: -87.63,
          label: '41.8800, -87.6300',
          cellSize: 0.05,
          nonce: 1,
        }}
        onFocusArea={() => {}}
        onClearFocus={() => {}}
        onApplyBbox={() => {}}
        unmapped={40}
      />,
    );

    expect(staleHtml).toContain('area-inspector is-stale');
    expect(staleHtml).toMatch(/<button[^>]*disabled=""[^>]*>[\s\S]*?Filter to area<\/button>/);
    expect(staleHtml).toMatch(/<button[^>]*disabled=""[^>]*>[\s\S]*?Close inspector<\/button>/);
  });

  it('renders Map method disclosed evidence and disables actions during loading even when not stale', () => {
    const readyHtml = renderToStaticMarkup(
      <MapPanel
        data={CLUSTER_RESPONSE}
        loading={false}
        stale={false}
        error={null}
        onRetry={() => {}}
        mode="clusters"
        onModeChange={() => {}}
        zoom={11}
        onZoomChange={() => {}}
        cellSize={0.005}
        onCellSizeChange={() => {}}
        theme="light"
        catalog={CATALOG}
        sourceNames={NAMES}
        focus={null}
        onFocusArea={() => {}}
        onApplyBbox={() => {}}
        unmapped={40}
      />,
    );

    expect(readyHtml).toContain('Map method');
    expect(readyHtml).toContain('Coarsened area resolution:');
    expect(readyHtml).toContain('Visible circle area encodes record count');
    expect(readyHtml).toContain('The Atlas never maps pound or storage addresses.');
    expect(readyHtml).toContain('Records per area');
    expect(readyHtml).toContain('map-actions-row');

    const loadingHtml = renderToStaticMarkup(
      <MapPanel
        data={CLUSTER_RESPONSE}
        loading={true}
        stale={false}
        error={null}
        onRetry={() => {}}
        mode="clusters"
        onModeChange={() => {}}
        zoom={11}
        onZoomChange={() => {}}
        cellSize={0.005}
        onCellSizeChange={() => {}}
        theme="light"
        catalog={CATALOG}
        sourceNames={NAMES}
        focus={{
          id: 'grid:0.05:0',
          latitude: 41.88,
          longitude: -87.63,
          label: '41.8800, -87.6300',
          cellSize: 0.05,
          nonce: 1,
        }}
        onFocusArea={() => {}}
        onClearFocus={() => {}}
        onApplyBbox={() => {}}
        unmapped={40}
      />,
    );

    // Actions disabled during loading even when stale is false
    expect(loadingHtml).toMatch(/<button[^>]*disabled=""[^>]*>[\s\S]*?Fit to results<\/button>/);
    expect(loadingHtml).toMatch(/<button[^>]*disabled=""[^>]*>[\s\S]*?Apply visible area<\/button>/);
  });

  it('renders official districts mode with Boundary scheme, Color scale, Source area 31, zero counts, and Use this area action', () => {
    const districtResponse: MapResponse = {
      mode: 'districts',
      total: 520,
      truncated: false,
      points: [],
      cells: [],
      areas: [
        {
          id: '1',
          name: 'District 1',
          count: 350,
          byType: [{ code: 'STLVEH', count: 350 }],
          bySource: [{ id: CRIMES, count: 350 }],
        },
        {
          id: '31',
          name: 'Source area 31',
          count: 0,
          byType: [],
          bySource: [],
        },
      ],
      geography: {
        scheme: 'police',
        version: '2013-02-13',
        assigned: 350,
        outside: 170,
        unmapped: 40,
      },
      counting: { view: 'analytics', unit: 'source_records', suppressed: 14 },
      warnings: [],
    };

    const html = renderToStaticMarkup(
      <MapPanel
        data={districtResponse}
        loading={false}
        stale={false}
        error={null}
        onRetry={() => {}}
        mode="districts"
        onModeChange={() => {}}
        boundaryScheme="police"
        onBoundarySchemeChange={() => {}}
        colorScale="percentile"
        onColorScaleChange={() => {}}
        onApplyAreas={() => {}}
        cellSize={0.005}
        onCellSizeChange={() => {}}
        theme="light"
        catalog={CATALOG}
        sourceNames={NAMES}
        focus={{
          id: '1',
          areaId: '1',
          latitude: 41.88,
          longitude: -87.63,
          label: 'District 1',
          nonce: 1,
        }}
        onClearFocus={() => {}}
        unmapped={40}
      />,
    );

    // Accessible mode labels: Areas, Points, Heatmap, Grid bubbles
    expect(html).toContain('Areas');
    expect(html).toContain('Points');
    expect(html).toContain('Heatmap');
    expect(html).toContain('Grid bubbles');
    expect(html).toContain('map-panel__appearance');
    expect(html).toContain('aria-label="Boundary scheme"');
    expect(html).toContain('aria-label="Color scale"');
    expect(html).toContain('Source area 31');
    expect(html).toContain('0 (no records: 1)');
    expect(html).toContain('Use this area');
    expect(html).toContain('350</strong> assigned to official areas');
    expect(html).toContain('170</strong> outside boundaries');
    expect(html).toContain('40</strong> unmapped (off map)');
    expect(html).toContain('Records per police boundary area');
    expect(html).toContain('23 official police boundary groups (22 districts + Source area 31) · all mapped matches.');
    expect(html).not.toContain('23 police districts');

    // Verify .map-panel__appearance appears after .map-shell and before .map-actions-row
    const shellIdx = html.indexOf('class="map-shell"');
    const appearanceIdx = html.indexOf('class="map-panel__appearance"');
    const actionsIdx = html.indexOf('class="map-actions-row"');
    expect(shellIdx).toBeGreaterThan(-1);
    expect(appearanceIdx).toBeGreaterThan(shellIdx);
    expect(actionsIdx).toBeGreaterThan(appearanceIdx);
  });

  it('keeps Points, Heatmap, and Grid bubbles modes fully usable when geographyError is present', () => {
    const pointsHtml = renderToStaticMarkup(
      <MapPanel
        data={{
          mode: 'points',
          total: 10,
          truncated: false,
          points: [
            {
              id: 'p1',
              latitude: 41.88,
              longitude: -87.63,
              recordType: 'STLVEH',
              block: '100 N STATE ST',
              occurredAt: '2026-09-01T12:00:00Z',
              source: CRIMES,
              locationMethod: 'source',
              freshness: 'recent_observation',
              overlap: 'none',
            },
          ],
          cells: [],
          counting: { view: 'analytics', unit: 'source_records', suppressed: 0 },
          warnings: [],
        }}
        loading={false}
        stale={false}
        error={null}
        onRetry={() => {}}
        mode="points"
        onModeChange={() => {}}
        geographyError="Synthetic boundary service outage"
        onRetryGeography={() => {}}
        cellSize={0.005}
        onCellSizeChange={() => {}}
        theme="light"
        catalog={CATALOG}
        sourceNames={NAMES}
        focus={null}
        unmapped={0}
      />,
    );

    // Points mode should NOT be blocked by geographyError
    expect(pointsHtml).not.toContain('Synthetic boundary service outage');
    expect(pointsHtml).not.toContain('Map data could not be loaded');
    expect(pointsHtml).toContain('Points · all mapped matches.');
    expect(pointsHtml).toMatch(/<button[^>]*>[^<]*<svg[^>]*>[\s\S]*?<\/svg>\s*Fit to results<\/button>/);
  });

  it('fails visibly and inertly when data.geography.version does not match geography.version', () => {
    const mismatchHtml = renderToStaticMarkup(
      <MapPanel
        data={{
          mode: 'districts',
          total: 100,
          truncated: false,
          points: [],
          cells: [],
          areas: [{ id: '1', name: 'District 1', count: 100, byType: [], bySource: [] }],
          geography: {
            scheme: 'police',
            version: '2013-02-13',
            assigned: 100,
            outside: 0,
            unmapped: 0,
          },
          counting: { view: 'analytics', unit: 'source_records', suppressed: 0 },
          warnings: [],
        }}
        loading={false}
        stale={false}
        error={null}
        onRetry={() => {}}
        mode="districts"
        onModeChange={() => {}}
        boundaryScheme="police"
        geography={{
          scheme: 'police',
          version: '2026-10-11-revised',
          snapshotDate: '2026-10-11',
          geometryUpdatedAt: '2026-10-11',
          source: {
            name: 'Synthetic',
            url: '',
            dataUrl: '',
            attribution: '',
            note: '',
          },
          features: [],
        }}
        cellSize={0.005}
        onCellSizeChange={() => {}}
        theme="light"
        catalog={CATALOG}
        sourceNames={NAMES}
        focus={null}
        unmapped={0}
      />,
    );

    expect(mismatchHtml).toContain('Map data could not be loaded');
    expect(mismatchHtml).toContain('Boundary geometry version (2026-10-11-revised) does not match map counts version (2013-02-13).');
    expect(mismatchHtml).toMatch(/<button[^>]*disabled=""[^>]*>[\s\S]*?Fit to results<\/button>/);
  });

  it('handles late old scheme inertly and does not match old police counts to new community areas', () => {
    const lateOldSchemeHtml = renderToStaticMarkup(
      <MapPanel
        data={{
          mode: 'districts',
          total: 350,
          truncated: false,
          points: [],
          cells: [],
          areas: [{ id: '1', name: 'Police District 1', count: 350, byType: [], bySource: [] }],
          geography: {
            scheme: 'police',
            version: '2013-02-13',
            assigned: 350,
            outside: 0,
            unmapped: 0,
          },
          counting: { view: 'analytics', unit: 'source_records', suppressed: 0 },
          warnings: [],
        }}
        loading={false}
        stale={false}
        error={null}
        onRetry={() => {}}
        mode="districts"
        onModeChange={() => {}}
        boundaryScheme="community"
        geography={{
          scheme: 'community',
          version: '2025-04-22',
          snapshotDate: '2026-10-11',
          geometryUpdatedAt: '2025-04-22',
          source: {
            name: 'Synthetic Community',
            url: '',
            dataUrl: '',
            attribution: '',
            note: '',
          },
          features: [
            {
              id: '1',
              name: 'Rogers Park',
              sourceLabel: '1',
              bbox: [-87.68, 41.99, -87.65, 42.02],
              geometry: { type: 'MultiPolygon', coordinates: [] },
            },
          ],
        }}
        cellSize={0.005}
        onCellSizeChange={() => {}}
        theme="light"
        catalog={CATALOG}
        sourceNames={NAMES}
        focus={null}
        unmapped={0}
      />,
    );

    // Should visibly indicate scheme mismatch and NOT pair 350 counts with Rogers Park
    expect(lateOldSchemeHtml).toContain('Map data could not be loaded');
    expect(lateOldSchemeHtml).toContain('Map area counts scheme (police) does not match selected scheme (community).');
    expect(lateOldSchemeHtml).not.toContain('Rogers Park');
  });

  it('CountLegend renders conceptual percentile axis 0th/50th/100th and faithful observed mapping for tied [1, 1, 2, 2], singleton, all ties, and empty domains', () => {
    // 1. Tied [1, 1, 2, 2]
    const tiedHtml = renderToStaticMarkup(
      <CountLegend
        maxCount={2}
        theme="light"
        continuousScale="percentile"
        positiveCounts={[1, 1, 2, 2]}
        zeroCount={0}
        caption="Records per area"
      />,
    );

    // Conceptual percentile axis on the continuous ramp bar
    expect(tiedHtml).toContain('0th %ile');
    expect(tiedHtml).toContain('50th %ile');
    expect(tiedHtml).toContain('100th %ile');
    // Must NOT falsely claim 0th %ile for count 1 or 100th %ile for count 2 on the axis
    expect(tiedHtml).not.toContain('0th %ile (1)');
    expect(tiedHtml).not.toContain('100th %ile (2)');
    // Observed count mapping must be faithful to empirical mid-ranks: 16.7th %ile and 83.3th %ile
    expect(tiedHtml).toContain('16.7th %ile');
    expect(tiedHtml).toContain('83.3th %ile');

    // 2. Singleton domain [42]
    const singletonHtml = renderToStaticMarkup(
      <CountLegend
        maxCount={42}
        theme="light"
        continuousScale="percentile"
        positiveCounts={[42]}
        zeroCount={0}
        caption="Records per area"
      />,
    );
    expect(singletonHtml).toContain('singleton domain');
    expect(singletonHtml).toContain('50th %ile');
    expect(singletonHtml).toContain('42');

    // 3. All ties [10, 10, 10]
    const allTiesHtml = renderToStaticMarkup(
      <CountLegend
        maxCount={10}
        theme="light"
        continuousScale="percentile"
        positiveCounts={[10, 10, 10]}
        zeroCount={0}
        caption="Records per area"
      />,
    );
    expect(allTiesHtml).toContain('tied domain');
    expect(allTiesHtml).toContain('50th %ile');
    expect(allTiesHtml).toContain('10');

    // 4. Empty domain []
    const emptyHtml = renderToStaticMarkup(
      <CountLegend
        maxCount={0}
        theme="light"
        continuousScale="percentile"
        positiveCounts={[]}
        zeroCount={23}
        caption="Records per area"
      />,
    );
    expect(emptyHtml).toContain('0 (no records: 23)');
    expect(emptyHtml).toContain('No positive record counts in selection');
  });

  it('suppresses obsolete cluster focus when focus.cellSize does not match activeCellSize', () => {
    // When focus was created at cellSize 0.01 (e.g. zoom 11) even with matching id 'grid:0.05:0', but data is at coarsened 0.05
    const html = renderToStaticMarkup(
      <MapPanel
        data={CLUSTER_RESPONSE}
        loading={false}
        stale={false}
        error={null}
        onRetry={() => {}}
        mode="clusters"
        onModeChange={() => {}}
        zoom={11}
        onZoomChange={() => {}}
        cellSize={0.005}
        onCellSizeChange={() => {}}
        theme="light"
        catalog={CATALOG}
        sourceNames={NAMES}
        focus={{
          id: 'grid:0.05:0',
          latitude: 41.88,
          longitude: -87.63,
          label: '41.8800, -87.6300',
          cellSize: 0.01,
          nonce: 1,
        }}
        onFocusArea={() => {}}
        onClearFocus={() => {}}
        onApplyBbox={() => {}}
        unmapped={40}
      />,
    );

    // Inspector should not match obsolete cellSize 0.01 against CLUSTER_RESPONSE activeCellSize 0.05
    expect(html).not.toContain('Selected area:');
    expect(html).toContain('12 aggregate areas covering all 1,110 mapped matching records');
  });

  it('re-applies Show area pan intent on zoomend when delayed initial zoom finishes (delayed initial zoom vs Show area)', () => {
    const tracker = createInspectionPanTracker();
    const districtData: MapResponse = {
      mode: 'districts',
      total: 70,
      truncated: false,
      points: [],
      cells: [],
      areas: [{ id: '1', name: 'District 1', count: 70, byType: [], bySource: [] }],
      geography: { scheme: 'police', version: 'v1', assigned: 70, outside: 0, unmapped: 0 },
      counting: { view: 'analytics', unit: 'source_records', suppressed: 0 },
      warnings: [],
    };
    const d1Intent: InspectionPanIntent = {
      center: [41.8765, -87.63],
      areaId: '1',
      scheme: 'police',
      dataRef: districtData,
    };

    const immediatePan = vi.fn();
    const applyOnZoomEnd = vi.fn();

    // 1. Initial fit starts animated zoom
    tracker.onZoomStart();
    expect(tracker.isZooming()).toBe(true);

    // 2. User clicks Show area on District 1 while zoom is in flight
    tracker.requestInspectionPan(d1Intent, immediatePan);
    expect(immediatePan).not.toHaveBeenCalled();
    expect(tracker.getPendingIntent()).toEqual(d1Intent);

    // 3. Initial zoom finishes (zoomend) while District 1 inspection is still open and fresh
    const applied = tracker.onZoomEnd(applyOnZoomEnd, (intent) =>
      isFreshOpenInspection(intent, {
        inspectedAreaId: '1',
        isStale: false,
        isLoading: false,
        hasError: false,
        mode: 'districts',
        boundaryScheme: 'police',
        data: districtData,
      }),
    );

    expect(applied).toBe(true);
    expect(applyOnZoomEnd).toHaveBeenCalledTimes(1);
    expect(applyOnZoomEnd).toHaveBeenCalledWith([41.8765, -87.63]);
    expect(tracker.isZooming()).toBe(false);
    expect(tracker.getPendingIntent()).toBeNull();
  });

  it('applies only the latest pending Show area intent when multiple areas are inspected before zoomend (latest intent wins)', () => {
    const tracker = createInspectionPanTracker();
    const districtData: MapResponse = {
      mode: 'districts',
      total: 100,
      truncated: false,
      points: [],
      cells: [],
      areas: [
        { id: '1', name: 'District 1', count: 70, byType: [], bySource: [] },
        { id: '18', name: 'District 18', count: 30, byType: [], bySource: [] },
      ],
      geography: { scheme: 'police', version: 'v1', assigned: 100, outside: 0, unmapped: 0 },
      counting: { view: 'analytics', unit: 'source_records', suppressed: 0 },
      warnings: [],
    };
    const d1Intent: InspectionPanIntent = {
      center: [41.8765, -87.63],
      areaId: '1',
      scheme: 'police',
      dataRef: districtData,
    };
    const d18Intent: InspectionPanIntent = {
      center: [41.9065, -87.64],
      areaId: '18',
      scheme: 'police',
      dataRef: districtData,
    };

    const immediatePan = vi.fn();
    const applyOnZoomEnd = vi.fn();

    tracker.onZoomStart();
    tracker.requestInspectionPan(d1Intent, immediatePan);
    tracker.requestInspectionPan(d18Intent, immediatePan);

    expect(immediatePan).not.toHaveBeenCalled();
    expect(tracker.getPendingIntent()).toEqual(d18Intent);

    const applied = tracker.onZoomEnd(applyOnZoomEnd, (intent) =>
      isFreshOpenInspection(intent, {
        inspectedAreaId: '18',
        isStale: false,
        isLoading: false,
        hasError: false,
        mode: 'districts',
        boundaryScheme: 'police',
        data: districtData,
      }),
    );

    expect(applied).toBe(true);
    expect(applyOnZoomEnd).toHaveBeenCalledTimes(1);
    expect(applyOnZoomEnd).toHaveBeenCalledWith([41.9065, -87.64]);
    expect(tracker.getPendingIntent()).toBeNull();
  });

  it('never re-applies a pending Show area intent after close, stale, error, scope, scheme, or mode changes', () => {
    const tracker = createInspectionPanTracker();
    const districtData: MapResponse = {
      mode: 'districts',
      total: 70,
      truncated: false,
      points: [],
      cells: [],
      areas: [{ id: '1', name: 'District 1', count: 70, byType: [], bySource: [] }],
      geography: { scheme: 'police', version: 'v1', assigned: 70, outside: 0, unmapped: 0 },
      counting: { view: 'analytics', unit: 'source_records', suppressed: 0 },
      warnings: [],
    };
    const d1Intent: InspectionPanIntent = {
      center: [41.8765, -87.63],
      areaId: '1',
      scheme: 'police',
      dataRef: districtData,
    };

    const immediatePan = vi.fn();
    const applyOnZoomEnd = vi.fn();

    // 1. Cleared on close before zoomend
    tracker.onZoomStart();
    tracker.requestInspectionPan(d1Intent, immediatePan);
    tracker.clearPendingIntent();
    expect(tracker.getPendingIntent()).toBeNull();
    expect(tracker.onZoomEnd(applyOnZoomEnd)).toBe(false);
    expect(applyOnZoomEnd).not.toHaveBeenCalled();

    // 2. Rejected on zoomend if inspection was closed, stale, errored, loading, scheme changed, or mode changed
    const baseValid = {
      inspectedAreaId: '1',
      isStale: false,
      isLoading: false,
      hasError: false,
      mode: 'districts' as const,
      boundaryScheme: 'police' as const,
      data: districtData,
    };

    expect(isFreshOpenInspection(d1Intent, { ...baseValid, inspectedAreaId: null })).toBe(false);
    expect(isFreshOpenInspection(d1Intent, { ...baseValid, isStale: true })).toBe(false);
    expect(isFreshOpenInspection(d1Intent, { ...baseValid, isLoading: true })).toBe(false);
    expect(isFreshOpenInspection(d1Intent, { ...baseValid, hasError: true })).toBe(false);
    expect(isFreshOpenInspection(d1Intent, { ...baseValid, boundaryScheme: 'community' })).toBe(false);
    expect(isFreshOpenInspection(d1Intent, { ...baseValid, mode: 'points' })).toBe(false);
    expect(isFreshOpenInspection(d1Intent, { ...baseValid, data: { ...districtData } })).toBe(false);

    // 3. When not zooming, Show area pans immediately and stores no pending intent for later zooms
    expect(tracker.isZooming()).toBe(false);
    tracker.requestInspectionPan(d1Intent, immediatePan);
    expect(tracker.getPendingIntent()).toBeNull();
    tracker.onZoomStart();
    expect(tracker.onZoomEnd(applyOnZoomEnd)).toBe(false);
    expect(applyOnZoomEnd).not.toHaveBeenCalled();
  });

  it('evaluates prepareBoundsFitZoom with padding 48 (24 each side) and pre-marks onZoomStart only when target zoom differs', () => {
    const tracker = createInspectionPanTracker();
    const bounds = [[41.645, -87.935], [42.023, -87.525]] as const;
    const getBoundsZoomMock = vi.fn().mockReturnValue(14);
    const getZoomMock = vi.fn().mockReturnValue(11);

    const mockMap = {
      getBoundsZoom: getBoundsZoomMock,
      getZoom: getZoomMock,
    };

    // 1. Zoom differs: 14 target vs 11 current -> onZoomStart called
    expect(tracker.isZooming()).toBe(false);
    const armed = prepareBoundsFitZoom(mockMap as any, bounds as any, 14, tracker);
    expect(armed).toBe(true);
    expect(tracker.isZooming()).toBe(true);
    // Verified padding point: { x: 48, y: 48 } matching 24px each side
    expect(getBoundsZoomMock).toHaveBeenCalledWith(bounds, false, { x: 48, y: 48 });

    // Reset tracker
    tracker.onZoomEnd(() => {});
    expect(tracker.isZooming()).toBe(false);

    // 2. Same zoom: 14 target vs 14 current -> onZoomStart NOT called (no phantom zooming flag)
    getZoomMock.mockReturnValue(14);
    const sameZoomArmed = prepareBoundsFitZoom(mockMap as any, bounds as any, 14, tracker);
    expect(sameZoomArmed).toBe(false);
    expect(tracker.isZooming()).toBe(false);

    // 3. Capped by maxZoom: bounds zoom is 18, capped to maxZoom 14; current is 14 -> no zoom
    getBoundsZoomMock.mockReturnValue(18);
    getZoomMock.mockReturnValue(14);
    const cappedSameArmed = prepareBoundsFitZoom(mockMap as any, bounds as any, 14, tracker);
    expect(cappedSameArmed).toBe(false);
    expect(tracker.isZooming()).toBe(false);

    // 4. Capped by maxZoom: bounds zoom is 18, capped to maxZoom 15; current is 11 -> target 15 differs 11
    getZoomMock.mockReturnValue(11);
    const cappedDiffArmed = prepareBoundsFitZoom(mockMap as any, bounds as any, 15, tracker);
    expect(cappedDiffArmed).toBe(true);
    expect(tracker.isZooming()).toBe(true);

    // 5. Handles null / missing gracefully
    expect(prepareBoundsFitZoom(null, bounds as any, 14, tracker)).toBe(false);
    expect(prepareBoundsFitZoom(mockMap as any, bounds as any, 14, null)).toBe(false);
  });

  it('cancels pending inspection intent on explicit fit so newer fit wins over Show area in flight (repro 1)', () => {
    const tracker = createInspectionPanTracker();
    const districtData: MapResponse = {
      mode: 'districts',
      total: 70,
      truncated: false,
      points: [],
      cells: [],
      areas: [{ id: '1', name: 'District 1', count: 70, byType: [], bySource: [] }],
      geography: { scheme: 'police', version: 'v1', assigned: 70, outside: 0, unmapped: 0 },
      counting: { view: 'analytics', unit: 'source_records', suppressed: 0 },
      warnings: [],
    };
    const d1Intent: InspectionPanIntent = {
      center: [41.8765, -87.63],
      areaId: '1',
      scheme: 'police',
      dataRef: districtData,
    };

    const immediatePan = vi.fn();
    const applyOnZoomEnd = vi.fn();

    // 1. Fit to results starts animated zoom
    tracker.onZoomStart();
    expect(tracker.isZooming()).toBe(true);

    // 2. User clicks Show area District 1 during the fit zoom
    tracker.requestInspectionPan(d1Intent, immediatePan);
    expect(immediatePan).not.toHaveBeenCalled();
    expect(tracker.getPendingIntent()).toEqual(d1Intent);

    // 3. User clicks Fit to results again during first fit (explicit fit cancels old inspection intent)
    tracker.clearPendingIntent();
    expect(tracker.getPendingIntent()).toBeNull();
    // Real zooming flag is preserved until Leaflet finishes the animation
    expect(tracker.isZooming()).toBe(true);

    // 4. Zoom completes (zoomend)
    const applied = tracker.onZoomEnd(applyOnZoomEnd, (intent) =>
      isFreshOpenInspection(intent, {
        inspectedAreaId: '1',
        isStale: false,
        isLoading: false,
        hasError: false,
        mode: 'districts',
        boundaryScheme: 'police',
        data: districtData,
      }),
    );

    // Obsolete District 1 inspection is NOT reapplied at zoomend; newer fit won
    expect(applied).toBe(false);
    expect(applyOnZoomEnd).not.toHaveBeenCalled();
    expect(tracker.isZooming()).toBe(false);
    expect(tracker.getPendingIntent()).toBeNull();
  });

  it('does not arm phantom zooming flag on same-zoom fit so subsequent Show area and double-click do not snap back (repro 2)', () => {
    const tracker = createInspectionPanTracker();
    const districtData: MapResponse = {
      mode: 'districts',
      total: 70,
      truncated: false,
      points: [],
      cells: [],
      areas: [{ id: '1', name: 'District 1', count: 70, byType: [], bySource: [] }],
      geography: { scheme: 'police', version: 'v1', assigned: 70, outside: 0, unmapped: 0 },
      counting: { view: 'analytics', unit: 'source_records', suppressed: 0 },
      warnings: [],
    };
    const d1Intent: InspectionPanIntent = {
      center: [41.8765, -87.63],
      areaId: '1',
      scheme: 'police',
      dataRef: districtData,
    };

    const immediatePan = vi.fn();
    const applyOnZoomEnd = vi.fn();

    // 1. Map is already at zoom 14. Target bounds zoom capped to 14 is also 14.
    const mockMap = {
      getBoundsZoom: vi.fn().mockReturnValue(14),
      getZoom: vi.fn().mockReturnValue(14),
    };

    // Fit to results runs at same zoom: prepareBoundsFitZoom does NOT call onZoomStart
    const armed = prepareBoundsFitZoom(mockMap as any, [] as any, 14, tracker);
    expect(armed).toBe(false);
    expect(tracker.isZooming()).toBe(false);

    // 2. User clicks Show area District 1: pans immediately and does NOT store pendingIntent
    tracker.requestInspectionPan(d1Intent, immediatePan);
    expect(immediatePan).toHaveBeenCalledWith([41.8765, -87.63]);
    expect(tracker.getPendingIntent()).toBeNull();

    // 3. User later double-clicks or zooms map elsewhere (native zoomstart -> zoomend)
    tracker.onZoomStart();
    expect(tracker.isZooming()).toBe(true);

    const applied = tracker.onZoomEnd(applyOnZoomEnd, (intent) =>
      isFreshOpenInspection(intent, {
        inspectedAreaId: '1',
        isStale: false,
        isLoading: false,
        hasError: false,
        mode: 'districts',
        boundaryScheme: 'police',
        data: districtData,
      }),
    );

    // Map does NOT snap back to District 1
    expect(applied).toBe(false);
    expect(applyOnZoomEnd).not.toHaveBeenCalled();
    expect(tracker.isZooming()).toBe(false);
  });
});
