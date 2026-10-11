import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

vi.mock('leaflet', () => ({}));

import type { MapCluster, MapResponse } from '../types/api';
import { mergeTypeCatalog } from '../lib/typeCatalog';
import MapPanel from './MapPanel';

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
});
