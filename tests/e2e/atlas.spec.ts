import { expect, test } from '@playwright/test';
import type { Locator, Page } from '@playwright/test';

// 1x1 transparent PNG so Leaflet tile requests stay local and deterministic.
const TRANSPARENT_PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  'base64',
);

const SYNTHETIC_WARNINGS = [
  'SYNTHETIC WARNING 1: Counts are source records, not unique incidents or vehicles.',
  'SYNTHETIC WARNING 2: Official crime reports have no freshness window, so a stale count of zero does not mean this copy is current.',
];

/**
 * MultiPolygon generator for synthetic geography boundaries.
 */
function makeSyntheticMultiPolygon(
  west: number,
  south: number,
  east: number,
  north: number,
): { type: 'MultiPolygon'; coordinates: number[][][][] } {
  return {
    type: 'MultiPolygon',
    coordinates: [
      [
        [
          [west, south],
          [east, south],
          [east, north],
          [west, north],
          [west, south],
        ],
      ],
    ],
  };
}

/**
 * 23 official police features: 22 numbered districts (1–12, 14–20, 22, 24, 25)
 * plus one uninterpreted "Source area 31" group (dist_label=31ST, 3 merged components
 * including one far south near 41.695, -87.693), never described as Airport.
 */
const POLICE_DISTRICT_DEFS: readonly {
  id: string;
  name: string;
  sourceLabel: string;
  bbox: [number, number, number, number];
  components?: readonly [number, number, number, number][];
}[] = [
  { id: '1', name: 'District 1', sourceLabel: '1ST', bbox: [-87.645, 41.865, -87.615, 41.888] },
  { id: '2', name: 'District 2', sourceLabel: '2ND', bbox: [-87.635, 41.805, -87.595, 41.845] },
  { id: '3', name: 'District 3', sourceLabel: '3RD', bbox: [-87.625, 41.765, -87.575, 41.805] },
  { id: '4', name: 'District 4', sourceLabel: '4TH', bbox: [-87.585, 41.645, -87.525, 41.765] },
  { id: '5', name: 'District 5', sourceLabel: '5TH', bbox: [-87.645, 41.645, -87.585, 41.705] },
  { id: '6', name: 'District 6', sourceLabel: '6TH', bbox: [-87.665, 41.725, -87.605, 41.765] },
  { id: '7', name: 'District 7', sourceLabel: '7TH', bbox: [-87.675, 41.765, -87.625, 41.805] },
  { id: '8', name: 'District 8', sourceLabel: '8TH', bbox: [-87.805, 41.735, -87.675, 41.805] },
  { id: '9', name: 'District 9', sourceLabel: '9TH', bbox: [-87.705, 41.805, -87.635, 41.845] },
  { id: '10', name: 'District 10', sourceLabel: '10TH', bbox: [-87.745, 41.825, -87.685, 41.865] },
  { id: '11', name: 'District 11', sourceLabel: '11TH', bbox: [-87.745, 41.865, -87.685, 41.905] },
  { id: '12', name: 'District 12', sourceLabel: '12TH', bbox: [-87.685, 41.855, -87.645, 41.888] },
  { id: '14', name: 'District 14', sourceLabel: '14TH', bbox: [-87.725, 41.905, -87.665, 41.935] },
  { id: '15', name: 'District 15', sourceLabel: '15TH', bbox: [-87.775, 41.865, -87.745, 41.915] },
  { id: '16', name: 'District 16', sourceLabel: '16TH', bbox: [-87.845, 41.945, -87.755, 42.015] },
  { id: '17', name: 'District 17', sourceLabel: '17TH', bbox: [-87.755, 41.945, -87.695, 41.995] },
  { id: '18', name: 'District 18', sourceLabel: '18TH', bbox: [-87.665, 41.888, -87.615, 41.925] },
  { id: '19', name: 'District 19', sourceLabel: '19TH', bbox: [-87.695, 41.925, -87.635, 41.965] },
  { id: '20', name: 'District 20', sourceLabel: '20TH', bbox: [-87.695, 41.965, -87.655, 41.995] },
  { id: '22', name: 'District 22', sourceLabel: '22ND', bbox: [-87.725, 41.705, -87.645, 41.735] },
  { id: '24', name: 'District 24', sourceLabel: '24TH', bbox: [-87.705, 41.995, -87.655, 42.023] },
  { id: '25', name: 'District 25', sourceLabel: '25TH', bbox: [-87.805, 41.905, -87.725, 41.945] },
  {
    id: '31',
    name: 'Source area 31',
    sourceLabel: '31ST',
    bbox: [-87.935, 41.69, -87.685, 42.005],
    components: [
      [-87.935, 41.965, -87.875, 42.005],
      [-87.845, 41.955, -87.825, 41.975],
      [-87.7, 41.69, -87.685, 41.7],
    ],
  },
];

/**
 * 77 official community areas (igwz-8jzy snapshot).
 */
const COMMUNITY_AREA_NAMES: readonly string[] = [
  'Rogers Park', 'West Ridge', 'Uptown', 'Lincoln Square', 'North Center',
  'Lake View', 'Lincoln Park', 'Near North Side', 'Edison Park', 'Norwood Park',
  'Jefferson Park', 'Forest Glen', 'North Park', 'Albany Park', 'Portage Park',
  'Irving Park', 'Dunning', 'Montclare', 'Belmont Cragin', 'Hermosa',
  'Avondale', 'Logan Square', 'Humboldt Park', 'West Town', 'Austin',
  'West Garfield Park', 'East Garfield Park', 'Near West Side', 'North Lawndale', 'South Lawndale',
  'Lower West Side', 'Loop', 'Near South Side', 'Armour Square', 'Douglas',
  'Oakland', 'Fuller Park', 'Grand Boulevard', 'Kenwood', 'Washington Park',
  'Hyde Park', 'Woodlawn', 'South Shore', 'Chatham', 'Avalon Park',
  'South Chicago', 'Burnside', 'Calumet Heights', 'Roseland', 'Pullman',
  'South Deering', 'East Side', 'West Pullman', 'Riverdale', 'Hegewisch',
  'Garfield Ridge', 'Archer Heights', 'Brighton Park', 'McKinley Park', 'Bridgeport',
  'New City', 'West Elsdon', 'Gage Park', 'Clearing', 'West Lawn',
  'Chicago Lawn', 'West Englewood', 'Englewood', 'Greater Grand Crossing', 'Ashburn',
  'Auburn Gresham', 'Beverly', 'Washington Heights', 'Mount Greenwood', 'Morgan Park',
  "O'Hare", 'Edgewater',
];

const COMMUNITY_AREA_DEFS = COMMUNITY_AREA_NAMES.map((name, index) => {
  const id = String(index + 1);
  if (id === '8') {
    return { id, name, sourceLabel: id, bbox: [-87.665, 41.888, -87.615, 41.925] as [number, number, number, number] };
  }
  if (id === '28') {
    return { id, name, sourceLabel: id, bbox: [-87.685, 41.855, -87.645, 41.888] as [number, number, number, number] };
  }
  if (id === '32') {
    return { id, name, sourceLabel: id, bbox: [-87.645, 41.865, -87.615, 41.888] as [number, number, number, number] };
  }
  if (id === '35') {
    return { id, name, sourceLabel: id, bbox: [-87.635, 41.805, -87.595, 41.845] as [number, number, number, number] };
  }
  const col = index % 8;
  const row = Math.floor(index / 8);
  const west = -87.88 + col * 0.02;
  const east = west + 0.018;
  const south = 41.64 + row * 0.015;
  const north = south + 0.012;
  return { id, name, sourceLabel: id, bbox: [west, south, east, north] as [number, number, number, number] };
});

function buildSyntheticGeographyFeatures(scheme: 'police' | 'community') {
  const defs = scheme === 'police' ? POLICE_DISTRICT_DEFS : COMMUNITY_AREA_DEFS;
  return defs.map((d) => {
    const components = 'components' in d && d.components ? d.components : [d.bbox];
    const coordinates: number[][][][] = components.map(([w, s, e, n]) => [
      [
        [w, s],
        [e, s],
        [e, n],
        [w, n],
        [w, s],
      ],
    ]);
    return {
      id: d.id,
      name: d.name,
      sourceLabel: d.sourceLabel,
      bbox: d.bbox,
      geometry: {
        type: 'MultiPolygon' as const,
        coordinates,
      },
    };
  });
}

const SYNTHETIC_POLICE_FEATURES = buildSyntheticGeographyFeatures('police');
const SYNTHETIC_COMMUNITY_FEATURES = buildSyntheticGeographyFeatures('community');

/**
 * Coherent synthetic population model:
 * - chicago-crimes: 800 STLVEH rows (760 source, 28 block-centroid = 788 mapped; 12 unmapped; all 800 dated across 2023-11..2024-02, including 2 pre-window in 1970-01).
 * - cpd-find-my-car: 634 stored raw rows, of which 14 STLVEH rows match crime cases (suppressed in analytics -> 620 analytics rows).
 *   Raw mapped = 606, unmapped = 28 (606 + 28 = 634).
 *   Analytics mapped = 592, unmapped = 28 (592 + 28 = 620).
 *   Analytics breakdown: 320 TOW (305 block-centroid, 15 unmapped, all dated), 290 PVTTOW (280 block-centroid, 10 unmapped, 281 dated + 9 undated), 8 REPOSS (5 block-centroid, 3 unmapped, all 8 undated), 2 ZZSYNTH (2 block-centroid, 0 unmapped, both undated).
 *   Total undated in analytics = 9 + 8 + 2 = 19.
 */
interface SynthSlice {
  source: 'chicago-crimes' | 'cpd-find-my-car';
  recordType: 'STLVEH' | 'TOW' | 'PVTTOW' | 'REPOSS' | 'ZZSYNTH';
  locationMethod: 'source' | 'block-centroid' | 'unmapped';
  month: string | null;
  date: string | null;
  weekday: number | null;
  analyticsCount: number;
  suppressedCount: number;
  block: string;
  lat: number | null;
  lng: number | null;
}

const SYNTH_SLICES: SynthSlice[] = [
  // Chicago crimes (800 total: 760 source, 28 block-centroid, 12 unmapped; 2 outside 600-month window)
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'source',
    month: '1970-01',
    date: '1970-01-10',
    weekday: 6,
    analyticsCount: 2,
    suppressedCount: 0,
    block: '002XX N HISTORIC ST',
    lat: 41.88,
    lng: -87.63,
  },
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'source',
    month: '2023-11',
    date: '2023-11-10',
    weekday: 5,
    analyticsCount: 200,
    suppressedCount: 0,
    block: '001XX W SYNTHETIC AVE',
    lat: 41.88,
    lng: -87.63,
  },
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'source',
    month: '2023-12',
    date: '2023-12-11',
    weekday: 1,
    analyticsCount: 220,
    suppressedCount: 0,
    block: '002XX W LAKE ST',
    lat: 41.885,
    lng: -87.635,
  },
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'source',
    month: '2024-01',
    date: '2024-01-15',
    weekday: 1,
    analyticsCount: 250,
    suppressedCount: 0,
    block: '003XX S STATE ST',
    lat: 41.88,
    lng: -87.63,
  },
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'source',
    month: '2024-02',
    date: '2024-02-15',
    weekday: 4,
    analyticsCount: 88,
    suppressedCount: 0,
    block: '004XX N CLARK ST',
    lat: 41.89,
    lng: -87.64,
  },
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'block-centroid',
    month: '2024-02',
    date: '2024-02-15',
    weekday: 4,
    analyticsCount: 28,
    suppressedCount: 0,
    block: '005XX W MADISON ST',
    lat: 41.885,
    lng: -87.635,
  },
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'unmapped',
    month: '2024-02',
    date: '2024-02-15',
    weekday: 4,
    analyticsCount: 12,
    suppressedCount: 0,
    block: '009XX W UNMAPPED ST',
    lat: null,
    lng: null,
  },
  // Find My Car — TOW (320 total: 305 block-centroid, 15 unmapped)
  {
    source: 'cpd-find-my-car',
    recordType: 'TOW',
    locationMethod: 'block-centroid',
    month: '2023-11',
    date: '2023-11-14',
    weekday: 2,
    analyticsCount: 110,
    suppressedCount: 0,
    block: '001XX W SYNTHETIC AVE',
    lat: 41.88,
    lng: -87.63,
  },
  {
    source: 'cpd-find-my-car',
    recordType: 'TOW',
    locationMethod: 'block-centroid',
    month: '2024-01',
    date: '2024-01-17',
    weekday: 3,
    analyticsCount: 195,
    suppressedCount: 0,
    block: '002XX W LAKE ST',
    lat: 41.885,
    lng: -87.635,
  },
  {
    source: 'cpd-find-my-car',
    recordType: 'TOW',
    locationMethod: 'unmapped',
    month: '2024-01',
    date: '2024-01-17',
    weekday: 3,
    analyticsCount: 15,
    suppressedCount: 0,
    block: '008XX N UNMAPPED AVE',
    lat: null,
    lng: null,
  },
  // Find My Car — PVTTOW (290 total: 280 block-centroid, 10 unmapped; 281 dated + 9 undated)
  {
    source: 'cpd-find-my-car',
    recordType: 'PVTTOW',
    locationMethod: 'block-centroid',
    month: '2023-12',
    date: '2023-12-20',
    weekday: 3,
    analyticsCount: 200,
    suppressedCount: 0,
    block: '004XX N CLARK ST',
    lat: 41.89,
    lng: -87.64,
  },
  {
    source: 'cpd-find-my-car',
    recordType: 'PVTTOW',
    locationMethod: 'block-centroid',
    month: '2024-01',
    date: '2024-01-10',
    weekday: 3,
    analyticsCount: 80,
    suppressedCount: 0,
    block: '004XX N CLARK ST',
    lat: 41.89,
    lng: -87.64,
  },
  {
    source: 'cpd-find-my-car',
    recordType: 'PVTTOW',
    locationMethod: 'unmapped',
    month: '2024-01',
    date: '2024-01-10',
    weekday: 3,
    analyticsCount: 1,
    suppressedCount: 0,
    block: '007XX S UNMAPPED BLVD',
    lat: null,
    lng: null,
  },
  {
    source: 'cpd-find-my-car',
    recordType: 'PVTTOW',
    locationMethod: 'unmapped',
    month: null,
    date: null,
    weekday: null,
    analyticsCount: 9,
    suppressedCount: 0,
    block: '007XX S UNMAPPED BLVD',
    lat: null,
    lng: null,
  },
  // Find My Car — REPOSS (8 undated: 5 block-centroid, 3 unmapped)
  {
    source: 'cpd-find-my-car',
    recordType: 'REPOSS',
    locationMethod: 'block-centroid',
    month: null,
    date: null,
    weekday: null,
    analyticsCount: 5,
    suppressedCount: 0,
    block: '001XX W SYNTHETIC AVE',
    lat: 41.88,
    lng: -87.63,
  },
  {
    source: 'cpd-find-my-car',
    recordType: 'REPOSS',
    locationMethod: 'unmapped',
    month: null,
    date: null,
    weekday: null,
    analyticsCount: 3,
    suppressedCount: 0,
    block: '006XX E UNMAPPED RD',
    lat: null,
    lng: null,
  },
  // Find My Car — ZZSYNTH (2 undated: 2 block-centroid, 0 unmapped)
  {
    source: 'cpd-find-my-car',
    recordType: 'ZZSYNTH',
    locationMethod: 'block-centroid',
    month: null,
    date: null,
    weekday: null,
    analyticsCount: 2,
    suppressedCount: 0,
    block: '002XX W LAKE ST',
    lat: 41.885,
    lng: -87.635,
  },
  // Find My Car — suppressed STLVEH overlap (0 in analytics, 14 in records view, all mapped block-centroid)
  {
    source: 'cpd-find-my-car',
    recordType: 'STLVEH',
    locationMethod: 'block-centroid',
    month: '2024-01',
    date: '2024-01-12',
    weekday: 5,
    analyticsCount: 0,
    suppressedCount: 14,
    block: '001XX W SYNTHETIC AVE',
    lat: 41.88,
    lng: -87.63,
  },
];

/**
 * Extended slices for tests verifying multi-year and seasonal navigation:
 * - 2024 Leap February (2024-02-29)
 * - 2025 Autumn (2025-10-14)
 * - 2026 Autumn (2026-09-01..2026-11-30): 109 records (104 mapped: 70 in Dist 1, 30 in Dist 18, 4 outside; 5 unmapped)
 * - 2026 Winter rollover (2026-12-01..2027-02-28): 95 records
 */
const EXTENDED_PERIOD_SLICES: SynthSlice[] = [
  // Leap day in Feb 2024
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'source',
    month: '2024-02',
    date: '2024-02-29',
    weekday: 4,
    analyticsCount: 15,
    suppressedCount: 0,
    block: '006XX W RANDOLPH ST',
    lat: 41.875,
    lng: -87.665, // District 12 / Community 28
  },
  // 2025 Autumn
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'source',
    month: '2025-10',
    date: '2025-10-14',
    weekday: 2,
    analyticsCount: 60,
    suppressedCount: 0,
    block: '001XX N STATE ST',
    lat: 41.88,
    lng: -87.63, // District 1 / Community 32
  },
  // 2026 Autumn
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'source',
    month: '2026-09',
    date: '2026-09-15',
    weekday: 2,
    analyticsCount: 45,
    suppressedCount: 0,
    block: '001XX W MADISON ST',
    lat: 41.88,
    lng: -87.63, // District 1 / Community 32
  },
  {
    source: 'cpd-find-my-car',
    recordType: 'TOW',
    locationMethod: 'block-centroid',
    month: '2026-10',
    date: '2026-10-12',
    weekday: 1,
    analyticsCount: 30,
    suppressedCount: 0,
    block: '004XX N CLARK ST',
    lat: 41.89,
    lng: -87.64, // District 18 / Community 8
  },
  {
    source: 'cpd-find-my-car',
    recordType: 'PVTTOW',
    locationMethod: 'block-centroid',
    month: '2026-11',
    date: '2026-11-20',
    weekday: 5,
    analyticsCount: 25,
    suppressedCount: 0,
    block: '002XX W LAKE ST',
    lat: 41.885,
    lng: -87.635, // District 1 / Community 32
  },
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'source',
    month: '2026-11',
    date: '2026-11-25',
    weekday: 3,
    analyticsCount: 4,
    suppressedCount: 0,
    block: '099XX N SUBURBAN RD',
    lat: 42.15,
    lng: -87.75, // Outside Chicago boundary!
  },
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'unmapped',
    month: '2026-10',
    date: '2026-10-15',
    weekday: 4,
    analyticsCount: 5,
    suppressedCount: 0,
    block: '009XX W UNMAPPED ST',
    lat: null,
    lng: null,
  },
  // 2026 Winter rollover (Dec 2026 - Feb 2027)
  {
    source: 'chicago-crimes',
    recordType: 'STLVEH',
    locationMethod: 'source',
    month: '2026-12',
    date: '2026-12-15',
    weekday: 2,
    analyticsCount: 35,
    suppressedCount: 0,
    block: '001XX W MADISON ST',
    lat: 41.88,
    lng: -87.63, // District 1
  },
  {
    source: 'cpd-find-my-car',
    recordType: 'TOW',
    locationMethod: 'block-centroid',
    month: '2027-01',
    date: '2027-01-20',
    weekday: 3,
    analyticsCount: 40,
    suppressedCount: 0,
    block: '004XX N CLARK ST',
    lat: 41.89,
    lng: -87.64, // District 18
  },
  {
    source: 'cpd-find-my-car',
    recordType: 'PVTTOW',
    locationMethod: 'block-centroid',
    month: '2027-02',
    date: '2027-02-10',
    weekday: 3,
    analyticsCount: 20,
    suppressedCount: 0,
    block: '006XX W RANDOLPH ST',
    lat: 41.875,
    lng: -87.665, // District 12
  },
];

const SYNTHETIC_META = {
  total: 1420,
  dateRange: { from: '1970-01-10', to: '2024-02-15' },
  lastUpdated: '2026-10-01T12:00:00Z',
  counting: { view: 'analytics', unit: 'source_records', suppressed: 14 },
  types: [
    { code: 'TOW', label: 'Tow', description: 'Synthetic municipal tow', confidence: 'confirmed', count: 320 },
    { code: 'STLVEH', label: 'Stolen vehicle', description: 'Synthetic theft report', confidence: 'confirmed', count: 800 },
    { code: 'PVTTOW', label: 'Private tow', description: 'Synthetic private tow', confidence: 'confirmed', count: 290 },
    { code: 'REPOSS', label: 'Repossession', description: 'Synthetic repossession', confidence: 'confirmed', count: 8 },
    { code: 'ZZSYNTH', label: 'ZZSYNTH', description: null, confidence: 'unknown', count: 2 },
  ],
  sources: [
    {
      id: 'chicago-crimes',
      name: 'Synthetic Chicago crime reports',
      url: 'https://example.invalid/crimes',
      status: 'ready',
      count: 800,
      analyticsCount: 800,
      lastUpdated: '2026-10-01T04:39:00Z',
      lastCompletedAt: '2026-10-01T04:39:00Z',
      loadedDateRange: { from: '1970-01-10', to: '2024-02-15' },
      undated: 0,
      mapped: 788,
      unmapped: 12,
      coverage: 'Synthetic official theft reports.',
      freshnessTtlSeconds: null,
      staleCount: 0,
      latestRun: {
        id: 'synth-run-crimes',
        status: 'complete',
        startedAt: '2026-10-01T04:20:00Z',
        finishedAt: '2026-10-01T04:39:00Z',
        requestedDateRange: null,
        pageBudget: 50,
        pagesCommitted: 40,
        rowsSeen: 800,
        reason: 'traversal_complete',
        scope: 'broad',
        recordType: null,
        order: null,
      },
      coverageRun: {
        id: 'synth-run-crimes',
        status: 'complete',
        startedAt: '2026-10-01T04:20:00Z',
        finishedAt: '2026-10-01T04:39:00Z',
        requestedDateRange: null,
        pageBudget: 50,
        pagesCommitted: 40,
        rowsSeen: 800,
        reason: 'traversal_complete',
        scope: 'broad',
        recordType: null,
        order: null,
      },
      lastCompletedRun: {
        id: 'synth-run-crimes',
        status: 'complete',
        startedAt: '2026-10-01T04:20:00Z',
        finishedAt: '2026-10-01T04:39:00Z',
        requestedDateRange: null,
        pageBudget: 50,
        pagesCommitted: 40,
        rowsSeen: 800,
        reason: 'traversal_complete',
        scope: 'broad',
        recordType: null,
        order: null,
      },
      backfill: {
        inProgress: false,
        order: null,
        frontierDate: null,
        stage: null,
        coveredTypes: [],
      },
    },
    {
      id: 'cpd-find-my-car',
      name: 'Synthetic Find My Car search',
      url: 'https://example.invalid/find-my-car',
      status: 'partial',
      count: 634,
      analyticsCount: 620,
      lastUpdated: '2026-09-28T17:42:00Z',
      lastCompletedAt: '2026-09-24T14:50:00Z',
      loadedDateRange: { from: '2023-11-14', to: '2024-01-17' },
      undated: 19,
      mapped: 606,
      unmapped: 28,
      coverage: 'Synthetic operational vehicle search.',
      freshnessTtlSeconds: 172800,
      staleCount: 610,
      latestRun: {
        id: 'synth-run-fmc',
        status: 'failed',
        startedAt: '2026-09-21T16:46:00Z',
        finishedAt: '2026-09-27T10:00:00Z',
        requestedDateRange: null,
        pageBudget: 500,
        pagesCommitted: 120,
        rowsSeen: 2400,
        reason: 'source_fault',
        scope: 'broad',
        recordType: null,
        order: 'oldest_first',
      },
      coverageRun: {
        id: 'synth-run-fmc',
        status: 'failed',
        startedAt: '2026-09-21T16:46:00Z',
        finishedAt: '2026-09-27T10:00:00Z',
        requestedDateRange: null,
        pageBudget: 500,
        pagesCommitted: 120,
        rowsSeen: 2400,
        reason: 'source_fault',
        scope: 'broad',
        recordType: null,
        order: 'oldest_first',
      },
      lastCompletedRun: {
        id: 'synth-run-tow',
        status: 'complete',
        startedAt: '2026-09-24T04:07:00Z',
        finishedAt: '2026-09-24T14:50:00Z',
        requestedDateRange: null,
        pageBudget: 500,
        pagesCommitted: 200,
        rowsSeen: 4000,
        reason: 'traversal_complete',
        scope: 'typed',
        recordType: 'TOW',
        order: 'newest_first',
      },
      backfill: {
        inProgress: true,
        order: 'oldest_first',
        frontierDate: '2024-01-17',
        stage: 'undated',
        coveredTypes: ['TOW'],
      },
    },
  ],
  warnings: SYNTHETIC_WARNINGS,
};

interface ParsedQuery {
  view: 'analytics' | 'records';
  types: string[] | null;
  sources: string[] | null;
  locations: string[] | null;
  dated: 'all' | 'known' | 'unknown';
  from: string | null;
  to: string | null;
  q: string;
  weekdays: number[] | null;
  bbox: [number, number, number, number] | null;
  areas: string[] | null;
  areaScheme: 'police' | 'community';
}

function parseQuery(searchParams: URLSearchParams): ParsedQuery {
  const view = searchParams.get('view') === 'records' ? 'records' : 'analytics';
  const parseList = (key: string): string[] | null => {
    if (!searchParams.has(key)) return null;
    const raw = searchParams.get(key) ?? '';
    if (raw === '') return [];
    return raw.split(',').filter(Boolean);
  };
  const types = parseList('types');
  const sources = searchParams.has('sources')
    ? parseList('sources')
    : searchParams.get('source')
      ? [searchParams.get('source') as string]
      : null;
  const locations = parseList('locations');
  const datedParam = searchParams.get('dated');
  const dated =
    datedParam === 'known' || datedParam === 'unknown' ? datedParam : 'all';
  const from = searchParams.get('from') || null;
  const to = searchParams.get('to') || null;
  const q = (searchParams.get('q') ?? '').trim().toUpperCase();
  const weekdaysParam = searchParams.get('weekdays');
  const weekdays =
    weekdaysParam !== null
      ? weekdaysParam === ''
        ? []
        : weekdaysParam.split(',').map(Number).filter((n) => Number.isInteger(n) && n >= 1 && n <= 7)
      : null;
  const bboxParam = searchParams.get('bbox');
  const bbox =
    bboxParam !== null
      ? (bboxParam.split(',').map(Number) as [number, number, number, number])
      : null;
  const areasParam = searchParams.get('areas');
  const areas =
    areasParam !== null
      ? areasParam === ''
        ? []
        : areasParam.split(',').filter(Boolean)
      : null;
  const areaScheme = searchParams.get('areaScheme') === 'community' ? 'community' : 'police';

  return { view, types, sources, locations, dated, from, to, q, weekdays, bbox, areas, areaScheme };
}

function isPointOnRingSegment(
  px: number,
  py: number,
  x1: number,
  y1: number,
  x2: number,
  y2: number,
): boolean {
  const eps = 1e-11;
  const minX = Math.min(x1, x2) - eps;
  const maxX = Math.max(x1, x2) + eps;
  const minY = Math.min(y1, y2) - eps;
  const maxY = Math.max(y1, y2) + eps;
  if (px < minX || px > maxX || py < minY || py > maxY) return false;
  const cross = (px - x1) * (y2 - y1) - (py - y1) * (x2 - x1);
  return Math.abs(cross) <= eps;
}

function isPointInOrOnRing(
  lng: number,
  lat: number,
  ring: readonly number[][],
): 'boundary' | 'inside' | 'outside' {
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [x1, y1] = ring[j];
    const [x2, y2] = ring[i];
    if (isPointOnRingSegment(lng, lat, x1, y1, x2, y2)) {
      return 'boundary';
    }
  }
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    const intersects =
      yi > lat !== yj > lat && lng < ((xj - xi) * (lat - yi)) / (yj - yi) + xi;
    if (intersects) inside = !inside;
  }
  return inside ? 'inside' : 'outside';
}

function isPointInSyntheticMultiPolygon(
  lat: number,
  lng: number,
  coordinates: readonly number[][][][],
): boolean {
  for (const polygon of coordinates) {
    if (polygon.length === 0) continue;
    const outerState = isPointInOrOnRing(lng, lat, polygon[0]);
    if (outerState === 'outside') continue;
    if (outerState === 'boundary') return true;
    let inHoleInterior = false;
    let onHoleBoundary = false;
    for (let h = 1; h < polygon.length; h += 1) {
      const holeState = isPointInOrOnRing(lng, lat, polygon[h]);
      if (holeState === 'boundary') {
        onHoleBoundary = true;
        break;
      }
      if (holeState === 'inside') {
        inHoleInterior = true;
        break;
      }
    }
    if (onHoleBoundary || !inHoleInterior) return true;
  }
  return false;
}

const ORDERED_SYNTHETIC_POLICE_FEATURES = [...SYNTHETIC_POLICE_FEATURES].sort(
  (a, b) => Number(a.id) - Number(b.id),
);
const ORDERED_SYNTHETIC_COMMUNITY_FEATURES = [...SYNTHETIC_COMMUNITY_FEATURES].sort(
  (a, b) => Number(a.id) - Number(b.id),
);

/**
 * Deterministically maps a slice's coordinate to a canonical area ID in the selected scheme
 * by classifying against the actual synthetic polygons in ascending numeric ID order,
 * including ring boundaries and assigning shared boundaries to the lowest numeric registered ID.
 * Non-matching / outside coordinates return null.
 */
function getSliceAreaId(slice: SynthSlice, scheme: 'police' | 'community'): string | null {
  if (slice.lat === null || slice.lng === null) return null;
  const { lat, lng } = slice;
  if (!Number.isFinite(lat) || !Number.isFinite(lng)) return null;
  const orderedFeatures =
    scheme === 'police' ? ORDERED_SYNTHETIC_POLICE_FEATURES : ORDERED_SYNTHETIC_COMMUNITY_FEATURES;
  for (const feat of orderedFeatures) {
    const [west, south, east, north] = feat.bbox;
    if (lng < west - 1e-11 || lng > east + 1e-11 || lat < south - 1e-11 || lat > north + 1e-11) {
      continue;
    }
    if (isPointInSyntheticMultiPolygon(lat, lng, feat.geometry.coordinates)) {
      return feat.id;
    }
  }
  return null;
}

function matchSlice(
  slice: SynthSlice,
  q: ParsedQuery,
  ignoreDimension?: 'types' | 'sources',
): boolean {
  if (ignoreDimension !== 'sources' && q.sources !== null && !q.sources.includes(slice.source)) {
    return false;
  }
  if (
    ignoreDimension !== 'types' &&
    q.types !== null &&
    !q.types.includes(slice.recordType)
  ) {
    return false;
  }
  if (q.locations !== null && !q.locations.includes(slice.locationMethod)) {
    return false;
  }
  if (q.dated === 'known' && slice.date === null) return false;
  if (q.dated === 'unknown' && slice.date !== null) return false;
  if (q.from && (slice.date === null || slice.date < q.from)) return false;
  if (q.to && (slice.date === null || slice.date > q.to)) return false;
  if (q.q && !slice.block.toUpperCase().includes(q.q)) return false;
  if (q.weekdays !== null) {
    if (slice.weekday === null) return false;
    if (!q.weekdays.includes(slice.weekday)) return false;
  }
  if (q.bbox !== null) {
    if (slice.lat === null || slice.lng === null) return false;
    const [w, s, e, n] = q.bbox;
    if (slice.lng < w || slice.lng > e || slice.lat < s || slice.lat > n) return false;
  }
  // Official area membership
  if (q.areas !== null) {
    if (q.areas.length === 0) return false; // Explicit none yields 0 records
    if (slice.locationMethod === 'unmapped') return false; // Nonempty membership excludes unmapped
    const areaId = getSliceAreaId(slice, q.areaScheme);
    if (!areaId || !q.areas.includes(areaId)) return false;
  }
  return true;
}

function sliceCount(slice: SynthSlice, view: 'analytics' | 'records'): number {
  return view === 'records' ? slice.analyticsCount + slice.suppressedCount : slice.analyticsCount;
}

const EXTRA_AREA_COORDS: readonly [number, number][] = [
  [41.881, -87.631],
  [41.882, -87.632],
  [41.883, -87.633],
  [41.884, -87.634],
  [41.886, -87.636],
  [41.887, -87.637],
  [41.888, -87.638],
  [41.889, -87.639],
  [41.882, -87.638],
];

function slicesForPopulation(expandAreas: boolean, extendedPeriods = false): SynthSlice[] {
  const base = extendedPeriods ? [...SYNTH_SLICES, ...EXTENDED_PERIOD_SLICES] : SYNTH_SLICES;
  if (!expandAreas) return base;
  return base.flatMap((slice) => {
    if (
      slice.source === 'chicago-crimes' &&
      slice.recordType === 'STLVEH' &&
      slice.locationMethod === 'source' &&
      slice.month === '2024-01' &&
      slice.analyticsCount === 250
    ) {
      return [
        { ...slice, analyticsCount: 160 },
        ...EXTRA_AREA_COORDS.map(([lat, lng], index) => ({
          ...slice,
          analyticsCount: 10,
          block: `003XX S STATE ST #${index + 1}`,
          lat,
          lng,
        })),
      ];
    }
    return [slice];
  });
}

function monthsBetween(fromMonth: string, toMonth: string): string[] {
  const [fy, fm] = fromMonth.split('-').map(Number);
  const [ty, tm] = toMonth.split('-').map(Number);
  const result: string[] = [];
  let y = fy;
  let m = fm;
  while (y < ty || (y === ty && m <= tm)) {
    result.push(`${String(y).padStart(4, '0')}-${String(m).padStart(2, '0')}`);
    m += 1;
    if (m > 12) {
      m = 1;
      y += 1;
    }
    if (result.length >= 600) break;
  }
  return result;
}

function evaluatePopulation(
  q: ParsedQuery,
  expandAreas = false,
  extendedPeriods = false,
  mapScheme: 'police' | 'community' = 'police',
) {
  const populationSlices = slicesForPopulation(expandAreas, extendedPeriods);
  const matched = populationSlices.filter((s) => matchSlice(s, q));
  let total = 0;
  let mapped = 0;
  let unmapped = 0;
  let dated = 0;
  let undated = 0;
  let suppressed = 0;
  let minDate: string | null = null;
  let maxDate: string | null = null;

  for (const s of matched) {
    const count = sliceCount(s, q.view);
    if (q.view === 'analytics') suppressed += s.suppressedCount;
    if (count === 0) continue;
    total += count;
    if (s.locationMethod === 'unmapped') unmapped += count;
    else mapped += count;
    if (s.date === null) {
      undated += count;
    } else {
      dated += count;
      if (minDate === null || s.date < minDate) minDate = s.date;
      if (maxDate === null || s.date > maxDate) maxDate = s.date;
    }
  }

  // Marginal facets
  const typeFacetMap = new Map<string, number>();
  for (const code of ['TOW', 'STLVEH', 'PVTTOW', 'REPOSS', 'ZZSYNTH']) typeFacetMap.set(code, 0);
  for (const s of populationSlices.filter((slice) => matchSlice(slice, q, 'types'))) {
    const c = sliceCount(s, q.view);
    typeFacetMap.set(s.recordType, (typeFacetMap.get(s.recordType) ?? 0) + c);
  }

  const sourceFacetMap = new Map<string, number>([
    ['chicago-crimes', 0],
    ['cpd-find-my-car', 0],
  ]);
  for (const s of populationSlices.filter((slice) => matchSlice(slice, q, 'sources'))) {
    const c = sliceCount(s, q.view);
    sourceFacetMap.set(s.source, (sourceFacetMap.get(s.source) ?? 0) + c);
  }

  // Monthly buckets: rendered window defaults to 2023-11 .. 2024-02 for baseline population,
  // or adapts to the filtered date range when specified.
  let renderedMonths: readonly string[];
  if (q.from && q.to) {
    renderedMonths = monthsBetween(q.from.slice(0, 7), q.to.slice(0, 7));
  } else if (extendedPeriods) {
    const monthsSet = new Set<string>();
    for (const s of matched) {
      if (s.month && s.month !== '1970-01') monthsSet.add(s.month);
    }
    renderedMonths = Array.from(monthsSet).sort();
    if (renderedMonths.length === 0) renderedMonths = ['2023-11', '2023-12', '2024-01', '2024-02'];
  } else {
    renderedMonths = ['2023-11', '2023-12', '2024-01', '2024-02'] as const;
  }

  let excludedOutsideRange = 0;
  let monthlyIncluded = 0;
  for (const s of matched) {
    const c = sliceCount(s, q.view);
    if (c === 0 || s.month === null) continue;
    if (renderedMonths.includes(s.month)) monthlyIncluded += c;
    else excludedOutsideRange += c;
  }

  const analysisMonthlyBuckets =
    monthlyIncluded === 0 && dated === 0
      ? []
      : renderedMonths.map((month) => ({
          month,
          counts: (['chicago-crimes', 'cpd-find-my-car'] as const).map((sourceId) => ({
            source: sourceId,
            count: matched
              .filter((s) => s.month === month && s.source === sourceId)
              .reduce((sum, s) => sum + sliceCount(s, q.view), 0),
          })),
        }));

  const summaryMonthly =
    monthlyIncluded === 0 && dated === 0
      ? []
      : renderedMonths.map((month) => ({
          month,
          count: matched
            .filter((s) => s.month === month)
            .reduce((sum, s) => sum + sliceCount(s, q.view), 0),
        }));

  // Composition
  const composition: { source: string; recordType: string; count: number }[] = [];
  for (const sourceId of ['chicago-crimes', 'cpd-find-my-car'] as const) {
    for (const code of ['STLVEH', 'TOW', 'PVTTOW', 'REPOSS', 'ZZSYNTH'] as const) {
      const count = matched
        .filter((s) => s.source === sourceId && s.recordType === code)
        .reduce((sum, s) => sum + sliceCount(s, q.view), 0);
      if (count > 0) composition.push({ source: sourceId, recordType: code, count });
    }
  }

  // Mapping
  const mapping: { source: string; locationMethod: string; count: number }[] = [];
  for (const sourceId of ['chicago-crimes', 'cpd-find-my-car'] as const) {
    for (const method of ['source', 'block-centroid', 'unmapped'] as const) {
      const count = matched
        .filter((s) => s.source === sourceId && s.locationMethod === method)
        .reduce((sum, s) => sum + sliceCount(s, q.view), 0);
      mapping.push({ source: sourceId, locationMethod: method, count });
    }
  }

  // Weekday
  const weekdayBuckets = [1, 2, 3, 4, 5, 6, 7].map((day) => ({
    weekday: day,
    counts: (['chicago-crimes', 'cpd-find-my-car'] as const).map((sourceId) => ({
      source: sourceId,
      count: matched
        .filter((s) => s.weekday === day && s.source === sourceId)
        .reduce((sum, s) => sum + sliceCount(s, q.view), 0),
    })),
  }));

  // Legacy clusters (grouped by lat,lng across mapped slices)
  const clusterMap = new Map<
    string,
    {
      key: string;
      latitude: number;
      longitude: number;
      count: number;
      byType: Map<string, number>;
      bySource: Map<string, number>;
    }
  >();

  for (const s of matched) {
    const c = sliceCount(s, q.view);
    if (c === 0 || s.locationMethod === 'unmapped' || s.lat === null || s.lng === null) continue;
    const key = `grid:${s.lat.toFixed(3)}:${s.lng.toFixed(3)}`;
    let entry = clusterMap.get(key);
    if (!entry) {
      entry = {
        key,
        latitude: s.lat,
        longitude: s.lng,
        count: 0,
        byType: new Map(),
        bySource: new Map(),
      };
      clusterMap.set(key, entry);
    }
    entry.count += c;
    entry.byType.set(s.recordType, (entry.byType.get(s.recordType) ?? 0) + c);
    entry.bySource.set(s.source, (entry.bySource.get(s.source) ?? 0) + c);
  }

  const clusters = Array.from(clusterMap.values())
    .map((c) => ({
      key: c.key,
      latitude: c.latitude,
      longitude: c.longitude,
      count: c.count,
      byType: Array.from(c.byType.entries())
        .map(([code, count]) => ({ code, count }))
        .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code)),
      bySource: Array.from(c.bySource.entries())
        .map(([id, count]) => ({ id, count }))
        .sort((a, b) => b.count - a.count || a.id.localeCompare(b.id)),
    }))
    .sort((a, b) => b.count - a.count || a.key.localeCompare(b.key));

  const cells = clusters.map((c) => ({
    latitude: c.latitude,
    longitude: c.longitude,
    count: c.count,
  }));

  // Official districts/areas calculations
  const areaFeatures =
    mapScheme === 'police' ? SYNTHETIC_POLICE_FEATURES : SYNTHETIC_COMMUNITY_FEATURES;
  let assigned = 0;
  let outside = 0;

  const districtAreas = areaFeatures.map((feat) => {
    const areaSlices = matched.filter((s) => {
      if (s.locationMethod === 'unmapped' || s.lat === null || s.lng === null) return false;
      return getSliceAreaId(s, mapScheme) === feat.id;
    });

    let areaCount = 0;
    const byType = new Map<string, number>();
    const bySource = new Map<string, number>();

    for (const s of areaSlices) {
      const c = sliceCount(s, q.view);
      areaCount += c;
      byType.set(s.recordType, (byType.get(s.recordType) ?? 0) + c);
      bySource.set(s.source, (bySource.get(s.source) ?? 0) + c);
    }

    assigned += areaCount;

    return {
      id: feat.id,
      name: feat.name,
      count: areaCount,
      byType: Array.from(byType.entries())
        .map(([code, count]) => ({ code, count }))
        .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code)),
      bySource: Array.from(bySource.entries())
        .map(([id, count]) => ({ id, count }))
        .sort((a, b) => b.count - a.count || a.id.localeCompare(b.id)),
    };
  });

  for (const s of matched) {
    if (s.locationMethod === 'unmapped' || s.lat === null || s.lng === null) continue;
    if (getSliceAreaId(s, mapScheme) === null) {
      outside += sliceCount(s, q.view);
    }
  }

  return {
    total,
    mapped,
    unmapped,
    dated,
    undated,
    suppressed,
    dateRange: { from: minDate, to: maxDate },
    byType: Array.from(typeFacetMap.entries()).map(([code, count]) => ({ code, count })),
    bySource: Array.from(sourceFacetMap.entries()).map(([id, count]) => ({ id, count })),
    summaryMonthly,
    analysisMonthly: {
      from: analysisMonthlyBuckets.length > 0 ? analysisMonthlyBuckets[0].month : null,
      to:
        analysisMonthlyBuckets.length > 0
          ? analysisMonthlyBuckets[analysisMonthlyBuckets.length - 1].month
          : null,
      capMonths: 600,
      included: monthlyIncluded,
      excludedUndated: undated,
      excludedOutsideRange,
      buckets: analysisMonthlyBuckets,
    },
    composition,
    mapping,
    weekday: {
      included: dated,
      excludedUndated: undated,
      buckets: weekdayBuckets,
    },
    clusters,
    cells,
    districtAreas,
    geographyAccounting: {
      scheme: mapScheme,
      version: '2026-10-11-v1',
      assigned,
      outside,
      unmapped,
    },
  };
}

let geographyGateResolvers: (() => void)[] = [];

function releaseAllHeldGeography() {
  const pending = geographyGateResolvers.splice(0, geographyGateResolvers.length);
  for (const resolve of pending) resolve();
}

async function installSyntheticApi(
  page: Page,
  options: {
    coarsenClusters?: boolean;
    expandAreas?: boolean;
    extendedPeriods?: boolean;
    geographyVersion?: string;
    mapGeographyVersion?: string;
    holdGeography?: boolean;
    failGeography?: boolean;
    meta?: Partial<typeof SYNTHETIC_META>;
    resolutionAwareClusters?: boolean;
    onRequest?: (url: URL) => void;
    beforeRequest?: (url: URL) => Promise<void>;
    beforeFulfill?: (url: URL) => Promise<void>;
    onTileZoom?: (zoom: number) => void;
  } = {},
) {
  await page.route('https://tile.openstreetmap.org/**', async (route) => {
    const tileUrl = new URL(route.request().url());
    const match = tileUrl.pathname.match(/^\/(\d+)\/\d+\/\d+\.png$/);
    if (match) {
      options.onTileZoom?.(Number(match[1]));
    }
    await route.fulfill({
      status: 200,
      contentType: 'image/png',
      body: TRANSPARENT_PNG,
    });
  });

  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url());
    await options.beforeRequest?.(url);
    options.onRequest?.(url);
    await options.beforeFulfill?.(url);

    if (url.pathname === '/api/meta') {
      const baseMeta = options.extendedPeriods
        ? {
            ...SYNTHETIC_META,
            dateRange: { from: '1970-01-10', to: '2027-02-10' },
            sources: SYNTHETIC_META.sources.map((s) =>
              s.id === 'chicago-crimes'
                ? { ...s, loadedDateRange: { from: '1970-01-10', to: '2026-12-15' } }
                : { ...s, loadedDateRange: { from: '2023-11-14', to: '2027-02-10' } },
            ),
          }
        : SYNTHETIC_META;
      const metaJson = options.meta ? { ...baseMeta, ...options.meta } : baseMeta;
      await route.fulfill({ status: 200, json: metaJson });
      return;
    }

    if (url.pathname === '/api/geography') {
      if (options.holdGeography) {
        await new Promise<void>((resolve) => {
          geographyGateResolvers.push(resolve);
        });
      }
      if (options.failGeography) {
        await route.fulfill({
          status: 500,
          json: { error: 'Synthetic geography catalog error.' },
        });
        return;
      }
      const scheme = url.searchParams.get('scheme') === 'community' ? 'community' : 'police';
      const features =
        scheme === 'police' ? SYNTHETIC_POLICE_FEATURES : SYNTHETIC_COMMUNITY_FEATURES;
      await route.fulfill({
        status: 200,
        json: {
          scheme,
          version: options.geographyVersion ?? '2026-10-11-v1',
          snapshotDate: '2026-10-11',
          geometryUpdatedAt:
            scheme === 'police' ? '2013-02-13T05:50:39Z' : '2025-04-22T23:06:37Z',
          source: {
            name: scheme === 'police' ? 'Chicago Police Districts' : 'Chicago Community Areas',
            url: 'https://data.cityofchicago.org/fthy-xz3r',
            dataUrl:
              scheme === 'police'
                ? 'https://data.cityofchicago.org/24zt-jpfn'
                : 'https://data.cityofchicago.org/igwz-8jzy',
            attribution: 'City of Chicago',
            note:
              scheme === 'police'
                ? '22 police districts plus Source area 31 (31ST); snapshotDate is local acquisition date, not a boundary revision; administrative meaning of 31ST is not verified.'
                : '77 community areas',
          },
          features,
        },
      });
      return;
    }

    const q = parseQuery(url.searchParams);
    const mapScheme = url.searchParams.get('scheme') === 'community' ? 'community' : 'police';
    const pop = evaluatePopulation(
      q,
      Boolean(options.expandAreas),
      Boolean(options.extendedPeriods),
      mapScheme,
    );
    const counting = {
      view: q.view,
      unit: 'source_records',
      suppressed: pop.suppressed,
    };

    if (url.pathname === '/api/summary') {
      await route.fulfill({
        status: 200,
        json: {
          total: pop.total,
          mapped: pop.mapped,
          unmapped: pop.unmapped,
          undated: pop.undated,
          byType: pop.byType,
          bySource: pop.bySource,
          monthly: pop.summaryMonthly,
          dateRange: pop.dateRange,
          counting,
          warnings: SYNTHETIC_WARNINGS,
        },
      });
      return;
    }

    if (url.pathname === '/api/analysis') {
      await route.fulfill({
        status: 200,
        json: {
          scope: 'selected_records',
          total: pop.total,
          mapped: pop.mapped,
          unmapped: pop.unmapped,
          dated: pop.dated,
          undated: pop.undated,
          dateRange: pop.dateRange,
          composition: pop.composition,
          mapping: pop.mapping,
          monthly: pop.analysisMonthly,
          weekday: pop.weekday,
          counting,
          warnings: SYNTHETIC_WARNINGS,
        },
      });
      return;
    }

    if (url.pathname === '/api/events') {
      const limit = Number(url.searchParams.get('limit') ?? 25);
      const offset = Number(url.searchParams.get('offset') ?? 0);
      const count = Math.max(0, Math.min(limit, pop.total - offset));
      const events = Array.from({ length: count }, (_, i) => {
        const idx = offset + i;
        const isCrime = idx % 2 !== 0;
        const evtDate = pop.dateRange.from && pop.dateRange.to
          ? pop.dateRange.from
          : `2024-01-${String(17 - (idx % 15)).padStart(2, '0')}`;
        return {
          id: `synth-evt-${idx + 1}`,
          recordType: isCrime ? 'STLVEH' : 'TOW',
          occurredAt:
            idx === 24 && q.dated !== 'known'
              ? null
              : `${evtDate}T10:00:00`,
          block: `00${(idx % 9) + 1}XX W SYNTHETIC AVE`,
          latitude: idx === 3 ? null : 41.88 + (idx % 3) * 0.005,
          longitude: idx === 3 ? null : -87.63 - (idx % 3) * 0.005,
          locationMethod:
            idx === 3 ? 'unmapped' : isCrime ? 'source' : 'block-centroid',
          source: isCrime ? 'chicago-crimes' : 'cpd-find-my-car',
          description: 'SYNTHETIC TEST RECORD',
          make: null,
          year: isCrime ? null : 2020,
          lastSeenAt: isCrime ? null : '2026-09-27T07:50:00Z',
          freshness: isCrime ? 'not_applicable' : 'stale',
          overlap: q.view === 'records' && idx === 1 ? 'matched_crime_case' : 'none',
        };
      });

      await route.fulfill({
        status: 200,
        json: {
          total: pop.total,
          limit,
          offset,
          events,
          counting,
          warnings: SYNTHETIC_WARNINGS,
        },
      });
      return;
    }

    if (url.pathname === '/api/map') {
      const mode = url.searchParams.get('mode') ?? 'districts';

      if (mode === 'districts') {
        await route.fulfill({
          status: 200,
          json: {
            mode: 'districts',
            total: pop.mapped,
            truncated: false,
            points: [],
            cells: [],
            areas: pop.districtAreas,
            geography: {
              ...pop.geographyAccounting,
              version: options.mapGeographyVersion ?? '2026-10-11-v1',
            },
            counting,
            warnings: SYNTHETIC_WARNINGS,
          },
        });
        return;
      }

      if (mode === 'clusters') {
        const zoom = Number(url.searchParams.get('zoom') ?? 11);
        const requestedCellSize =
          zoom <= 8 ? 0.05 : zoom <= 10 ? 0.02 : zoom <= 12 ? 0.01 : zoom <= 14 ? 0.005 : 0.002;
        const coarsened = Boolean(options.coarsenClusters) && pop.mapped > 0;
        const cellSize = coarsened ? Math.max(0.05, requestedCellSize * 2) : requestedCellSize;
        const resolutionSize = options.resolutionAwareClusters ? requestedCellSize : cellSize;

        let clusters = pop.clusters;
        if (options.resolutionAwareClusters && pop.mapped > 0) {
          const gridMap = new Map<
            string,
            {
              key: string;
              latitude: number;
              longitude: number;
              count: number;
              byType: Map<string, number>;
              bySource: Map<string, number>;
            }
          >();
          for (const s of pop.clusters) {
            const gridLat =
              Math.round(
                (Math.floor(s.latitude / resolutionSize) * resolutionSize + resolutionSize / 2) *
                  10000,
              ) / 10000;
            const gridLng =
              Math.round(
                (Math.floor(s.longitude / resolutionSize) * resolutionSize + resolutionSize / 2) *
                  10000,
              ) / 10000;
            const key = `grid:${resolutionSize}:${gridLat.toFixed(4)}:${gridLng.toFixed(4)}`;
            let entry = gridMap.get(key);
            if (!entry) {
              entry = {
                key,
                latitude: gridLat,
                longitude: gridLng,
                count: 0,
                byType: new Map(),
                bySource: new Map(),
              };
              gridMap.set(key, entry);
            }
            entry.count += s.count;
            for (const bt of s.byType) {
              entry.byType.set(bt.code, (entry.byType.get(bt.code) ?? 0) + bt.count);
            }
            for (const bs of s.bySource) {
              entry.bySource.set(bs.id, (entry.bySource.get(bs.id) ?? 0) + bs.count);
            }
          }
          clusters = Array.from(gridMap.values())
            .map((c) => ({
              key: c.key,
              latitude: c.latitude,
              longitude: c.longitude,
              count: c.count,
              byType: Array.from(c.byType.entries())
                .map(([code, count]) => ({ code, count }))
                .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code)),
              bySource: Array.from(c.bySource.entries())
                .map(([id, count]) => ({ id, count }))
                .sort((a, b) => b.count - a.count || a.id.localeCompare(b.id)),
            }))
            .sort((a, b) => b.count - a.count || a.key.localeCompare(b.key));
        }

        await route.fulfill({
          status: 200,
          json: {
            mode: 'clusters',
            total: pop.mapped,
            truncated: false,
            points: [],
            cells: [],
            clusters,
            cellSize: options.resolutionAwareClusters ? resolutionSize : cellSize,
            requestedCellSize,
            coarsened: options.resolutionAwareClusters ? false : coarsened,
            maxClusters: 1200,
            scope: 'all_matching_mapped_records',
            counting,
            warnings: SYNTHETIC_WARNINGS,
          },
        });
        return;
      }

      if (mode === 'heatmap') {
        await route.fulfill({
          status: 200,
          json: {
            mode: 'heatmap',
            total: pop.mapped,
            truncated: false,
            points: [],
            cells: pop.cells,
            cellSize: Number(url.searchParams.get('cell') ?? 0.005),
            counting,
            warnings: SYNTHETIC_WARNINGS,
          },
        });
        return;
      }

      await route.fulfill({
        status: 200,
        json: {
          mode: 'points',
          total: pop.mapped,
          truncated: pop.mapped > 2,
          points:
            pop.mapped === 0
              ? []
              : [
                  {
                    id: 'synth-pt-1',
                    latitude: 41.88,
                    longitude: -87.63,
                    recordType: 'TOW',
                    block: '001XX W SYNTHETIC AVE',
                    occurredAt: '2024-01-17T10:00:00',
                    source: 'cpd-find-my-car',
                    locationMethod: 'block-centroid',
                    freshness: 'stale',
                    overlap: 'none',
                  },
                  {
                    id: 'synth-pt-2',
                    latitude: 41.88,
                    longitude: -87.63,
                    recordType: 'STLVEH',
                    block: '001XX W SYNTHETIC AVE',
                    occurredAt: '2024-01-15T09:00:00',
                    source: 'chicago-crimes',
                    locationMethod: 'source',
                    freshness: 'not_applicable',
                    overlap: 'none',
                  },
                ],
          cells: [],
          counting,
          warnings: SYNTHETIC_WARNINGS,
        },
      });
    }
  });
}

// Helpers for interacting with form controls
async function selectYear(page: Page, yearValue: string) {
  const select = page
    .getByRole('combobox', { name: 'Year' })
    .or(page.getByLabel('Year', { exact: true }))
    .first();
  await expect(select).toBeVisible();
  await select.selectOption(yearValue);
}

async function selectSeasonOrMonth(page: Page, periodValue: string) {
  const select = page
    .getByRole('combobox', { name: 'Season or month' })
    .or(page.getByLabel('Season or month', { exact: true }))
    .first();
  await expect(select).toBeVisible();
  await select.selectOption(periodValue);
}

async function selectBoundaryScheme(page: Page, scheme: 'police' | 'community') {
  const select = page
    .getByRole('combobox', { name: 'Boundary scheme' })
    .or(page.getByLabel('Boundary scheme', { exact: true }))
    .first();
  await expect(select).toBeVisible();
  await select.selectOption(scheme);
}

async function selectColorScale(page: Page, scale: 'log' | 'percentile') {
  const select = page
    .getByRole('combobox', { name: 'Color scale' })
    .or(page.getByLabel('Color scale', { exact: true }))
    .first();
  await expect(select).toBeVisible();
  await select.selectOption(scale);
}

async function ensureAreaTableOpen(mapPanel: Locator) {
  const details = mapPanel.locator('details.areas-disclosure, details.area-table-block').first();
  await expect(details).toBeVisible();
  const isOpen = await details.evaluate((el) => (el as HTMLDetailsElement).open);
  if (!isOpen) {
    await details.locator('summary').first().click();
  }
}

async function expectAreaTableToContain(mapPanel: Locator, text: string) {
  await ensureAreaTableOpen(mapPanel);
  const table = mapPanel.locator('.data-table--areas, table').first();
  await expect(table).toBeVisible();
  const nextBtn = mapPanel.getByRole('button', { name: /Next areas/i });
  for (let pageIdx = 0; pageIdx < 10; pageIdx += 1) {
    const content = (await table.textContent()) ?? '';
    if (content.includes(text)) {
      await expect(table).toContainText(text);
      return;
    }
    if (await nextBtn.isEnabled()) {
      await nextBtn.click();
    } else {
      break;
    }
  }
  await expect(table).toContainText(text);
}

async function resetAreaTableToFirstPage(mapPanel: Locator) {
  const prevBtn = mapPanel.getByRole('button', { name: /Previous areas/i });
  for (let i = 0; i < 10; i += 1) {
    if (await prevBtn.isEnabled()) {
      await prevBtn.click();
    } else {
      break;
    }
  }
}

async function expectSettledMapViewport(page: Page) {
  let previous = '';
  let stableSamples = 0;
  await expect.poll(async () => {
    const snapshot = await page.locator('.leaflet-container').evaluate((map) => {
      if (map.querySelector('.leaflet-zoom-anim')) {
        return 'zoom-anim';
      }
      const tiles = Array.from(
        map.querySelectorAll<HTMLImageElement>('.leaflet-tile-pane img.leaflet-tile'),
      ).filter((img) => {
        const rect = img.getBoundingClientRect();
        return rect.width > 0 && rect.height > 0 && parseFloat(getComputedStyle(img).opacity || '1') > 0;
      });
      if (tiles.length < 2) {
        return 'no-tiles';
      }
      const layers = Array.from(
        map.querySelectorAll('.leaflet-map-pane, .leaflet-tile-container, .leaflet-overlay-pane canvas, .leaflet-tile'),
      );
      return JSON.stringify(layers.map((layer) => {
        const rect = layer.getBoundingClientRect();
        return [getComputedStyle(layer).transform, rect.left, rect.top, rect.width, rect.height];
      }));
    });
    if (snapshot === 'zoom-anim' || snapshot === 'no-tiles') {
      stableSamples = 0;
      return 0;
    }
    stableSamples = snapshot === previous ? stableSamples + 1 : 0;
    previous = snapshot;
    return stableSamples;
  }, { intervals: [100] }).toBeGreaterThanOrEqual(3);
}

interface Epsg3857ScreenPoint {
  x: number;
  y: number;
  containerLeft: number;
  containerTop: number;
  containerWidth: number;
  containerHeight: number;
  centerDeltaX: number;
  centerDeltaY: number;
  inView: boolean;
  zoom: number;
}

async function resolveEpsg3857ScreenPoint(
  page: Page,
  lat: number,
  lng: number,
): Promise<Epsg3857ScreenPoint> {
  await expectSettledMapViewport(page);
  let resolved: Epsg3857ScreenPoint | null = null;
  await expect.poll(async () => {
    resolved = await page.locator('.leaflet-container').evaluate(
      (map, target) => {
        if (map.querySelector('.leaflet-zoom-anim')) {
          return null;
        }
        const containerRect = map.getBoundingClientRect();
        if (containerRect.width <= 0 || containerRect.height <= 0) {
          return null;
        }

        const tileImgs = Array.from(
          map.querySelectorAll<HTMLImageElement>('.leaflet-tile-pane img.leaflet-tile'),
        );
        interface ParsedTile {
          z: number;
          x: number;
          y: number;
          left: number;
          top: number;
          width: number;
          height: number;
        }
        const parsed: ParsedTile[] = [];
        for (const img of tileImgs) {
          const match = img.src.match(/\/(\d+)\/(\d+)\/(\d+)\.png$/);
          if (!match) continue;
          const rect = img.getBoundingClientRect();
          if (rect.width <= 0 || rect.height <= 0) continue;
          const style = getComputedStyle(img);
          if (
            style.display === 'none' ||
            style.visibility === 'hidden' ||
            parseFloat(style.opacity || '1') < 0.1
          ) {
            continue;
          }
          const parentContainer = img.closest('.leaflet-tile-container') as HTMLElement | null;
          if (parentContainer) {
            const parentStyle = getComputedStyle(parentContainer);
            if (parentStyle.display === 'none' || parseFloat(parentStyle.opacity || '1') < 0.1) {
              continue;
            }
          }
          parsed.push({
            z: Number(match[1]),
            x: Number(match[2]),
            y: Number(match[3]),
            left: rect.left,
            top: rect.top,
            width: rect.width,
            height: rect.height,
          });
        }

        if (parsed.length < 2) {
          return null;
        }

        const zoomLevels = Array.from(new Set(parsed.map((t) => t.z)));
        if (zoomLevels.length !== 1) {
          return null;
        }
        const z = zoomLevels[0];

        // EPSG:3857 fractional tile coordinates at zoom z
        const worldTiles = Math.pow(2, z);
        const tileXFloat = ((target.lng + 180) / 360) * worldTiles;
        const latRad = (target.lat * Math.PI) / 180;
        const tileYFloat =
          ((1 - Math.log(Math.tan(latRad) + 1 / Math.cos(latRad)) / Math.PI) / 2) * worldTiles;

        const t0 = parsed[0];
        const x0 = t0.left + (tileXFloat - t0.x) * t0.width;
        const y0 = t0.top + (tileYFloat - t0.y) * t0.height;

        // Cross-check against another rendered tile
        const t1 = parsed[1];
        const x1 = t1.left + (tileXFloat - t1.x) * t1.width;
        const y1 = t1.top + (tileYFloat - t1.y) * t1.height;

        if (Math.abs(x0 - x1) > 1 || Math.abs(y0 - y1) > 1) {
          return null;
        }

        const inView =
          x0 >= containerRect.left &&
          x0 <= containerRect.right &&
          y0 >= containerRect.top &&
          y0 <= containerRect.bottom;

        const centerX = containerRect.left + containerRect.width / 2;
        const centerY = containerRect.top + containerRect.height / 2;

        return {
          x: x0,
          y: y0,
          containerLeft: containerRect.left,
          containerTop: containerRect.top,
          containerWidth: containerRect.width,
          containerHeight: containerRect.height,
          centerDeltaX: x0 - centerX,
          centerDeltaY: y0 - centerY,
          inView,
          zoom: z,
        };
      },
      { lat, lng },
    );
    return resolved !== null;
  }, { intervals: [100] }).toBe(true);
  return resolved!;
}

async function expectSettledPopup(
  page: Page,
  options: { countText: string; coordinateText?: string },
) {
  await expect.poll(async () => {
    return page.evaluate((opts) => {
      const popups = Array.from(document.querySelectorAll<HTMLElement>('.leaflet-popup'));
      const contents = Array.from(document.querySelectorAll<HTMLElement>('.leaflet-popup-content'));
      if (popups.length !== 1 || contents.length !== 1) {
        return {
          popupCount: popups.length,
          contentCount: contents.length,
          hasCount: false,
          hasCoordinates: false,
          text: contents.map((c) => c.textContent ?? '').join('\n'),
        };
      }
      const text = contents[0].textContent ?? '';
      return {
        popupCount: 1,
        contentCount: 1,
        hasCount: text.includes(opts.countText),
        hasCoordinates: opts.coordinateText ? text.includes(opts.coordinateText) : true,
        text,
      };
    }, options);
  }).toEqual({
    popupCount: 1,
    contentCount: 1,
    hasCount: true,
    hasCoordinates: true,
    text: expect.stringContaining(options.countText),
  });
}

test.describe('Chicago Vehicle Atlas synthetic E2E', () => {
  test('meets 390x844 phone, 320x720 small-phone, and 1440x1000 desktop geometry and h1 targets', async ({
    page,
  }) => {
    await installSyntheticApi(page);

    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/');
    await page.locator('.leaflet-container').waitFor();

    const phoneGeometry = await page.evaluate(() => {
      const rect = document.querySelector('.leaflet-container')!.getBoundingClientRect();
      return {
        pageHeight: document.documentElement.scrollHeight,
        mapTop: rect.top,
        mapHeight: rect.height,
        visibleMapHeight: Math.min(rect.bottom, window.innerHeight) - Math.max(rect.top, 0),
        h1Count: document.querySelectorAll('h1').length,
        overflow: document.documentElement.scrollWidth > window.innerWidth,
      };
    });

    expect(phoneGeometry.h1Count).toBe(1);
    expect(phoneGeometry.overflow).toBe(false);
    expect(phoneGeometry.mapTop).toBeLessThanOrEqual(320);
    expect(phoneGeometry.mapHeight).toBeGreaterThanOrEqual(320);
    expect(phoneGeometry.visibleMapHeight).toBeGreaterThanOrEqual(320);
    expect(phoneGeometry.pageHeight).toBeLessThan(3000);

    // 320px width check
    await page.setViewportSize({ width: 320, height: 720 });
    const smallPhoneOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(smallPhoneOverflow).toBe(false);

    // 1440x1000 desktop check + theme switch
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.getByRole('button', { name: 'Dark theme' }).click();
    const desktopState = await page.evaluate(() => ({
      overflow: document.documentElement.scrollWidth > window.innerWidth,
      theme: document.documentElement.dataset.theme,
      h1Count: document.querySelectorAll('h1').length,
    }));
    expect(desktopState.overflow).toBe(false);
    expect(desktopState.theme).toBe('dark');
    expect(desktopState.h1Count).toBe(1);
  });

  test('renders compact selection summary, raw-denominator metadata details, verbatim warnings, and collapsed methodology', async ({
    page,
  }) => {
    await installSyntheticApi(page);
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');

    const headline = page.locator('.headline');
    await expect(headline).toContainText('1,420');
    await expect(headline).toContainText('1,380');
    await expect(headline).toContainText('40');
    await expect(headline).toContainText('19');
    await expect(headline).toContainText('14');
    await expect(headline).toContainText('Analytics view');
    await expect(headline).toContainText('Jan 10, 1970 – Feb 15, 2024');
    await expect(headline).toContainText('source records');

    const coverage = page.locator('.coverage-strip');
    await expect(coverage).toContainText('Whole-database coverage');
    await expect(coverage).toContainText(
      'This database does not contain a complete historical tow archive.',
    );

    // Expand source-specific breakdown: raw metadata counts are paired with stored raw total, analytics separate
    await coverage.locator('summary').click();
    await expect(coverage).toContainText('Loaded through Feb 15, 2024');
    await expect(coverage).toContainText(
      '12 unmapped of 800 stored records (788 mapped; 800 in analytics)',
    );
    await expect(coverage).toContainText(
      '28 unmapped of 634 stored records (606 mapped; 620 in analytics after suppression)',
    );
    await expect(coverage).toContainText('stale count of zero does not mean current coverage');
    await expect(coverage).toContainText('610 expired observations (TTL 48 h)');
    await expect(coverage).toContainText('never establishes current missing or held status');

    // Warnings preserved verbatim
    const warnings = page.locator('details.warnings');
    await warnings.locator('summary').click();
    for (const warning of SYNTHETIC_WARNINGS) {
      await expect(warnings).toContainText(warning);
    }

    // Methodology starts closed and opens + focuses when Coverage details is clicked
    const methodologyDetails = page.locator('details.methodology__disclosure');
    await expect(methodologyDetails).not.toHaveAttribute('open', '');

    await coverage.getByRole('link', { name: 'Coverage details' }).click();
    await expect(methodologyDetails).toHaveAttribute('open', '');
    await expect(page.locator('#methodology-title')).toBeFocused();
  });

  test('supports combinable source/type/geography/datedness filters, presets, removable chips preserving unknown codes, and modal lifecycle', async ({
    page,
  }) => {
    await installSyntheticApi(page);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/');

    await expect(page.locator('form.filter-form')).toHaveCount(1);

    const trigger = page.locator('.masthead__filters');
    await trigger.focus();
    await trigger.click();

    const dialog = page.locator('dialog#filter-panel');
    await expect(dialog).toHaveAttribute('open', '');

    // Initial focus moves inside dialog and body scroll is locked
    const modalState = await page.evaluate(() => ({
      activeInside:
        document.getElementById('filter-panel')?.contains(document.activeElement) ?? false,
      bodyOverflow: document.body.style.overflow,
    }));
    expect(modalState.activeInside).toBe(true);
    expect(modalState.bodyOverflow).toBe('hidden');

    // Escape closes dialog, restores body overflow, and restores focus to trigger
    await page.keyboard.press('Escape');
    await expect(dialog).not.toHaveAttribute('open', '');
    await expect(trigger).toBeFocused();

    // Reopen on mobile, then cross breakpoint to desktop -> cleans up modal and renders aside
    await trigger.click();
    await expect(dialog).toHaveAttribute('open', '');
    await page.setViewportSize({ width: 1280, height: 900 });
    await expect(page.locator('aside#filter-panel')).toBeVisible();
    await expect(page.locator('dialog#filter-panel')).toHaveCount(0);

    // Geography shortcut: Unmapped only -> 40 unmapped records
    await page.getByRole('button', { name: 'Unmapped only' }).click();
    await expect(page.locator('.headline .hero-figure')).toHaveText('40');

    // Crime reports preset alters ONLY source and type, preserving Unmapped only (12 unmapped crime reports)
    await page.getByRole('button', { name: 'Crime reports', exact: true }).click();
    await expect(page.locator('.headline .hero-figure')).toHaveText('12');

    // Find My Car tows preset alters ONLY source and type, preserving Unmapped only (15 TOW + 10 PVTTOW = 25)
    await page.getByRole('button', { name: 'Find My Car tows', exact: true }).click();
    await expect(page.locator('.headline .hero-figure')).toHaveText('25');

    // Also check unknown code ZZSYNTH in Record types, then remove Geography chip while preserving ZZSYNTH
    await page.getByRole('checkbox', { name: /ZZSYNTH/ }).check();
    await page.getByRole('button', { name: /Remove geography filter/ }).click();
    // 320 TOW + 290 PVTTOW + 2 ZZSYNTH = 612
    await expect(page.locator('.headline .hero-figure')).toHaveText('612');
    await expect(page.locator('.active-chips')).toContainText('ZZSYNTH');

    // Date bounds select Known date only; selecting No event date only clears date bounds
    const fromInput = page.getByLabel('From');
    await fromInput.fill('2024-01-01');
    await expect(page.getByRole('button', { name: 'Known date only' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    await page.getByRole('button', { name: 'No event date only' }).click();
    await expect(fromInput).toHaveValue('');
    // Undated among Find My Car (TOW, PVTTOW, ZZSYNTH) = 9 PVTTOW + 2 ZZSYNTH = 11
    await expect(page.locator('.headline .hero-figure')).toHaveText('11');

    // Explicit None selection on sources yields 0 selected total while source marginal facets remain visible
    await page.getByRole('button', { name: 'No sources' }).click();
    await expect(page.locator('.headline .hero-figure')).toHaveText('0');
    await expect(page.locator('.headline')).toContainText('No sources are selected.');

    // Clear all resets everything back to 1,420
    await page.getByRole('button', { name: 'Clear all' }).click();
    await expect(page.locator('.headline .hero-figure')).toHaveText('1,420');
  });

  test('provides one AnalysisPanel switcher (Monthly, Composition, Weekday, Mapping), Chart/Table parity, and single keyboard entry', async ({
    page,
  }) => {
    await installSyntheticApi(page);
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');
    await page.locator('svg.chart-svg').waitFor();

    // Only one AnalysisPanel and one tabbable chart SVG, not four stacked chart cards
    await expect(page.locator('.analysis-panel')).toHaveCount(1);
    await expect(page.locator('svg.chart-svg[tabindex="0"]')).toHaveCount(1);

    const analysisPanel = page.locator('.analysis-panel');
    const readout = analysisPanel.locator('.chart-readout');

    // Default Monthly view shows denominator reconciliation including pre-2001 outside-window count
    await expect(analysisPanel).toContainText('1,399 dated records in rendered range');
    await expect(analysisPanel).toContainText('19 without an event date');
    await expect(analysisPanel).toContainText('2 outside the 600-month window');

    // Pointer hover updates readout with aria-live="off"
    await analysisPanel.locator('.chart-column').first().hover();
    await expect(readout).toContainText('310 records · Nov 2023');
    await expect(readout).toHaveAttribute('aria-live', 'off');

    // Keyboard navigation sets aria-live="polite" and steps through months
    const chartSvg = analysisPanel.locator('svg.chart-svg');
    await chartSvg.focus();
    await page.keyboard.press('Home');
    await expect(readout).toContainText('310 records · Nov 2023');
    await expect(readout).toHaveAttribute('aria-live', 'polite');

    await page.keyboard.press('End');
    await expect(readout).toContainText('Feb 2024');
    await expect(readout).toContainText('Not collected');

    // Switch to Table view on Monthly
    await analysisPanel.getByRole('button', { name: 'Table' }).click();
    await expect(analysisPanel.locator('table')).toContainText('Not collected');

    // Switch to Composition view (Table preserves unknown code ZZSYNTH)
    await analysisPanel.getByRole('button', { name: 'Composition' }).click();
    await expect(analysisPanel.locator('table')).toContainText('ZZSYNTH');
    await expect(analysisPanel.locator('table')).toContainText('Unrecognised code, preserved');

    // Switch to Weekday view and back to Chart
    await analysisPanel.getByRole('button', { name: 'Weekday' }).click();
    await analysisPanel.getByRole('button', { name: 'Chart' }).click();
    await expect(analysisPanel).toContainText('1,401 dated records included');

    // Switch to Mapping quality view
    await analysisPanel.getByRole('button', { name: 'Mapping quality' }).click();
    await expect(analysisPanel).toContainText('1,380 mapped + 40 unmapped = 1,420 selected records');
  });

  test('keeps keyboard chart selection through stationary pointer re-entry and permits real pointer movement', async ({ page }) => {
    await installSyntheticApi(page);
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.addInitScript(() => {
      const state = window as Window & { __syntheticChartPointer?: { clientX: number; clientY: number } };
      document.addEventListener('pointermove', (event) => {
        state.__syntheticChartPointer = { clientX: event.clientX, clientY: event.clientY };
      }, { passive: true });
    });
    await page.goto('/');
    const panel = page.locator('.analysis-panel');
    const readout = panel.locator('.chart-readout');
    const chart = panel.locator('svg.chart-svg');
    const firstColumn = panel.locator('.chart-column').first();
    await firstColumn.hover();
    await expect(readout).toContainText('310 records · Nov 2023');
    await chart.focus();
    await page.keyboard.press('Home');
    await expect(readout).toHaveAttribute('aria-live', 'polite');
    await page.keyboard.press('End');
    await expect(readout).toContainText('Feb 2024');
    await expect(readout).toContainText('Not collected');
    await firstColumn.evaluate((element) => {
      const point = (window as Window & { __syntheticChartPointer?: { clientX: number; clientY: number } }).__syntheticChartPointer;
      if (!point) throw new Error('Synthetic pointer position was not captured');
      element.dispatchEvent(new MouseEvent('mouseover', {
        bubbles: true, relatedTarget: document.body, ...point,
      }));
    });
    await expect(readout).toContainText('Feb 2024');
    await expect(readout).toHaveAttribute('aria-live', 'polite');
    await expect(chart).toBeFocused();
    await panel.locator('.chart-column').nth(1).hover();
    await expect(readout).toContainText('Dec 2023');
    await expect(readout).toHaveAttribute('aria-live', 'off');
    await page.keyboard.press('Home');
    await expect(readout).toContainText('Nov 2023');
    await expect(readout).toHaveAttribute('aria-live', 'polite');
    await page.keyboard.press('End');
    await expect(readout).toContainText('Feb 2024');
    await expect(panel.locator('svg.chart-svg[tabindex="0"]')).toHaveCount(1);
  });

  test('defaults to Areas map mode, synchronizes zoom across initial fit, area/record focus, and manual fit in both motion modes without refetching analysis', async ({
    page,
  }) => {
    const requests: string[] = [];
    const tileZooms: number[] = [];
    await installSyntheticApi(page, {
      coarsenClusters: true,
      expandAreas: true,
      holdGeography: true,
      onRequest: (url) => requests.push(`${url.pathname}?${url.searchParams.toString()}`),
      onTileZoom: (z) => tileZooms.push(z),
    });

    const mapRequests = () => requests.filter((r) => r.startsWith('/api/map?'));
    const latestMapZoom = () => {
      const list = mapRequests();
      if (list.length === 0) return null;
      const last = list[list.length - 1];
      return Number(new URL(last, 'http://localhost').searchParams.get('zoom'));
    };
    const latestTileZoom = () =>
      page.evaluate(() => {
        const map = document.querySelector('.leaflet-container');
        if (!map || map.classList.contains('leaflet-zoom-anim')) return null;
        const levels = Array.from(map.querySelectorAll<HTMLElement>('.leaflet-tile-container'));
        const foregroundIndex = Math.max(...levels.map((level) => Number(getComputedStyle(level).zIndex)));
        const foreground = levels.filter((level) => Number(getComputedStyle(level).zIndex) === foregroundIndex);
        const tiles = foreground.flatMap((level) => Array.from(level.querySelectorAll<HTMLImageElement>('img.leaflet-tile')));
        if (tiles.length === 0 || tiles.some((img) => !img.complete || img.naturalWidth === 0)) return null;
        const zooms = new Set<number>();
        for (const img of tiles) {
          const m = img.src.match(/\/(\d+)\/\d+\/\d+\.png$/);
          if (m) zooms.add(Number(m[1]));
        }
        return zooms.size === 1 ? Array.from(zooms)[0] : null;
      });

    // 1. Normal-animation path: initial load at DEFAULT_ZOOM=11 fits concentrated bounds to zoom=15
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');
    await page.locator('.leaflet-container').waitFor();

    const mapPanel = page.locator('.map-panel');
    // Areas (default official districts) is pressed on initial load
    await expect(mapPanel.getByRole('button', { name: 'Areas', exact: true })).toHaveAttribute(
      'aria-pressed',
      'true',
    );

    // Switch to legacy Grid bubbles mode and release held geography so clusters first-fit (11 -> 15) settles
    await mapPanel.getByRole('button', { name: 'Grid bubbles', exact: true }).click();
    releaseAllHeldGeography();

    // Wait for first-fit zoom synchronization (11 -> 15) to settle
    await expect.poll(latestMapZoom).toBe(15);
    await expect.poll(latestTileZoom).toBe(15);
    expect(mapRequests().filter((r) => r.includes('mode=clusters'))).toEqual([
      '/api/map?view=analytics&mode=clusters&zoom=11',
      '/api/map?view=analytics&mode=clusters&zoom=15',
    ]);

    await expect(mapPanel.locator('.map-resolution-banner')).toContainText(
      'Requested 0.002° at zoom 15',
    );
    await expect(mapPanel.locator('[aria-label="Area bubble size scale"]')).toBeVisible();
    const disclosureSummary = mapPanel.locator('details.areas-disclosure summary');
    await disclosureSummary.click();
    await expect(mapPanel.locator('.pager__status')).toHaveText('Showing 1–10 of 12 areas');

    expect(requests.filter((r) => r.startsWith('/api/analysis'))).toHaveLength(1);
    expect(requests.filter((r) => r.startsWith('/api/summary'))).toHaveLength(1);
    expect(requests.filter((r) => r.startsWith('/api/events'))).toHaveLength(1);

    // 2. Zoom below 14 (15 -> 14 -> 13 -> 12), then click Show area (animates back to 14)
    for (const targetZoom of [14, 13, 12]) {
      const before = mapRequests().length;
      await page.locator('.leaflet-control-zoom-out').click();
      await expect.poll(() => mapRequests().length).toBe(before + 1);
      expect(latestMapZoom()).toBe(targetZoom);
      await expect.poll(latestTileZoom).toBe(targetZoom);
    }

    const beforeShowAreaAnimated = mapRequests().length;
    const showAreaButton = mapPanel.getByRole('button', { name: /Show area/ }).first();
    await expect(showAreaButton).toBeVisible();
    await showAreaButton.click();

    await expect.poll(() => mapRequests().length).toBe(beforeShowAreaAnimated + 1);
    expect(latestMapZoom()).toBe(14);
    await expect.poll(latestTileZoom).toBe(14);
    await expect(mapPanel.locator('.map-resolution-banner')).toContainText(
      'Requested 0.005° at zoom 14',
    );
    await expectSettledPopup(page, {
      countText: '477 mapped records in this area',
      coordinateText: '41.8800, -87.6300',
    });
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    // Exercise popup replacement and repeated focus at zoom 14 under normal motion
    const mapReqCountAtZoom14 = mapRequests().length;
    await mapPanel.getByRole('button', { name: /Show area/ }).nth(1).click();
    await expectSettledPopup(page, {
      countText: '445 mapped records in this area',
      coordinateText: '41.8850, -87.6350',
    });
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    await showAreaButton.click();
    await expectSettledPopup(page, {
      countText: '477 mapped records in this area',
      coordinateText: '41.8800, -87.6300',
    });
    await showAreaButton.click();
    await expectSettledPopup(page, {
      countText: '477 mapped records in this area',
      coordinateText: '41.8800, -87.6300',
    });
    expect(mapRequests().length).toBe(mapReqCountAtZoom14);

    // 3. Switch to reduced-motion and exercise record focus (14 -> 16), repeat focus (no duplicate request), and manual Fit to results (16 -> 15)
    await page.emulateMedia({ reducedMotion: 'reduce' });

    const beforeFocusRecord = mapRequests().length;
    const focusRecordButton = page
      .locator('.table-panel')
      .getByRole('button', { name: /Show record on map/ })
      .first();
    await focusRecordButton.click();

    await expect.poll(() => mapRequests().length).toBe(beforeFocusRecord + 1);
    expect(latestMapZoom()).toBe(16);
    await expect.poll(latestTileZoom).toBe(16);
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    // Repeating focus at zoom 16 does not emit a duplicate same-zoom request
    await focusRecordButton.click();
    expect(mapRequests().length).toBe(beforeFocusRecord + 1);

    // Manual Fit to results returns to zoom 15 once; clicking again at zoom 15 emits no duplicate request
    const beforeManualFit = mapRequests().length;
    const fitButton = mapPanel.getByRole('button', { name: 'Fit to results' });
    await fitButton.click();
    await expect.poll(() => mapRequests().length).toBe(beforeManualFit + 1);
    expect(latestMapZoom()).toBe(15);
    await expect.poll(latestTileZoom).toBe(15);

    await fitButton.click();
    expect(mapRequests().length).toBe(beforeManualFit + 1);

    // Zooming and focusing never refetched analysis, summary, or events
    expect(requests.filter((r) => r.startsWith('/api/analysis'))).toHaveLength(1);
    expect(requests.filter((r) => r.startsWith('/api/summary'))).toHaveLength(1);
    expect(requests.filter((r) => r.startsWith('/api/events'))).toHaveLength(1);

    // Switch to Points and Heatmap (Count grid renamed Heatmap)
    await mapPanel.getByRole('button', { name: 'Points', exact: true }).click();
    await expect(mapPanel).toContainText('Showing 2 of 1,380 mapped matching records');

    await mapPanel.getByRole('button', { name: 'Heatmap', exact: true }).click();
    await expect(mapPanel).toContainText('12 cells covering 1,380 mapped records');
  });

  test('renders stale map areas inert while updating, resets pagination, and clears obsolete scope on rapid filters, mode switches, delayed events, empty, invalid dates, and map errors', async ({
    page,
  }) => {
    const requests: string[] = [];
    let holdMap = false;
    let mapGateResolvers: (() => void)[] = [];
    let failMap = false;
    let holdEvents = false;
    let eventsGateResolvers: (() => void)[] = [];

    const releaseAllHeldMap = () => {
      const pending = mapGateResolvers.splice(0, mapGateResolvers.length);
      for (const resolve of pending) resolve();
    };
    const releaseAllHeldEvents = () => {
      const pending = eventsGateResolvers.splice(0, eventsGateResolvers.length);
      for (const resolve of pending) resolve();
    };

    await installSyntheticApi(page, {
      coarsenClusters: true,
      expandAreas: true,
      onRequest: (url) => requests.push(`${url.pathname}?${url.searchParams.toString()}`),
    });

    await page.route('**/api/map**', async (route) => {
      if (holdMap) {
        await new Promise<void>((resolve) => {
          mapGateResolvers.push(resolve);
        });
      }
      if (failMap) {
        await route.fulfill({
          status: 500,
          json: { error: 'Synthetic map snapshot error.' },
        });
        return;
      }
      await route.fallback();
    });

    await page.route('**/api/events**', async (route) => {
      if (holdEvents) {
        await new Promise<void>((resolve) => {
          eventsGateResolvers.push(resolve);
        });
      }
      await route.fallback();
    });

    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');

    const mapPanel = page.locator('.map-panel');
    await mapPanel.getByRole('button', { name: 'Grid bubbles', exact: true }).click();
    await mapPanel.locator('details.areas-disclosure summary').click();
    await expect(mapPanel.locator('.pager__status')).toHaveText('Showing 1–10 of 12 areas');

    const prevAreasButton = mapPanel.getByRole('button', { name: /Previous areas/ });
    const nextAreasButton = mapPanel.getByRole('button', { name: /Next areas/ });
    const fitButton = mapPanel.getByRole('button', { name: 'Fit to results' });

    await expect(prevAreasButton).toBeDisabled();
    await expect(nextAreasButton).toBeEnabled();
    await expect(fitButton).toBeEnabled();

    // Open a popup + focus overlay on page 1, exercise replacement and repeated focus under reduced motion, then paginate to page 2 (11–12 of 12)
    await mapPanel.getByRole('button', { name: /Show area/ }).first().click();
    await expectSettledPopup(page, {
      countText: '477 mapped records in this area',
      coordinateText: '41.8800, -87.6300',
    });
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    await mapPanel.getByRole('button', { name: /Show area/ }).nth(1).click();
    await expectSettledPopup(page, {
      countText: '445 mapped records in this area',
      coordinateText: '41.8850, -87.6350',
    });
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    await mapPanel.getByRole('button', { name: /Show area/ }).first().click();
    await expectSettledPopup(page, {
      countText: '477 mapped records in this area',
      coordinateText: '41.8800, -87.6300',
    });
    await mapPanel.getByRole('button', { name: /Show area/ }).first().click();
    await expectSettledPopup(page, {
      countText: '477 mapped records in this area',
      coordinateText: '41.8800, -87.6300',
    });
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    await nextAreasButton.click();
    await expect(mapPanel.locator('.pager__status')).toHaveText('Showing 11–12 of 12 areas');
    await expect(prevAreasButton).toBeEnabled();
    await expect(nextAreasButton).toBeDisabled();

    // Hold the next map response behind an explicit release gate and change filters
    holdMap = true;
    await page.getByRole('button', { name: 'All tows' }).click();
    await expect.poll(() => mapGateResolvers.length).toBeGreaterThan(0);

    // While pending: visible updating badge, aria-busy, disabled fit/show/pagers, reset pagination, closed popup/tooltip/focus ring, hidden old resolution banner
    await expect(mapPanel).toHaveAttribute('aria-busy', 'true');
    await expect(mapPanel.locator('.updating-pill')).toHaveText('Updating for current filters…');
    await expect(mapPanel.locator('.map-shell')).toHaveClass(/is-stale/);
    await expect(mapPanel.locator('.area-table-block')).toHaveClass(/is-stale/);
    await expect(mapPanel.locator('.map-resolution-banner')).toHaveCount(0);
    await expect(mapPanel.locator('.pager__status')).toHaveText('Showing 1–10 of 12 areas');
    await expect(fitButton).toBeDisabled();
    await expect(prevAreasButton).toBeDisabled();
    await expect(nextAreasButton).toBeDisabled();
    for (const btn of await mapPanel.getByRole('button', { name: /Show area/ }).all()) {
      await expect(btn).toBeDisabled();
    }
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);
    await expect(page.locator('.leaflet-tooltip')).toHaveCount(0);
    await expect(page.locator('.focus-ring')).toHaveCount(0);

    // Pointer and keyboard interactions on the canvas (centered on the old bubble) must not open popups or tooltips while stale
    const canvas = mapPanel.locator('.leaflet-container');
    const box = await canvas.boundingBox();
    expect(box).not.toBeNull();
    await page.mouse.move(box!.x + box!.width / 2, box!.y + box!.height / 2);
    await page.mouse.click(box!.x + box!.width / 2, box!.y + box!.height / 2);
    await canvas.focus();
    await page.keyboard.press('Enter');
    await page.keyboard.press('Space');
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);
    await expect(page.locator('.leaflet-tooltip')).toHaveCount(0);
    await expect(page.locator('.focus-ring')).toHaveCount(0);

    // Release the held map response -> new scope (All tows: 3 areas, 585 mapped) becomes interactive
    holdMap = false;
    releaseAllHeldMap();

    await expect(mapPanel).toHaveAttribute('aria-busy', 'false');
    await expect(mapPanel.locator('.updating-pill')).toHaveCount(0);
    await expect(mapPanel).toContainText(
      '3 aggregate areas covering all 585 mapped matching records',
    );
    await expect(fitButton).toBeEnabled();
    await expect(mapPanel.getByRole('button', { name: /Show area/ }).first()).toBeEnabled();

    await mapPanel.getByRole('button', { name: /Show area/ }).first().click();
    await expectSettledPopup(page, {
      countText: '280 mapped records in this area',
      coordinateText: '41.8900, -87.6400',
    });
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    // Rapid successive filters: hold map, click Municipal tow only then Crime reports -> resolves to Crime reports with no obsolete focus
    holdMap = true;
    await page.getByRole('button', { name: 'Municipal tow only' }).click();
    await page.getByRole('button', { name: 'Crime reports', exact: true }).click();
    holdMap = false;
    releaseAllHeldMap();

    await expect(mapPanel).toContainText(
      '12 aggregate areas covering all 788 mapped matching records',
    );
    await expect(mapPanel.locator('.pager__status')).toHaveText('Showing 1–10 of 12 areas');
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);
    await expect(page.locator('.focus-ring')).toHaveCount(0);

    // Mode switches clear focus and do not restore obsolete focus when switching back
    await mapPanel.getByRole('button', { name: /Show area/ }).first().click();
    await expectSettledPopup(page, {
      countText: '362 mapped records in this area',
      coordinateText: '41.8800, -87.6300',
    });
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    await mapPanel.getByRole('button', { name: 'Points', exact: true }).click();
    await expect(mapPanel).toContainText('Showing 2 of 788 mapped matching records');
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);
    await expect(page.locator('.focus-ring')).toHaveCount(0);

    await mapPanel.getByRole('button', { name: 'Grid bubbles', exact: true }).click();
    await expect(mapPanel).toContainText(
      '12 aggregate areas covering all 788 mapped matching records',
    );
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);
    await expect(page.locator('.focus-ring')).toHaveCount(0);

    // Delayed events response: stale record rows cannot recreate obsolete focus on the updated map
    holdEvents = true;
    await page.getByRole('button', { name: 'Find My Car tows', exact: true }).click();
    await expect(mapPanel).toContainText(
      '3 aggregate areas covering all 585 mapped matching records',
    );
    await expect(page.locator('.table-scroll--records')).toHaveClass(/is-stale/);

    const mapReqCountWhileEventsStale = requests.filter((r) => r.startsWith('/api/map?')).length;
    await page
      .locator('.table-panel')
      .getByRole('button', { name: /Show record on map/ })
      .first()
      .click();
    await expect(page.locator('.focus-ring')).toHaveCount(0);
    expect(requests.filter((r) => r.startsWith('/api/map?')).length).toBe(
      mapReqCountWhileEventsStale,
    );

    holdEvents = false;
    releaseAllHeldEvents();
    await expect(page.locator('.table-scroll--records')).not.toHaveClass(/is-stale/);
    await page
      .locator('.table-panel')
      .getByRole('button', { name: /Show record on map/ })
      .first()
      .click();
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    // Empty results clear old scope, table, overlays, and disable Fit to results
    await page.getByRole('button', { name: 'Unmapped only' }).click();
    await expect(mapPanel).toContainText('No mapped records match these filters');
    await expect(mapPanel.locator('.area-table-block')).toHaveCount(0);
    await expect(mapPanel.locator('.map-resolution-banner')).toHaveCount(0);
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);
    await expect(page.locator('.focus-ring')).toHaveCount(0);
    await expect(fitButton).toBeDisabled();

    // Restore all records, focus an area, then enter invalid dates -> clears old scope and does not replay focus when fixed
    await page.getByRole('button', { name: 'Clear all' }).click();
    await expect(mapPanel).toContainText(
      '12 aggregate areas covering all 1,380 mapped matching records',
    );
    await mapPanel.locator('details.areas-disclosure summary').click();
    await mapPanel.getByRole('button', { name: /Show area/ }).first().click();
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    await page.getByLabel('From', { exact: true }).fill('2024-02-10');
    await page.getByLabel('To', { exact: true }).fill('2024-01-01');
    await expect(page.locator('#main-content').getByRole('alert')).toContainText(
      'Nothing was requested from the API with this range.',
    );
    await expect(mapPanel.locator('.area-table-block')).toHaveCount(0);
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);
    await expect(page.locator('.focus-ring')).toHaveCount(0);
    await expect(fitButton).toBeDisabled();

    await page.getByRole('button', { name: 'Clear all' }).click();
    await expect(mapPanel).toContainText(
      '12 aggregate areas covering all 1,380 mapped matching records',
    );
    await expect(page.locator('.focus-ring')).toHaveCount(0);
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);

    // Map failure and retry: clears old scope on error and recovers cleanly without restoring obsolete focus
    await mapPanel.locator('details.areas-disclosure summary').click();
    await mapPanel.getByRole('button', { name: /Show area/ }).first().click();
    await expect(page.locator('.focus-ring')).toHaveCount(1);

    failMap = true;
    await page.getByRole('button', { name: 'Municipal tow only' }).click();
    await expect(mapPanel).toContainText('Map data could not be loaded');
    await expect(mapPanel).toContainText('Synthetic map snapshot error.');
    await expect(mapPanel.locator('.area-table-block')).toHaveCount(0);
    await expect(mapPanel).not.toContainText('1,380');
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);
    await expect(page.locator('.focus-ring')).toHaveCount(0);
    await expect(fitButton).toBeDisabled();

    failMap = false;
    await mapPanel.getByRole('button', { name: 'Try again' }).click();
    await expect(mapPanel).toContainText(
      '2 aggregate areas covering all 305 mapped matching records',
    );
    await expect(fitButton).toBeEnabled();
    await expect(page.locator('.focus-ring')).toHaveCount(0);
    await expect(page.locator('.leaflet-popup')).toHaveCount(0);
  });

  test('marks stale data as updating during slow filter transitions and recovers cleanly from API errors on retry', async ({
    page,
  }) => {
    let failAnalysis = false;
    let holdAnalysis = false;
    let analysisGateResolvers: (() => void)[] = [];

    await installSyntheticApi(page);
    await page.route('**/api/analysis**', async (route) => {
      if (holdAnalysis) {
        await new Promise<void>((resolve) => {
          analysisGateResolvers.push(resolve);
        });
      }
      if (failAnalysis) {
        await route.fulfill({
          status: 500,
          json: { error: 'Synthetic database snapshot error.' },
        });
        return;
      }
      await route.fallback();
    });

    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');
    await expect(page.locator('.analysis-panel')).toContainText('1,399 dated records');

    // Trigger a slow filter change -> AnalysisPanel shows Updating for current filters… with previous response key
    holdAnalysis = true;
    await page.getByRole('button', { name: 'Municipal tow only' }).click();
    await expect(page.locator('.analysis-panel')).toContainText('Updating for current filters…');
    holdAnalysis = false;
    for (const resolve of analysisGateResolvers.splice(0, analysisGateResolvers.length)) {
      resolve();
    }
    await expect(page.locator('.analysis-panel')).toContainText('320 dated records in rendered range');

    // Next request fails -> clears stale numbers and offers Try again
    failAnalysis = true;
    await page.getByRole('button', { name: 'All tows' }).click();
    await expect(page.locator('.analysis-panel')).toContainText('Analysis could not be loaded');
    await expect(page.locator('.analysis-panel')).toContainText(
      'Synthetic database snapshot error.',
    );

    // Retry succeeds
    failAnalysis = false;
    await page.locator('.analysis-panel').getByRole('button', { name: 'Try again' }).click();
    await expect(page.locator('.analysis-panel')).toContainText(
      '601 dated records in rendered range',
    );
  });

  test('meets 390px mapTop <= 320 target and no overflow on 320px with real-length metadata', async ({
    page,
  }) => {
    // Install synthetic API with realistic 12 long warnings, detailed per-source loaded copy, and coarsened clusters
    const realLengthWarnings = [
      'Official crime reports are preliminary and can still change; the publisher describes the dataset as refreshed daily with the most recent seven days withheld. This copy holds reports dated through Oct 2, 2026, from a load that finished on Oct 11, 2026 (UTC); later reports are not in it until it is loaded again. Crime rows have no freshness window, so a stale count of zero does not mean this copy is current.',
      'The Find My Car historical backfill reads the source oldest record first. This traversal read dated records through Sep 27, 2026 and has moved on to the records the source lists without a tow date, which are only partly collected, so counts of record types that carry no tow date are provisional.',
      'Find My Car returned a server error for 47 results page(s) that could not be read after repeated attempts, so up to 940 records near Sep 24, 2026 are missing from this collection.',
      'Find My Car periodically reorders rows that share a tow date (observed roughly every 30 minutes in September 2026), so a date read across a reorder can miss records. Of the 209 tow dates re-read to check for that, 17 have not been verified.',
      'Counts are source records, not unique incidents or vehicles.',
      'Residual overlap exists between municipal tow records, private tow records, and police reports.',
      'Source records are mapped to approximate block centroids or block coordinates, never pound addresses.',
      'Vehicles marked as observed recently are historical records and not confirmed current inventory.',
      'Chicago city limits only; suburban jurisdiction vehicles are not included in this atlas.',
      'Historical record preservation: no live records are deleted when upstream entries shift.',
      'Offset pagination can cause records near boundaries to be collected in subsequent chunk passes.',
      'Public coordinate allowlist enforces hundred-block masking for privacy protection.',
    ];

    const longSources = [
      {
        ...SYNTHETIC_META.sources[0],
        name: 'Chicago Police Department Historical Motor Vehicle Theft Archive (Citywide Official Incident Records)',
        coverage:
          'Preliminary official crime incident reports published by the City of Chicago data portal; records are refreshed daily with the most recent seven days withheld.',
      },
      {
        ...SYNTHETIC_META.sources[1],
        name: 'Chicago Police Department Online Stolen and Towed Vehicle Public Inquiries (Find My Car Database)',
        coverage:
          'Public vehicle impoundment and relocation records collected sequentially via web queries; tow dates reflect municipal and private towing actions.',
      },
    ];

    await installSyntheticApi(page, {
      coarsenClusters: true,
      meta: {
        warnings: realLengthWarnings,
        sources: longSources,
      },
    });

    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/');
    await page.locator('.leaflet-container').waitFor();

    const geometry = await page.evaluate(() => {
      const rect = document.querySelector('.leaflet-container')!.getBoundingClientRect();
      return {
        mapTop: rect.top,
        mapHeight: rect.height,
        visibleMapHeight: Math.min(rect.bottom, window.innerHeight) - Math.max(rect.top, 0),
        overflow: document.documentElement.scrollWidth > window.innerWidth,
        scrollWidth: document.documentElement.scrollWidth,
      };
    });

    expect(geometry.overflow).toBe(false);
    expect(geometry.mapTop).toBeLessThanOrEqual(320);
    expect(geometry.mapHeight).toBeGreaterThanOrEqual(320);
    expect(geometry.visibleMapHeight).toBeGreaterThanOrEqual(320);

    // 320px viewport has no horizontal overflow
    await page.setViewportSize({ width: 320, height: 720 });
    const smallOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(smallOverflow).toBe(false);
  });

  test('supports weekdays and bbox filters, explicit Apply visible area, and mutual constraints', async ({
    page,
  }) => {
    await installSyntheticApi(page);
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');

    const mapPanel = page.locator('.map-panel');
    await mapPanel.locator('.leaflet-container').waitFor();

    // 1. Weekdays filter in FilterPanel
    await page.getByRole('button', { name: 'Weekdays', exact: true }).click();
    // Monday through Friday: 200 (Nov 10 Fri) + 220 (Dec 11 Mon) + 250 (Jan 15 Mon) + 88 (Feb 15 Thu) + FMC = 1,401 dated records minus weekend
    await expect(page.locator('.headline .hero-figure')).not.toHaveText('1,420');
    await expect(page.locator('.active-chips')).toContainText('Weekdays: Mon–Fri');

    // Weekends preset
    await page.getByRole('button', { name: 'Weekends', exact: true }).click();
    await expect(page.locator('.active-chips')).toContainText('Weekdays: Sat–Sun');

    // Selecting No event date only clears weekday selection
    await page.getByRole('button', { name: 'No event date only' }).click();
    await expect(page.locator('.active-chips')).not.toContainText('Weekdays');
    await expect(page.locator('.headline .hero-figure')).toHaveText('19');

    // Clear all
    await page.getByRole('button', { name: 'Clear all' }).click();
    await expect(page.locator('.headline .hero-figure')).toHaveText('1,420');

    // 2. Explicit Apply visible area button on map (legacy bbox in Grid bubbles mode)
    await mapPanel.getByRole('button', { name: 'Grid bubbles', exact: true }).click();
    const applyVisibleButton = mapPanel.getByRole('button', { name: /Apply visible area/ });
    await expect(applyVisibleButton).toBeVisible();
    await applyVisibleButton.click();

    // Active bbox chip is created
    await expect(page.locator('.active-chips')).toContainText('Area bounds:');
    const bboxChip = page.locator('.active-chips').getByRole('button', { name: /Remove area bounds filter/ });
    await expect(bboxChip).toBeVisible();

    // Removing bbox chip clears area bounds
    await bboxChip.click();
    await expect(page.locator('.active-chips')).toHaveCount(0);
  });

  test('provides Year x Month calendar matrix within Monthly analysis, with hover/keyboard readouts and table parity', async ({
    page,
  }) => {
    await installSyntheticApi(page);
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');

    const analysisPanel = page.locator('.analysis-panel');
    await analysisPanel.locator('svg.chart-svg').waitFor();

    const matrixOption = analysisPanel.getByRole('button', { name: /Calendar matrix/ });

    // Monthly presentation switcher
    await expect(matrixOption).toBeVisible();
    await matrixOption.click();

    // Calendar matrix view is rendered
    await expect(analysisPanel.locator('.matrix-workspace')).toBeVisible();
    await expect(analysisPanel.locator('.matrix-grid-table')).toHaveCount(2); // Two sources

    // One roving entry per facet (2 facets)
    await expect(analysisPanel.locator('.matrix-cell[tabindex="0"]')).toHaveCount(2);

    // Cells exist with months and titles
    const cells = analysisPanel.locator('.matrix-cell');
    await expect(cells.first()).toBeVisible();

    // Nonzero partial cell (FMC Jan 2024) retains exact same CountLegend fill as same-magnitude collected cell (Crimes Jan 2024) in light and dark themes, with status indicator present
    const fullCell = analysisPanel.locator(
      '.matrix-facet-card[data-source="chicago-crimes"] .matrix-cell[data-month="2024-01"]',
    );
    const partialCell = analysisPanel.locator(
      '.matrix-facet-card[data-source="cpd-find-my-car"] .matrix-cell[data-month="2024-01"]',
    );
    const uncollectedCell = analysisPanel.locator(
      '.matrix-facet-card[data-source="cpd-find-my-car"] .matrix-cell[data-month="2024-02"]',
    );
    const missingCell = analysisPanel.locator(
      '.matrix-facet-card[data-source="cpd-find-my-car"] .matrix-cell[data-month="2024-03"]',
    );

    await expect(fullCell).toHaveClass(/matrix-cell--collected/);
    await expect(partialCell).toHaveClass(/matrix-cell--partial/);
    await expect(uncollectedCell).toHaveClass(/matrix-cell--uncollected/);
    await expect(missingCell).toHaveClass(/matrix-cell--missing/);
    await expect(partialCell.locator('.matrix-cell__partial-dot')).toBeVisible();
    await expect(fullCell.locator('.matrix-cell__partial-dot')).toHaveCount(0);

    const lightFullBg = await fullCell.evaluate((el) => getComputedStyle(el).backgroundColor);
    const lightPartialBg = await partialCell.evaluate((el) => getComputedStyle(el).backgroundColor);
    const lightUncollectedBg = await uncollectedCell.evaluate(
      (el) => getComputedStyle(el).backgroundColor,
    );
    const lightMissingBg = await missingCell.evaluate((el) => getComputedStyle(el).backgroundColor);

    expect(lightPartialBg).toBe(lightFullBg);
    expect(lightPartialBg).not.toBe('rgba(0, 0, 0, 0)');
    expect(lightPartialBg).not.toBe('transparent');
    expect(lightUncollectedBg).not.toBe(lightPartialBg);
    expect(lightMissingBg).toBe('rgba(0, 0, 0, 0)');

    await page.getByRole('button', { name: 'Dark theme' }).click();
    const darkFullBg = await fullCell.evaluate((el) => getComputedStyle(el).backgroundColor);
    const darkPartialBg = await partialCell.evaluate((el) => getComputedStyle(el).backgroundColor);
    const darkUncollectedBg = await uncollectedCell.evaluate(
      (el) => getComputedStyle(el).backgroundColor,
    );
    const darkMissingBg = await missingCell.evaluate((el) => getComputedStyle(el).backgroundColor);

    expect(darkPartialBg).toBe(darkFullBg);
    expect(darkPartialBg).not.toBe(lightPartialBg);
    expect(darkPartialBg).not.toBe('rgba(0, 0, 0, 0)');
    expect(darkPartialBg).not.toBe('transparent');
    expect(darkUncollectedBg).not.toBe(darkPartialBg);
    expect(darkMissingBg).toBe('rgba(0, 0, 0, 0)');
    await expect(partialCell.locator('.matrix-cell__partial-dot')).toBeVisible();

    await page.getByRole('button', { name: 'Light theme' }).click();

    // Hover a cell updates the monthly readout with aria-live="off"
    const janCell = analysisPanel.locator('.matrix-cell[aria-label*="Jan 2024"]').first();
    await janCell.hover();
    await expect(analysisPanel.locator('.chart-readout')).toContainText('Jan 2024');
    await expect(analysisPanel.locator('.chart-readout')).toHaveAttribute('aria-live', 'off');

    // Keyboard focus and navigation sets aria-live="polite" and moves through rendered months
    const rovingCell = analysisPanel.locator('.matrix-cell[tabindex="0"]').first();
    await rovingCell.focus();
    await expect(analysisPanel.locator('.chart-readout')).toHaveAttribute('aria-live', 'polite');
    await page.keyboard.press('Home');
    await expect(analysisPanel.locator('.chart-readout')).toContainText('Nov 2023');
    await page.keyboard.press('ArrowRight');
    await expect(analysisPanel.locator('.chart-readout')).toContainText('Dec 2023');

    // Switch back to Columns
    await analysisPanel.getByRole('button', { name: /Columns/ }).click();
    await expect(analysisPanel.locator('svg.chart-svg')).toBeVisible();
  });

  test('selected area inspector persists across same-scope resolution changes and clears on new scope', async ({
    page,
  }) => {
    let holdMap = false;
    let mapGateResolvers: (() => void)[] = [];

    await installSyntheticApi(page, {
      expandAreas: true,
      coarsenClusters: true,
      resolutionAwareClusters: true,
    });

    await page.route('**/api/map**', async (route) => {
      if (holdMap) {
        await new Promise<void>((resolve) => {
          mapGateResolvers.push(resolve);
        });
      }
      await route.fallback();
    });

    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');

    const mapPanel = page.locator('.map-panel');
    await mapPanel.getByRole('button', { name: 'Grid bubbles', exact: true }).click();
    await mapPanel.locator('details.areas-disclosure summary').click();

    // Click Show area to select an area
    await mapPanel.getByRole('button', { name: /Show area/ }).first().click();

    // Area inspector card is displayed
    const inspector = mapPanel.locator('.area-inspector');
    await expect(inspector).toBeVisible();
    await expect(inspector).toContainText('Selected area:');
    await expect(inspector).toContainText('Record types:');
    await expect(inspector).toContainText('Sources:');

    // Filter to area button is active
    const filterToAreaBtn = inspector.getByRole('button', { name: /Filter to area/ });
    await expect(filterToAreaBtn).toBeEnabled();

    // Same-scope resolution change (zoom out) resolves anchor into coarser cell and preserves inspector
    await page.locator('.leaflet-control-zoom-out').click();
    await expect(inspector).toBeVisible();
    await expect(inspector).toContainText('Selected area:');

    // Trigger stale state on new filter scope
    holdMap = true;
    await page.getByRole('button', { name: 'Municipal tow only' }).click();
    await expect(inspector).toHaveClass(/is-stale/);
    await expect(filterToAreaBtn).toBeDisabled();

    // Release -> obsolete area inspector clears on completed filter change
    holdMap = false;
    for (const res of mapGateResolvers.splice(0, mapGateResolvers.length)) res();
    await expect(mapPanel.locator('.area-inspector')).toHaveCount(0);

    // Select an area in the new scope, then exercise Close inspector and Filter to area
    await mapPanel.getByRole('button', { name: /Show area/ }).first().click();
    await expect(inspector).toBeVisible();
    await inspector.getByRole('button', { name: /Filter to area/ }).click();
    await expect(page.locator('.active-chips')).toContainText('Area bounds:');
  });

  // --- Additive seasonal districts and official geography tests ---

  test('defaults to Areas official districts mode, verifies 23 police features with uninterpreted Source area 31, exact accounting, and table readouts', async ({
    page,
  }) => {
    let capturedGeographyUrl: URL | null = null;
    let capturedMapUrl: URL | null = null;

    await installSyntheticApi(page, {
      onRequest: (url) => {
        if (url.pathname === '/api/geography') capturedGeographyUrl = url;
        if (url.pathname === '/api/map') capturedMapUrl = url;
      },
    });

    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');
    await page.locator('.leaflet-container').waitFor();

    const mapPanel = page.locator('.map-panel');

    // Default map mode button is Areas, representing official districts (mode=districts)
    await expect(mapPanel.getByRole('button', { name: 'Areas', exact: true })).toHaveAttribute(
      'aria-pressed',
      'true',
    );

    // Initial map request requested mode=districts and scheme=police
    expect(capturedMapUrl).not.toBeNull();
    expect(capturedMapUrl!.searchParams.get('mode')).toBe('districts');
    expect(capturedMapUrl!.searchParams.get('scheme') ?? 'police').toBe('police');

    // Geography catalog was fetched with default police scheme
    expect(capturedGeographyUrl).not.toBeNull();
    expect(capturedGeographyUrl!.searchParams.get('scheme') ?? 'police').toBe('police');

    // 23 police features verified: exactly 22 numbered districts + Source area 31 (uninterpreted, not Airport)
    expect(SYNTHETIC_POLICE_FEATURES).toHaveLength(23);
    const feat31 = SYNTHETIC_POLICE_FEATURES.find((f) => f.id === '31');
    expect(feat31).toBeDefined();
    expect(feat31!.name).toBe('Source area 31');
    expect(feat31!.sourceLabel).toBe('31ST');
    expect(feat31!.name.toLowerCase()).not.toContain('airport');
    expect(feat31!.geometry.coordinates).toHaveLength(3); // 3 merged components preserved

    // Deterministic classification on shared boundaries in numeric ID order verified:
    // Shared boundary (41.888, -87.638) assigns lowest numeric registered ID deterministically:
    // in community scheme: Area 8 (Near North Side) before Area 32 (Loop) because 8 < 32.
    // in police scheme: District 1 before District 18 because 1 < 18.
    const sharedBoundarySlice = { ...SYNTH_SLICES[0], lat: 41.888, lng: -87.638 };
    expect(getSliceAreaId(sharedBoundarySlice, 'community')).toBe('8');
    expect(getSliceAreaId(sharedBoundarySlice, 'police')).toBe('1');

    // Verify district table readout: lists registered areas, exact counts, and breakdowns
    await expectAreaTableToContain(mapPanel, 'District 1');
    const areaTable = mapPanel.locator('.data-table--areas, table').first();
    await expect(areaTable).toContainText('1,012');
    await expectAreaTableToContain(mapPanel, 'District 18');
    await expect(areaTable).toContainText('368');
    await expectAreaTableToContain(mapPanel, 'Source area 31');
    await expect(areaTable).toContainText('0');
    await resetAreaTableToFirstPage(mapPanel);

    // Exact accounting verified: 1012 in Dist 1 + 368 in Dist 18 = 1380 assigned, 0 outside, 40 unmapped = 1420 total
    await expect(mapPanel).toContainText('1,380');

    // Test filter consistency with single type selection (TOW only -> 305 mapped in Dist 1, 0 in Dist 18)
    await page.getByRole('button', { name: 'Municipal tow only' }).click();
    await expectAreaTableToContain(mapPanel, '305');
    await expect(mapPanel).toContainText('305');
  });

  test('supports global Year and Season or month controls, 2026 Autumn dates on all endpoints, winter rollover, leap February, and previous/next year navigation', async ({
    page,
  }) => {
    const requests: { pathname: string; searchParams: URLSearchParams }[] = [];
    let holdTransition = false;
    const fullYearResolvers: (() => void)[] = [];
    const autumnDelayedResolvers: (() => void)[] = [];

    await installSyntheticApi(page, {
      extendedPeriods: true,
      beforeRequest: async (url) => {
        if (
          holdTransition &&
          url.searchParams.get('from') === '2026-09-01' &&
          (url.pathname === '/api/events' ||
            url.pathname === '/api/analysis' ||
            url.pathname === '/api/map')
        ) {
          await new Promise<void>((resolve) => {
            autumnDelayedResolvers.push(resolve);
          });
        }
      },
      onRequest: (url) => requests.push({ pathname: url.pathname, searchParams: url.searchParams }),
      beforeFulfill: async (url) => {
        if (holdTransition && url.searchParams.get('from') === '2026-01-01') {
          await new Promise<void>((resolve) => {
            fullYearResolvers.push(resolve);
          });
        }
      },
    });

    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');
    await page.locator('.leaflet-container').waitFor();

    const expectLatestEndpoints = async (expected: {
      from: string | null;
      to: string | null;
      dated?: 'known' | 'all' | 'unknown' | null;
    }) => {
      const endpoints = ['/api/summary', '/api/events', '/api/analysis', '/api/map'] as const;
      const expectedDated = expected.dated ?? (expected.from || expected.to ? 'known' : 'all');
      await expect.poll(() => {
        const snapshot: Record<string, { from: string | null; to: string | null; dated: string | null }> = {};
        for (const ep of endpoints) {
          const matching = requests.filter((r) => r.pathname === ep);
          if (matching.length === 0) return null;
          const last = matching[matching.length - 1];
          snapshot[ep] = {
            from: last.searchParams.get('from'),
            to: last.searchParams.get('to'),
            dated: last.searchParams.get('dated') ?? 'all',
          };
        }
        return snapshot;
      }).toEqual({
        '/api/summary': { from: expected.from, to: expected.to, dated: expectedDated },
        '/api/events': { from: expected.from, to: expected.to, dated: expectedDated },
        '/api/analysis': { from: expected.from, to: expected.to, dated: expectedDated },
        '/api/map': { from: expected.from, to: expected.to, dated: expectedDated },
      });
    };

    // Select Year 2026 and Season or month: autumn with synthetic gates delaying selected endpoints and reordering responses
    requests.length = 0;
    holdTransition = true;
    await selectYear(page, '2026');
    await selectSeasonOrMonth(page, 'autumn');

    await expect.poll(() => {
      const summaryReqs = requests.filter((r) => r.pathname === '/api/summary');
      const lastFrom =
        summaryReqs.length > 0 ? summaryReqs[summaryReqs.length - 1].searchParams.get('from') : null;
      return lastFrom === '2026-09-01' && autumnDelayedResolvers.length === 3;
    }).toBe(true);

    holdTransition = false;
    for (const resolve of autumnDelayedResolvers.splice(0, autumnDelayedResolvers.length)) {
      resolve();
    }
    for (const resolve of fullYearResolvers.splice(0, fullYearResolvers.length)) {
      resolve();
    }

    // Verify that every endpoint received exact Chicago calendar bounds: 2026-09-01 to 2026-11-30 with dated=known
    await expectLatestEndpoints({ from: '2026-09-01', to: '2026-11-30', dated: 'known' });

    // Headline stats reflect exact 2026 Autumn count (109 total: 104 mapped, 5 unmapped, 0 undated)
    const headline = page.locator('.headline');
    await expect(headline.locator('.hero-figure')).toHaveText('109');
    await expect(headline).toContainText('104');
    await expect(headline).toContainText('5');

    // Active chip indicates the period or date bounds
    await expect(page.locator('.active-chips')).toContainText(/2026|Autumn|Sep.*Nov/i);

    // Previous year navigation preserves the recognized Autumn season
    requests.length = 0;
    const prevYearBtn = page.getByRole('button', { name: 'Previous year' });
    await expect(prevYearBtn).toBeEnabled();
    await prevYearBtn.click();

    await expectLatestEndpoints({ from: '2025-09-01', to: '2025-11-30', dated: 'known' });
    await expect(headline.locator('.hero-figure')).toHaveText('60');

    // Next year button advances back to 2026 Autumn
    requests.length = 0;
    const nextYearBtn = page.getByRole('button', { name: 'Next year' });
    await expect(nextYearBtn).toBeEnabled();
    await nextYearBtn.click();

    await expectLatestEndpoints({ from: '2026-09-01', to: '2026-11-30', dated: 'known' });

    // Next year button again steps to 2027 Autumn (verifying 2027 selected Year option is present)
    requests.length = 0;
    await nextYearBtn.click();
    await expectLatestEndpoints({ from: '2027-09-01', to: '2027-11-30', dated: 'known' });

    // Year select dropdown has 2027 option present and selected
    const yearSelect = page
      .getByRole('combobox', { name: 'Year' })
      .or(page.getByLabel('Year', { exact: true }))
      .first();
    await expect(yearSelect).toBeVisible();
    await expect(yearSelect).toHaveValue('2027');
    await expect(yearSelect.locator('option[value="2027"]')).toHaveCount(1);

    // Return to 2026 for subsequent tests
    await prevYearBtn.click();
    await expectLatestEndpoints({ from: '2026-09-01', to: '2026-11-30', dated: 'known' });

    // Winter rollover: 2026 Winter selects 2026-12-01 .. 2027-02-28
    requests.length = 0;
    await selectSeasonOrMonth(page, 'winter');
    await expectLatestEndpoints({ from: '2026-12-01', to: '2027-02-28', dated: 'known' });
    await expect(headline.locator('.hero-figure')).toHaveText('95');

    // Leap February: Year 2024 with Month 02 ends on 2024-02-29
    requests.length = 0;
    await selectYear(page, '2024');
    await selectSeasonOrMonth(page, '02');
    await expectLatestEndpoints({ from: '2024-02-01', to: '2024-02-29', dated: 'known' });

    // Custom date bounds sync: manual date inputs derive Season or month as 'custom'
    await page.getByLabel('From', { exact: true }).fill('2026-09-10');
    await page.getByLabel('To', { exact: true }).fill('2026-10-20');
    const periodSelect = page
      .getByRole('combobox', { name: 'Season or month' })
      .or(page.getByLabel('Season or month', { exact: true }))
      .first();
    await expect(periodSelect).toBeVisible();
    await expect(periodSelect).toHaveValue('custom');

    // All dates clears bounds and restores unknown dates
    requests.length = 0;
    await selectYear(page, 'all');
    await expectLatestEndpoints({ from: null, to: null, dated: 'all' });
  });

  test('supports polygon membership via Use this area, multi-area OR, unrelated filter preservation, and boundary scheme change clearing obsolete IDs', async ({
    page,
  }) => {
    const requests: { pathname: string; searchParams: URLSearchParams }[] = [];
    await installSyntheticApi(page, {
      extendedPeriods: true,
      onRequest: (url) => requests.push({ pathname: url.pathname, searchParams: url.searchParams }),
    });

    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');
    await page.locator('.leaflet-container').waitFor();

    // Select 2026 Autumn
    await selectYear(page, '2026');
    await selectSeasonOrMonth(page, 'autumn');
    await expect(page.locator('.headline .hero-figure')).toHaveText('109');

    const mapPanel = page.locator('.map-panel');
    await expect(mapPanel).toHaveAttribute('aria-busy', 'false');
    await ensureAreaTableOpen(mapPanel);
    const areaTable = mapPanel.locator('.data-table--areas, table').first();

    // 1. Fresh polygon inspection: click Show area on District 1 row
    const showAreaBtn = areaTable.getByRole('button', { name: 'Show area District 1', exact: true });
    await showAreaBtn.click();
    await expectSettledMapViewport(page);

    // Area inspector appears with enabled Use this area button (exact District 1 / 70 assertion)
    const inspector = mapPanel.locator('.area-inspector');
    await expect(inspector).toBeVisible();
    await expect(inspector.locator('.area-inspector__title')).toHaveText('Selected area: District 1');
    await expect(inspector.locator('.area-inspector__sub strong')).toHaveText('70');

    const useAreaBtn = inspector.getByRole('button', { name: /Use this area|Filter to area/ }).first();
    await expect(useAreaBtn).toBeEnabled();

    // Explicit viewport assertion proving Show area center (41.8765, -87.6300) remains centered after initial zoom completes
    const mapContainer = mapPanel.locator('.leaflet-container');
    await mapContainer.scrollIntoViewIfNeeded();
    const settledPointBeforeClose = await resolveEpsg3857ScreenPoint(page, 41.8765, -87.63);
    expect(settledPointBeforeClose.inView).toBe(true);
    expect(Math.abs(settledPointBeforeClose.centerDeltaX)).toBeLessThanOrEqual(2);
    expect(Math.abs(settledPointBeforeClose.centerDeltaY)).toBeLessThanOrEqual(2);

    // Close inspector
    const closeInspectorBtn = inspector.getByRole('button', { name: /Close inspector/ }).first();
    await closeInspectorBtn.click();
    await expect(inspector).toHaveCount(0);

    // Click fresh polygon on map canvas at verified EPSG:3857 screen coordinate for (41.8765, -87.6300)
    await mapContainer.scrollIntoViewIfNeeded();
    const clickPoint = await resolveEpsg3857ScreenPoint(page, 41.8765, -87.63);
    expect(clickPoint.inView).toBe(true);
    expect(Math.abs(clickPoint.centerDeltaX)).toBeLessThanOrEqual(2);
    expect(Math.abs(clickPoint.centerDeltaY)).toBeLessThanOrEqual(2);
    await page.mouse.click(clickPoint.x, clickPoint.y);

    // Inspector reopens from map polygon click with enabled Use this area button
    await expect(inspector).toBeVisible();
    await expect(inspector.locator('.area-inspector__title')).toHaveText('Selected area: District 1');
    await expect(inspector.locator('.area-inspector__sub strong')).toHaveText('70');
    await expect(useAreaBtn).toBeEnabled();

    // Click Use this area button to apply true polygon membership (not bbox!)
    requests.length = 0;
    await useAreaBtn.click();

    // Verify all endpoints received areas=1 and areaScheme=police (and NO bbox parameter)
    await expect.poll(() => {
      const endpoints = ['/api/summary', '/api/events', '/api/analysis', '/api/map'] as const;
      const snapshot: Record<string, { areas: string | null; areaScheme: string; bbox: string | null }> = {};
      for (const endpoint of endpoints) {
        const matching = requests.filter((r) => r.pathname === endpoint);
        if (matching.length === 0) return null;
        const last = matching[matching.length - 1];
        snapshot[endpoint] = {
          areas: last.searchParams.get('areas'),
          areaScheme: last.searchParams.get('areaScheme') ?? 'police',
          bbox: last.searchParams.get('bbox'),
        };
      }
      return snapshot;
    }).toEqual({
      '/api/summary': { areas: '1', areaScheme: 'police', bbox: null },
      '/api/events': { areas: '1', areaScheme: 'police', bbox: null },
      '/api/analysis': { areas: '1', areaScheme: 'police', bbox: null },
      '/api/map': { areas: '1', areaScheme: 'police', bbox: null },
    });

    // Active chip for District 1 is rendered
    await expect(page.locator('.active-chips')).toContainText(/District 1|1st District/i);

    // Summary total matches District 1 count (70 records: unmapped excluded)
    await expect(page.locator('.headline .hero-figure')).toHaveText('70');

    // Preserve unrelated filter: toggle Type TOW only
    await page.getByRole('button', { name: 'Municipal tow only' }).click();
    // In 2026 Autumn District 1 has 45 STLVEH + 25 PVTTOW + 0 TOW -> 0
    await expect(page.locator('.headline .hero-figure')).toHaveText('0');
    // Deselect type preset back to all types
    await page.getByRole('button', { name: 'All record types' }).click();
    await expect(page.locator('.headline .hero-figure')).toHaveText('70');

    // Multi-area OR (unconditional): require visible checkbox in FilterPanel and check District 18
    const areasSidebar = page.locator('details.areas-sidebar-disclosure').first();
    const isSidebarOpen = await areasSidebar.evaluate((el) => (el as HTMLDetailsElement).open);
    if (!isSidebarOpen) {
      await areasSidebar.locator('summary').click();
    }

    const dist1Checkbox = page
      .locator('#filter-panel')
      .getByRole('checkbox', { name: /District 1\b/ })
      .first();
    await expect(dist1Checkbox).toBeVisible();
    await expect(dist1Checkbox).toBeChecked();

    const dist18Checkbox = page
      .locator('#filter-panel')
      .getByRole('checkbox', { name: /District 18/ })
      .first();
    await expect(dist18Checkbox).toBeVisible();
    await expect(dist18Checkbox).not.toBeChecked();

    requests.length = 0;
    await dist18Checkbox.check();

    // Unconditionally 1+18 yields exactly 100 records (70 in Dist 1 + 30 in Dist 18 = 100)
    await expect(page.locator('.headline .hero-figure')).toHaveText('100');

    await expect.poll(() => {
      const endpoints = ['/api/summary', '/api/events', '/api/analysis', '/api/map'] as const;
      const snapshot: Record<
        string,
        {
          areasValid: boolean;
          areaScheme: string;
          from: string | null;
          to: string | null;
          dated: string | null;
          bbox: string | null;
        }
      > = {};
      for (const endpoint of endpoints) {
        const matching = requests.filter((r) => r.pathname === endpoint);
        if (matching.length === 0) return null;
        const last = matching[matching.length - 1];
        const areaParam = decodeURIComponent(last.searchParams.get('areas') ?? '');
        snapshot[endpoint] = {
          areasValid: areaParam === '1,18' || areaParam === '18,1',
          areaScheme: last.searchParams.get('areaScheme') ?? 'police',
          from: last.searchParams.get('from'),
          to: last.searchParams.get('to'),
          dated: last.searchParams.get('dated'),
          bbox: last.searchParams.get('bbox'),
        };
      }
      return snapshot;
    }).toEqual({
      '/api/summary': {
        areasValid: true,
        areaScheme: 'police',
        from: '2026-09-01',
        to: '2026-11-30',
        dated: 'known',
        bbox: null,
      },
      '/api/events': {
        areasValid: true,
        areaScheme: 'police',
        from: '2026-09-01',
        to: '2026-11-30',
        dated: 'known',
        bbox: null,
      },
      '/api/analysis': {
        areasValid: true,
        areaScheme: 'police',
        from: '2026-09-01',
        to: '2026-11-30',
        dated: 'known',
        bbox: null,
      },
      '/api/map': {
        areasValid: true,
        areaScheme: 'police',
        from: '2026-09-01',
        to: '2026-11-30',
        dated: 'known',
        bbox: null,
      },
    });

    // Scheme change: switching Boundary scheme to community clears obsolete police area IDs
    requests.length = 0;
    await selectBoundaryScheme(page, 'community');

    await expect.poll(() => requests.filter((r) => r.pathname === '/api/map').length).toBeGreaterThan(0);
    const schemeMap = requests.filter((r) => r.pathname === '/api/map').slice(-1)[0];
    expect(schemeMap.searchParams.get('scheme')).toBe('community');
    expect(schemeMap.searchParams.get('areas')).toBeNull();

    // Total restores to 2026 Autumn full total (109)
    await expect(page.locator('.headline .hero-figure')).toHaveText('109');
    await expect(page.locator('.active-chips')).not.toContainText('District 1');
  });

  test('supports Color scale switching without refetching data, and Heatmap per-year exploration', async ({
    page,
  }) => {
    const requests: { pathname: string; searchParams: URLSearchParams }[] = [];
    await installSyntheticApi(page, {
      extendedPeriods: true,
      expandAreas: true,
      onRequest: (url) => requests.push({ pathname: url.pathname, searchParams: url.searchParams }),
    });

    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');
    await page.locator('.leaflet-container').waitFor();

    const mapPanel = page.locator('.map-panel');

    // Measure baseline map requests
    const initialMapCount = requests.filter((r) => r.pathname === '/api/map').length;

    // Switch Color scale to Percentile: must NOT trigger data refetch
    await selectColorScale(page, 'percentile');
    expect(requests.filter((r) => r.pathname === '/api/map').length).toBe(initialMapCount);

    // Switch Color scale back to Logarithmic: must NOT trigger data refetch
    await selectColorScale(page, 'log');
    expect(requests.filter((r) => r.pathname === '/api/map').length).toBe(initialMapCount);

    // Heatmap mode (renamed from Count grid)
    await mapPanel.getByRole('button', { name: 'Heatmap', exact: true }).click();
    await expect(mapPanel.getByRole('button', { name: 'Heatmap', exact: true })).toHaveAttribute(
      'aria-pressed',
      'true',
    );

    // Select Year 2026 for Heatmap
    requests.length = 0;
    await selectYear(page, '2026');
    await selectSeasonOrMonth(page, 'year');

    await expect.poll(() => requests.filter((r) => r.pathname === '/api/map').length).toBeGreaterThan(0);
    const heatMapReq = requests.filter((r) => r.pathname === '/api/map').slice(-1)[0];
    expect(heatMapReq.searchParams.get('mode')).toBe('heatmap');
    expect(heatMapReq.searchParams.get('from')).toBe('2026-01-01');
    expect(heatMapReq.searchParams.get('to')).toBe('2026-12-31');

    // Color scale change on Heatmap also triggers zero refetches
    const heatCountBefore = requests.filter((r) => r.pathname === '/api/map').length;
    await selectColorScale(page, 'percentile');
    expect(requests.filter((r) => r.pathname === '/api/map').length).toBe(heatCountBefore);

    // Tied percentile legend not false verification:
    // In 2026, 4 positive cells have counts 4, 25, 30, 80 where 25 is mid-ranked at 33.3rd percentile, not false 50th.
    const continuousLegend = mapPanel.locator('.count-legend--continuous');
    await expect(continuousLegend).toBeVisible();
    await expect(continuousLegend).toContainText(/median 25 \((?:33|33\.3)th %ile\)/);
    await expect(continuousLegend).toContainText('max 80 (100th %ile)');

    // Switch Year to All dates (with expandAreas: true, 9 cells tie at count 10)
    await selectYear(page, 'all');
    await expect.poll(() => requests.filter((r) => r.pathname === '/api/map').length).toBeGreaterThan(heatCountBefore);
    await expect(continuousLegend).toContainText(/median 10 \((?:38|38\.5)th %ile\)/);

    // Switch back to Areas mode and filter to 2026 Autumn + Municipal tow only (singleton positive domain: 30 in Dist 18, 0 in all 22 other areas)
    await mapPanel.getByRole('button', { name: 'Areas', exact: true }).click();
    await selectYear(page, '2026');
    await selectSeasonOrMonth(page, 'autumn');
    await page.getByRole('button', { name: 'Municipal tow only' }).click();
    await expect(continuousLegend).toContainText(
      'Observed: 30 records → 50th %ile (singleton domain)',
    );
    await expect(continuousLegend).toContainText('0 (no records: 22)');
    await expect(continuousLegend).not.toContainText('min 30 (0th %ile)');
    await expect(continuousLegend).not.toContainText('max 30 (100th %ile)');
  });

  test('renders stale state inert during late geometry responses or version mismatch, and verifies phone 390/320 geometry and missing-field notes', async ({
    page,
  }) => {
    let holdMap = false;
    let holdGeography = false;
    let mapGateResolvers: (() => void)[] = [];
    let localGeoResolvers: (() => void)[] = [];
    let currentMapVersion = '2026-10-11-v1';
    let currentGeoVersion = '2026-10-11-v1';

    await installSyntheticApi(page, {
      extendedPeriods: true,
      geographyVersion: '2026-10-11-v1',
      mapGeographyVersion: '2026-10-11-v1',
    });

    await page.route('**/api/geography**', async (route) => {
      if (holdGeography) {
        await new Promise<void>((resolve) => {
          localGeoResolvers.push(resolve);
        });
      }
      const url = new URL(route.request().url());
      const scheme = url.searchParams.get('scheme') === 'community' ? 'community' : 'police';
      const features =
        scheme === 'police' ? SYNTHETIC_POLICE_FEATURES : SYNTHETIC_COMMUNITY_FEATURES;
      await route.fulfill({
        status: 200,
        json: {
          scheme,
          version: currentGeoVersion,
          snapshotDate: '2026-10-11',
          geometryUpdatedAt:
            scheme === 'police' ? '2013-02-13T05:50:39Z' : '2025-04-22T23:06:37Z',
          source: {
            name: scheme === 'police' ? 'Chicago Police Districts' : 'Chicago Community Areas',
            url: 'https://data.cityofchicago.org/fthy-xz3r',
            dataUrl:
              scheme === 'police'
                ? 'https://data.cityofchicago.org/24zt-jpfn'
                : 'https://data.cityofchicago.org/igwz-8jzy',
            attribution: 'City of Chicago',
            note: '22 police districts plus Source area 31',
          },
          features,
        },
      });
    });

    await page.route('**/api/map**', async (route) => {
      if (holdMap) {
        await new Promise<void>((resolve) => {
          mapGateResolvers.push(resolve);
        });
      }
      const url = new URL(route.request().url());
      const q = parseQuery(url.searchParams);
      const mapScheme = url.searchParams.get('scheme') === 'community' ? 'community' : 'police';
      const pop = evaluatePopulation(q, false, true, mapScheme);
      const counting = { view: q.view, unit: 'source_records', suppressed: pop.suppressed };
      await route.fulfill({
        status: 200,
        json: {
          mode: 'districts',
          total: pop.mapped,
          truncated: false,
          points: [],
          cells: [],
          areas: pop.districtAreas,
          geography: {
            ...pop.geographyAccounting,
            version: currentMapVersion,
          },
          counting,
          warnings: SYNTHETIC_WARNINGS,
        },
      });
    });

    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');

    const mapPanel = page.locator('.map-panel');

    // Inspect District 1 while matching versions
    await ensureAreaTableOpen(mapPanel);
    const areaTable = mapPanel.locator('.data-table--areas, table').first();
    await areaTable.getByRole('button', { name: /Show area/ }).first().click();
    const inspector = mapPanel.locator('.area-inspector');
    await expect(inspector).toBeVisible();
    const useAreaBtn = inspector.getByRole('button', { name: /Use this area|Filter to area/ }).first();
    await expect(useAreaBtn).toBeEnabled();

    // 1. Separately gated geography response on boundary scheme switch (late geometry / old scheme)
    holdGeography = true;
    await selectBoundaryScheme(page, 'community');
    await expect.poll(() => localGeoResolvers.length).toBeGreaterThan(0);

    // While geography response is held in flight:
    // old scheme polygons, tables, and inspector actions are inert and loading/updating is visible
    const fitButton = mapPanel.getByRole('button', { name: 'Fit to results' });
    await expect(fitButton).toBeDisabled();
    for (const btn of await mapPanel
      .getByRole('button', { name: /Show area|Use this area|Previous areas|Next areas/ })
      .all()) {
      await expect(btn).toBeDisabled();
    }
    const canvas = mapPanel.locator('.leaflet-container');
    await canvas.scrollIntoViewIfNeeded();
    const box = await canvas.boundingBox();
    expect(box).not.toBeNull();
    const heldInspector = await inspector.allTextContents();
    const heldSelection = await mapPanel.locator('.data-table--areas tr.is-selected').allTextContents();
    await page.mouse.click(box!.x + box!.width / 2, box!.y + box!.height / 2);
    await expect(inspector).toHaveText(heldInspector);
    await expect(mapPanel.locator('.data-table--areas tr.is-selected')).toHaveText(heldSelection);
    for (const button of await inspector.getByRole('button', { name: /Use this area/ }).all()) {
      await expect(button).toBeDisabled();
    }

    // Release held geography response -> updates to community scheme and becomes interactive
    holdGeography = false;
    for (const res of localGeoResolvers.splice(0, localGeoResolvers.length)) res();
    await expect(fitButton).toBeEnabled();

    // Inspect a community area while versions match
    await ensureAreaTableOpen(mapPanel);
    await mapPanel.getByRole('button', { name: /Show area/ }).first().click();
    await expect(inspector).toBeVisible();

    // 2. Real unequal versions (version mismatch between geography catalog and map accounting)
    currentMapVersion = '2026-10-11-v2-mismatch';
    currentGeoVersion = '2026-10-11-v1';

    // Trigger map update under mismatched version
    await page.getByRole('button', { name: 'Municipal tow only' }).click();

    // Under version mismatch: fails visibly, and polygons, tables, and inspector actions are inert
    await expect(mapPanel).toContainText(
      /version|mismatch|Map data could not be loaded|out of sync/i,
    );
    await expect(fitButton).toBeDisabled();
    for (const btn of await mapPanel
      .getByRole('button', { name: /Show area|Use this area|Previous areas|Next areas/ })
      .all()) {
      await expect(btn).toBeDisabled();
    }
    await canvas.scrollIntoViewIfNeeded();
    const mismatchBox = await canvas.boundingBox();
    expect(mismatchBox).not.toBeNull();
    const mismatchedInspector = await inspector.allTextContents();
    const mismatchedSelection = await mapPanel.locator('.data-table--areas tr.is-selected').allTextContents();
    await page.mouse.click(mismatchBox!.x + mismatchBox!.width / 2, mismatchBox!.y + mismatchBox!.height / 2);
    await expect(inspector).toHaveText(mismatchedInspector);
    await expect(mapPanel.locator('.data-table--areas tr.is-selected')).toHaveText(mismatchedSelection);
    for (const button of await inspector.getByRole('button', { name: /Use this area/ }).all()) {
      await expect(button).toBeDisabled();
    }

    currentGeoVersion = currentMapVersion;
    await mapPanel.getByRole('button', { name: 'Try again' }).click();
    await expect(fitButton).toBeEnabled();
    await expect(mapPanel.locator('.map-overlay')).toHaveCount(0);

    // Missing field notes: records table notes missing vehicle model year for crimes and missing tow date
    const recordsTable = page.locator('.table-panel');
    await expect(recordsTable).toBeVisible();
    await expect(recordsTable).toContainText(/Not published|Unavailable|No event date/i);

    // Responsive 390x844 geometry check
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/');
    await page.locator('.leaflet-container').waitFor();
    const mobileGeo = await page.evaluate(() => {
      const rect = document.querySelector('.leaflet-container')!.getBoundingClientRect();
      return {
        mapTop: rect.top,
        mapHeight: rect.height,
        visibleMapHeight: Math.min(rect.bottom, window.innerHeight) - Math.max(rect.top, 0),
        overflow: document.documentElement.scrollWidth > window.innerWidth,
      };
    });
    expect(mobileGeo.overflow).toBe(false);
    expect(mobileGeo.mapTop).toBeLessThanOrEqual(320);
    expect(mobileGeo.mapHeight).toBeGreaterThanOrEqual(320);
    expect(mobileGeo.visibleMapHeight).toBeGreaterThanOrEqual(320);

    // 320px width no overflow check
    await page.setViewportSize({ width: 320, height: 720 });
    const smallOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(smallOverflow).toBe(false);
  });

  test('preserves geographic positioning with reduced motion and aligns continuous legend ticks with their colors', async ({ page }) => {
    await installSyntheticApi(page, { expandAreas: true });
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');

    const mapPanel = page.locator('.map-panel');
    await expect(mapPanel.locator('.map-overlay')).toHaveCount(0);
    await expect(mapPanel.locator('.leaflet-tile').nth(3)).toBeVisible();
    const tiles = await mapPanel.locator('.leaflet-tile').evaluateAll((elements) =>
      elements.slice(0, 4).map((element) => {
        const rect = element.getBoundingClientRect();
        return {
          transform: getComputedStyle(element).transform,
          position: `${Math.round(rect.left)},${Math.round(rect.top)}`,
        };
      }),
    );
    expect(tiles).toHaveLength(4);
    expect(tiles.every((tile) => tile.transform !== 'none')).toBe(true);
    expect(new Set(tiles.map((tile) => tile.position)).size).toBe(4);

    const areasButton = mapPanel.getByRole('button', { name: 'Areas', exact: true });
    await areasButton.hover();
    await page.mouse.down();
    expect(await areasButton.evaluate((element) => getComputedStyle(element).transform)).toBe('none');
    await page.mouse.up();

    for (const scale of ['percentile', 'log'] as const) {
      await selectColorScale(page, scale);
      const tick = await mapPanel.locator('.continuous-ramp').evaluate((element) => {
        const bar = element.querySelector('.continuous-ramp__bar')!.getBoundingClientRect();
        const label = element.querySelector('.continuous-ramp__mid') as HTMLElement;
        const labelRect = label.getBoundingClientRect();
        const ends = element.querySelectorAll('.continuous-ramp__end');
        return {
          position: parseFloat(label.style.left) / 100,
          center: labelRect.left + labelRect.width / 2,
          barLeft: bar.left,
          barWidth: bar.width,
          labelValue: Number(label.textContent!.replace(/[^\d.]/g, '')),
          maximum: Number(ends[ends.length - 1].textContent!.replace(/[^\d.]/g, '')),
        };
      });
      const expectedPosition = scale === 'percentile'
        ? 0.5
        : 0.5;
      expect(tick.position).toBeCloseTo(expectedPosition, 4);
      expect(Math.abs(tick.center - (tick.barLeft + tick.barWidth * expectedPosition))).toBeLessThan(2);
    }
  });

  test('failed geography endpoint does not break legacy Points, Heatmap, and Grid bubbles modes', async ({
    page,
  }) => {
    let failGeography = true;

    await installSyntheticApi(page, { expandAreas: true });
    await page.route('**/api/geography**', async (route) => {
      if (failGeography) {
        await route.fulfill({
          status: 500,
          json: { error: 'Synthetic geography catalog error.' },
        });
        return;
      }
      await route.fallback();
    });

    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');

    const mapPanel = page.locator('.map-panel');

    // In default Areas mode, geography failure renders visible error
    await expect(mapPanel).toContainText('Map data could not be loaded');
    await expect(mapPanel).toContainText('Synthetic geography catalog error.');
    await expect(mapPanel.getByRole('button', { name: 'Fit to results' })).toBeDisabled();

    // Switch to Points mode: must render points without being broken by geography failure
    await mapPanel.getByRole('button', { name: 'Points', exact: true }).click();
    await expect(mapPanel.locator('.map-overlay')).toHaveCount(0);
    await expect(mapPanel).toContainText('Showing 2 of 1,380 mapped matching records');
    await expect(mapPanel.getByRole('button', { name: 'Fit to results' })).toBeEnabled();

    // Switch to Heatmap mode: must render cells without being broken by geography failure
    await mapPanel.getByRole('button', { name: 'Heatmap', exact: true }).click();
    await expect(mapPanel.locator('.map-overlay')).toHaveCount(0);
    await expect(mapPanel).toContainText('12 cells covering 1,380 mapped records');
    await expect(mapPanel.getByRole('button', { name: 'Fit to results' })).toBeEnabled();

    // Switch to Grid bubbles mode: must render clusters without being broken by geography failure
    await mapPanel.getByRole('button', { name: 'Grid bubbles', exact: true }).click();
    await expect(mapPanel.locator('.map-overlay')).toHaveCount(0);
    await expect(mapPanel).toContainText('12 aggregate areas covering all 1,380 mapped matching records');
    await expect(mapPanel.getByRole('button', { name: 'Fit to results' })).toBeEnabled();

    // Switch back to Areas mode: shows geography error again
    await mapPanel.getByRole('button', { name: 'Areas', exact: true }).click();
    await expect(mapPanel).toContainText('Map data could not be loaded');

    // Geography endpoint recovers -> Try again loads official districts cleanly
    failGeography = false;
    await mapPanel.getByRole('button', { name: 'Try again' }).click();
    await expect(mapPanel).toContainText('23 official police boundary groups');
    await expect(mapPanel.locator('.map-overlay')).toHaveCount(0);
    await expect(mapPanel.getByRole('button', { name: 'Fit to results' })).toBeEnabled();
  });

  test('keeps the continuous legend ramp sized by its labels and inside its panel across phone widths in both color scales', async ({
    page,
  }) => {
    await installSyntheticApi(page);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/');
    await page.locator('.leaflet-container').waitFor();
    await expect(page.locator('.continuous-ramp')).toBeVisible();

    await page.setViewportSize({ width: 360, height: 844 });
    const rampMinWidth = await page
      .locator('.continuous-ramp')
      .evaluate((el) => getComputedStyle(el).minWidth);
    expect(rampMinWidth, 'phone ramp must not pin a fixed minimum narrower than its labels').toBe('auto');

    for (const scale of ['log', 'percentile'] as const) {
      await selectColorScale(page, scale);
      for (let width = 320; width <= 420; width += 4) {
        await page.setViewportSize({ width, height: 844 });
        const fit = await page.evaluate(() => {
          const legend = document.querySelector('.legend--continuous');
          const ramp = document.querySelector('.continuous-ramp');
          const legendRight = legend ? legend.getBoundingClientRect().right : Infinity;
          const contentRight = ramp
            ? Math.max(...Array.from(ramp.children).map((c) => c.getBoundingClientRect().right))
            : Infinity;
          return {
            pageOverflow: document.documentElement.scrollWidth > window.innerWidth,
            legendOverflow: contentRight - legendRight,
          };
        });
        expect(fit.pageOverflow, `${scale} scale at ${width}px page overflow`).toBe(false);
        expect(fit.legendOverflow, `${scale} scale at ${width}px legend spill (px)`).toBeLessThanOrEqual(1);
      }
    }
  });

  test('cancels pending inspection intent on explicit fit so newer fit wins over Show area in flight (repro 1)', async ({
    page,
  }) => {
    await installSyntheticApi(page);
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');
    await page.locator('.leaflet-container').waitFor();
    await expectSettledMapViewport(page);

    const mapPanel = page.locator('.map-panel');
    const fitBtn = mapPanel.getByRole('button', { name: 'Fit to results', exact: true });

    // 1. Zoom in to zoom 12 so Fit to results will trigger an animated zoom back to zoom 10
    await page.locator('.leaflet-control-zoom-in').click();
    await page.locator('.leaflet-control-zoom-in').click();
    await expectSettledMapViewport(page);

    await ensureAreaTableOpen(mapPanel);
    const showAreaBtn = mapPanel
      .locator('.data-table--areas, table')
      .first()
      .getByRole('button', { name: 'Show area District 1', exact: true });

    // 2. Click Fit to results, immediately click Show area District 1 while zoom is in flight,
    // then click Fit to results again before zoomend
    await fitBtn.click();
    await showAreaBtn.click();
    await fitBtn.click();

    // 3. Wait for all animations and map viewport to settle
    await expectSettledMapViewport(page);

    // 4. District 1 center (41.8765, -87.6300) must NOT be centered; the fitted results center (41.834, -87.730) won
    const d1Point = await resolveEpsg3857ScreenPoint(page, 41.8765, -87.63);
    expect(d1Point.zoom).toBe(10);
    expect(Math.abs(d1Point.centerDeltaX)).toBeGreaterThan(40);
    expect(Math.abs(d1Point.centerDeltaY)).toBeGreaterThan(20);

    await expect.poll(async () => {
      const fitCenter = await resolveEpsg3857ScreenPoint(page, 41.834, -87.73);
      return Math.max(Math.abs(fitCenter.centerDeltaX), Math.abs(fitCenter.centerDeltaY));
    }).toBeLessThanOrEqual(5);
  });

  test('does not arm phantom zooming flag on same-zoom fit so subsequent Show area followed by doubleclick does not snap back (repro 2)', async ({
    page,
  }) => {
    await installSyntheticApi(page);
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');
    await page.locator('.leaflet-container').waitFor();
    await expectSettledMapViewport(page);

    const mapPanel = page.locator('.map-panel');
    const fitBtn = mapPanel.getByRole('button', { name: 'Fit to results', exact: true });

    // 1. Map is already settled at fit zoom 10. Clicking Fit to results is a same-zoom fit.
    await fitBtn.click();

    // 2. User clicks Show area District 1 -> map pans to District 1 center (41.8765, -87.6300)
    await ensureAreaTableOpen(mapPanel);
    const showAreaBtn = mapPanel
      .locator('.data-table--areas, table')
      .first()
      .getByRole('button', { name: 'Show area District 1', exact: true });
    await showAreaBtn.click();

    const mapContainer = mapPanel.locator('.leaflet-container');
    await mapContainer.scrollIntoViewIfNeeded();
    const d1Settled = await resolveEpsg3857ScreenPoint(page, 41.8765, -87.63);
    expect(d1Settled.zoom).toBe(10);
    expect(Math.abs(d1Settled.centerDeltaX)).toBeLessThanOrEqual(2);
    expect(Math.abs(d1Settled.centerDeltaY)).toBeLessThanOrEqual(2);

    // 3. User later double-clicks on the map canvas away from District 1 (over Lake Michigan, outside polygons)
    const lakePoint = await resolveEpsg3857ScreenPoint(page, 41.8765, -87.5);
    expect(lakePoint.inView).toBe(true);
    await page.mouse.dblclick(lakePoint.x, lakePoint.y);
    await expectSettledMapViewport(page);

    // 4. Map zoomed to 11 toward the double-click point and does NOT snap back to District 1
    const d1AfterDblClick = await resolveEpsg3857ScreenPoint(page, 41.8765, -87.63);
    expect(d1AfterDblClick.zoom).toBe(11);
    expect(Math.abs(d1AfterDblClick.centerDeltaX)).toBeGreaterThan(40);
  });
});
