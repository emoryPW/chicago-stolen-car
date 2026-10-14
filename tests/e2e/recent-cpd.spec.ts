import { readFileSync } from 'node:fs';
import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';
import type { GeographyResponse } from '../../shared/api';

const TODAY = '2026-10-14';
const FIXED_TIME = new Date('2026-10-14T18:00:00Z');
const CPD = 'cpd-find-my-car';
const CRIMES = 'chicago-crimes';
const SOURCES = [CPD, CRIMES];
const TRANSPARENT_PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  'base64',
);
const GEOGRAPHY = Object.fromEntries(
  ['police', 'community'].map((scheme) => [
    scheme,
    JSON.parse(readFileSync(new URL(`../../shared/geography/${scheme}.json`, import.meta.url), 'utf8')),
  ]),
) as Record<'police' | 'community', GeographyResponse>;

interface SyntheticRow {
  id: string;
  source: string;
  recordType: string;
  date: string | null;
  mapped: boolean;
}

interface FixtureState {
  extra: number;
  lagged: boolean;
  requests: URL[];
  failSelected: boolean;
  holdSummaryFrom: string | null;
  releaseHeld: (() => void)[];
  finishedHeld: number;
}

function syntheticRows(state: FixtureState): SyntheticRow[] {
  return [
    { id: 'synthetic-cpd-a', source: CPD, recordType: 'TOW', date: state.lagged ? '2026-09-30' : TODAY, mapped: true },
    { id: 'synthetic-cpd-b', source: CPD, recordType: 'PVTTOW', date: state.lagged ? '2026-09-25' : '2026-10-10', mapped: true },
    { id: 'synthetic-cpd-c', source: CPD, recordType: 'TOW', date: state.lagged ? '2026-09-29' : '2026-10-13', mapped: false },
    { id: 'synthetic-cpd-d', source: CPD, recordType: 'PVTTOW', date: '2026-09-20', mapped: true },
    { id: 'synthetic-cpd-e', source: CPD, recordType: 'TOW', date: '2026-08-20', mapped: true },
    { id: 'synthetic-cpd-undated', source: CPD, recordType: 'TOW', date: null, mapped: false },
    { id: 'synthetic-crime', source: CRIMES, recordType: 'STLVEH', date: '2026-10-12', mapped: true },
    ...Array.from({ length: state.extra }, (_, index) => ({
      id: `synthetic-new-${index}`, source: CPD, recordType: 'TOW', date: TODAY, mapped: true,
    })),
  ];
}

function dateRange(rows: SyntheticRow[]) {
  const dates = rows.flatMap((row) => row.date ? [row.date] : []).sort();
  return { from: dates[0] ?? null, to: dates.at(-1) ?? null };
}

function counts(rows: SyntheticRow[], key: (row: SyntheticRow) => string) {
  const result = new Map<string, number>();
  for (const row of rows) result.set(key(row), (result.get(key(row)) ?? 0) + 1);
  return [...result].map(([key, count]) => ({ key, count }));
}

function matches(row: SyntheticRow, query: URLSearchParams, omit?: string) {
  for (const [dimension, value] of [
    ['types', row.recordType], ['sources', row.source],
    ['locations', row.mapped ? (row.source === CPD ? 'block-centroid' : 'source') : 'unmapped'],
  ]) {
    if (dimension !== omit && query.has(dimension) && !query.get(dimension)!.split(',').includes(value)) return false;
  }
  if (query.get('source') && query.get('source') !== row.source) return false;
  if (query.get('from') && (!row.date || row.date < query.get('from')!)) return false;
  if (query.get('to') && (!row.date || row.date > query.get('to')!)) return false;
  if (query.get('dated') === 'known' && !row.date) return false;
  if (query.get('dated') === 'unknown' && row.date) return false;
  if (query.has('weekdays')) {
    const weekday = row.date ? new Date(`${row.date}T12:00:00Z`).getUTCDay() || 7 : null;
    if (weekday === null || !query.get('weekdays')!.split(',').includes(String(weekday))) return false;
  }
  if (query.has('areas')) {
    const id = query.get('areaScheme') === 'community' ? '32' : '1';
    if (!row.mapped || !query.get('areas')!.split(',').includes(id)) return false;
  }
  if (query.get('q') && !'001XX W SYNTHETIC AVE'.includes(query.get('q')!.toUpperCase())) return false;
  if (query.has('bbox')) {
    const [west, south, east, north] = query.get('bbox')!.split(',').map(Number);
    if (!row.mapped || -87.63 < west || -87.63 > east || 41.88 < south || 41.88 > north) return false;
  }
  return true;
}

async function installSyntheticRecentApi(page: Page, lagged = false) {
  const state: FixtureState = {
    extra: 0, lagged, requests: [], failSelected: false,
    holdSummaryFrom: null, releaseHeld: [], finishedHeld: 0,
  };
  await page.route('https://tile.openstreetmap.org/**', (route) => route.fulfill({
    status: 200, contentType: 'image/png', body: TRANSPARENT_PNG,
  }));
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url());
    state.requests.push(url);
    const held = url.pathname === '/api/summary' && state.holdSummaryFrom !== null &&
      url.searchParams.get('from') === state.holdSummaryFrom;
    if (held) await new Promise<void>((resolve) => state.releaseHeld.push(resolve));
    if (state.failSelected && selectedPaths.includes(url.pathname)) {
      await route.fulfill({ status: 503, json: { error: 'SYNTHETIC local polling failure' } });
      return;
    }
    const all = syntheticRows(state);
    const query = url.searchParams;
    const selected = all.filter((row) => matches(row, query));
    const mapped = selected.filter((row) => row.mapped);
    const undated = selected.filter((row) => row.date === null).length;
    const counting = { view: query.get('view') ?? 'analytics', unit: 'source_records', suppressed: 0 };
    const warnings = ['SYNTHETIC: retained CPD coverage is partial; counts are source records, not current vehicle locations.'];
    const sourceCounts = (rows: SyntheticRow[]) => SOURCES.map((source) => ({ source, count: rows.filter((row) => row.source === source).length }));
    const monthCounts = counts(selected.filter((row) => row.date !== null), (row) => row.date!.slice(0, 7))
      .sort((left, right) => left.key.localeCompare(right.key));
    const common = {
      total: selected.length, mapped: mapped.length, unmapped: selected.length - mapped.length,
      undated, dateRange: dateRange(selected), counting, warnings,
    };
    let body: object;
    if (url.pathname === '/api/meta') {
      body = {
        total: all.length, dateRange: dateRange(all), lastUpdated: '2026-10-14T20:00:00Z', counting,
        types: ['TOW', 'PVTTOW', 'STLVEH'].map((code) => ({
          code, label: code, description: 'SYNTHETIC TEST TYPE', confidence: 'confirmed',
          count: all.filter((row) => row.recordType === code).length,
        })),
        sources: SOURCES.map((id) => {
          const rows = all.filter((row) => row.source === id);
          return {
            id, name: id === CPD ? 'Synthetic Find My Car' : 'Synthetic Chicago crime reports',
            url: 'https://example.invalid/synthetic-source', status: id === CPD ? 'partial' : 'ready',
            count: rows.length, analyticsCount: rows.length, loadedDateRange: dateRange(rows),
            lastUpdated: '2026-10-14T20:00:00Z', lastCompletedAt: '2026-09-24T14:50:00Z',
            undated: rows.filter((row) => !row.date).length, mapped: rows.filter((row) => row.mapped).length,
            unmapped: rows.filter((row) => !row.mapped).length, coverage: 'SYNTHETIC PARTIAL COVERAGE',
            freshnessTtlSeconds: id === CPD ? 172800 : null, staleCount: 0,
            latestRun: null, coverageRun: null, lastCompletedRun: null,
            backfill: { inProgress: false, order: null, frontierDate: null, stage: null, coveredTypes: [] },
          };
        }), warnings,
      };
    } else if (url.pathname === '/api/geography') {
      const scheme = query.get('scheme') === 'community' ? 'community' : 'police';
      body = GEOGRAPHY[scheme];
    } else if (url.pathname === '/api/summary') {
      body = {
        ...common,
        byType: counts(all.filter((row) => matches(row, query, 'types')), (row) => row.recordType).map(({ key, count }) => ({ code: key, count })),
        bySource: counts(all.filter((row) => matches(row, query, 'sources')), (row) => row.source).map(({ key, count }) => ({ id: key, count })),
        monthly: monthCounts.map(({ key, count }) => ({ month: key, count })),
      };
    } else if (url.pathname === '/api/analysis') {
      body = {
        ...common, scope: 'selected_records', dated: selected.length - undated,
        composition: counts(selected, (row) => `${row.source}|${row.recordType}`).map(({ key, count }) => {
          const [source, recordType] = key.split('|');
          return { source, recordType, count };
        }),
        mapping: SOURCES.flatMap((source) => ['source', 'block-centroid', 'unmapped'].map((method) => ({
          source, locationMethod: method,
          count: selected.filter((row) => row.source === source && (row.mapped ? (source === CPD ? 'block-centroid' : 'source') : 'unmapped') === method).length,
        }))),
        monthly: {
          from: monthCounts[0]?.key ?? null, to: monthCounts.at(-1)?.key ?? null, capMonths: 600,
          included: selected.length - undated, excludedUndated: undated, excludedOutsideRange: 0,
          buckets: monthCounts.map(({ key }) => ({ month: key, counts: sourceCounts(selected.filter((row) => row.date?.startsWith(key))) })),
        },
        weekday: {
          included: selected.length - undated, excludedUndated: undated,
          buckets: Array.from({ length: 7 }, (_, index) => ({
            weekday: index + 1,
            counts: sourceCounts(selected.filter((row) => row.date && (new Date(`${row.date}T12:00:00Z`).getUTCDay() || 7) === index + 1)),
          })),
        },
      };
    } else if (url.pathname === '/api/events') {
      const limit = Number(query.get('limit') ?? 25);
      const offset = Number(query.get('offset') ?? 0);
      body = {
        total: selected.length, limit, offset, counting, warnings,
        events: [...selected].sort((a, b) => (b.date ?? '').localeCompare(a.date ?? '')).slice(offset, offset + limit).map((row) => ({
          id: row.id, source: row.source, recordType: row.recordType, occurredAt: row.date ? `${row.date}T12:00:00` : null,
          block: '001XX W SYNTHETIC AVE', latitude: row.mapped ? 41.88 : null, longitude: row.mapped ? -87.63 : null,
          locationMethod: row.mapped ? (row.source === CPD ? 'block-centroid' : 'source') : 'unmapped',
          description: 'SYNTHETIC TEST RECORD', make: null, year: null,
          lastSeenAt: row.source === CPD ? '2026-10-14T20:00:00Z' : null,
          freshness: row.source === CPD ? 'recent_observation' : 'not_applicable', overlap: 'none',
        })),
      };
    } else if (url.pathname === '/api/map') {
      const mode = query.get('mode') ?? 'points';
      body = { mode, total: mapped.length, truncated: false, points: [], cells: [], counting, warnings };
      if (mode === 'districts') {
        const scheme = query.get('scheme') === 'community' ? 'community' : 'police';
        const id = scheme === 'police' ? '1' : '32';
        body = {
          ...body, areas: GEOGRAPHY[scheme].features.map((feature) => {
            const rows = feature.id === id ? mapped : [];
            return {
              id: feature.id, name: feature.name, count: rows.length,
              byType: counts(rows, (row) => row.recordType).map(({ key, count }) => ({ code: key, count })),
              bySource: counts(rows, (row) => row.source).map(({ key, count }) => ({ id: key, count })),
            };
          }),
          geography: { scheme, version: GEOGRAPHY[scheme].version, assigned: mapped.length, outside: 0, unmapped: selected.length - mapped.length },
        };
      } else if (mode === 'heatmap') {
        const cellSize = Number(query.get('cell') ?? 0.005);
        body = {
          ...body, cellSize,
          cells: mapped.length ? [{ latitude: (Math.floor(41.88 / cellSize) + 0.5) * cellSize, longitude: (Math.floor(-87.63 / cellSize) + 0.5) * cellSize, count: mapped.length }] : [],
        };
      }
    } else {
      await route.fulfill({ status: 404, json: { error: 'SYNTHETIC unexpected endpoint' } });
      return;
    }
    try {
      await route.fulfill({ status: 200, json: body });
    } finally {
      if (held) state.finishedHeld++;
    }
  });
  return state;
}

const selectedPaths = ['/api/summary', '/api/analysis', '/api/events', '/api/map'];

async function expectSelectedWindow(state: FixtureState, after: number, from: string, to: string, source = CPD) {
  await expect.poll(() => selectedPaths.filter((path) => state.requests.slice(after).some((url) =>
    url.pathname === path && url.searchParams.get('from') === from && url.searchParams.get('to') === to && url.searchParams.get('sources') === source,
  ))).toEqual(selectedPaths);
}

async function openRecent(page: Page, days: 7 | 30 | 60, total: number) {
  await page.getByRole('combobox', { name: 'Season or month', exact: true }).selectOption(`recent-${days}`);
  await expect(page.locator('.hero-figure')).toHaveText(String(total));
  await expect(page.getByRole('region', { name: 'Recent CPD coverage' })).toBeVisible();
}

test('recent CPD windows select all endpoints consistently and work by grid and both official zones', async ({ page }) => {
  await page.clock.install({ time: FIXED_TIME });
  const state = await installSyntheticRecentApi(page);
  const upstreamRequests: string[] = [];
  page.on('request', (request) => {
    if (new URL(request.url()).hostname.endsWith('chicagopolice.org')) upstreamRequests.push(request.url());
  });
  await page.goto('/');
  await expect(page.locator('.hero-figure')).toHaveText('7');
  for (const [days, from, total] of [[7, '2026-10-08', 3], [30, '2026-09-15', 4], [60, '2026-08-16', 5]] as const) {
    const after = state.requests.length;
    await openRecent(page, days, total);
    await expectSelectedWindow(state, after, from, TODAY);
    const notice = page.getByRole('region', { name: 'Recent CPD coverage' });
    await expect(notice).toContainText(from);
    await expect(notice).toContainText(TODAY);
    expect(state.requests.slice(after).filter((url) => selectedPaths.includes(url.pathname)).every((url) =>
      url.searchParams.get('sources') === CPD && url.searchParams.get('dated') === 'known',
    )).toBe(true);
  }
  const modes = page.getByRole('group', { name: 'Map mode', exact: true });
  await modes.getByRole('button', { name: 'Heatmap', exact: true }).click();
  await expect.poll(() => state.requests.at(-1)?.pathname === '/api/map' && state.requests.at(-1)?.searchParams.get('mode')).toBe('heatmap');
  await expect(page.locator('.hero-figure')).toHaveText('5');
  await modes.getByRole('button', { name: 'Areas', exact: true }).click();
  await page.getByRole('combobox', { name: 'Boundary scheme', exact: true }).selectOption('community');
  await expect.poll(() => state.requests.some((url) => url.pathname === '/api/map' && url.searchParams.get('scheme') === 'community' && url.searchParams.get('from') === '2026-08-16')).toBe(true);
  await expect(page.locator('.hero-figure')).toHaveText('5');
  expect(upstreamRequests).toEqual([]);
});

test('recent presets preserve record types and a manual year stops midnight rolling', async ({ page }) => {
  await page.clock.install({ time: new Date('2026-10-15T04:59:30Z') });
  const state = await installSyntheticRecentApi(page);
  await page.goto('/');
  await expect(page.locator('.hero-figure')).toHaveText('7');
  await page.getByRole('button', { name: 'Municipal tow only', exact: true }).click();
  await openRecent(page, 7, 2);
  await expect.poll(() => state.requests.some((url) => url.pathname === '/api/summary' && url.searchParams.get('types') === 'TOW' && url.searchParams.get('sources') === CPD && url.searchParams.get('from') === '2026-10-08')).toBe(true);
  await page.getByRole('combobox', { name: 'Year', exact: true }).selectOption('2025');
  await expect(page.getByRole('region', { name: 'Recent CPD coverage' })).toHaveCount(0);
  const after = state.requests.length;
  await page.clock.fastForward(120_000);
  await expect(page.getByRole('combobox', { name: 'Year', exact: true })).toHaveValue('2025');
  expect(state.requests.slice(after).filter((url) => selectedPaths.includes(url.pathname)).every((url) => url.searchParams.get('from') === '2025-01-01')).toBe(true);
});

test('rolling bounds advance at Chicago midnight but never reassert CPD after a source override', async ({ page }) => {
  await page.clock.install({ time: new Date('2026-10-15T04:59:30Z') });
  const state = await installSyntheticRecentApi(page);
  await page.goto('/');
  await expect(page.locator('.hero-figure')).toHaveText('7');
  await openRecent(page, 7, 3);
  let after = state.requests.length;
  await page.clock.fastForward(120_000);
  await expectSelectedWindow(state, after, '2026-10-09', '2026-10-15');
  await page.getByRole('button', { name: 'Crime reports', exact: true }).click();
  await expect(page.getByRole('region', { name: 'Recent CPD coverage' })).toHaveCount(0);
  await expect.poll(() => state.requests.some((url) => url.pathname === '/api/summary' && url.searchParams.get('sources') === CRIMES && url.searchParams.get('from') === '2026-10-09')).toBe(true);
  after = state.requests.length;
  await page.clock.fastForward(86_400_000);
  expect(state.requests.slice(after).filter((url) => selectedPaths.includes(url.pathname)).every((url) => url.searchParams.get('sources') === CRIMES && url.searchParams.get('from') === '2026-10-09' && url.searchParams.get('to') === '2026-10-15')).toBe(true);
});

test('visible recent views poll local data without resetting selection or camera and pause when hidden', async ({ page }) => {
  await page.clock.install({ time: FIXED_TIME });
  const state = await installSyntheticRecentApi(page);
  await page.goto('/');
  await expect(page.locator('.hero-figure')).toHaveText('7');
  await openRecent(page, 30, 4);
  await page.getByRole('group', { name: 'Map mode', exact: true }).getByRole('button', { name: 'Heatmap', exact: true }).click();
  await expect(page.locator('.map-panel')).toHaveAttribute('aria-busy', 'false');
  await expect(page.locator('.map-canvas')).not.toHaveClass(/leaflet-zoom-anim/);
  await page.locator('.map-canvas').focus();
  await page.keyboard.press('ArrowRight');
  await page.clock.fastForward(1_000);
  const camera = await page.locator('.leaflet-map-pane').getAttribute('style');
  const geographyRequests = state.requests.filter((url) => url.pathname === '/api/geography').length;
  const after = state.requests.length;
  state.extra = 1;
  await page.clock.fastForward(300_001);
  await expect(page.locator('.hero-figure')).toHaveText('5');
  await expectSelectedWindow(state, after, '2026-09-15', TODAY);
  await expect(page.getByRole('combobox', { name: 'Season or month', exact: true })).toHaveValue('recent-30');
  expect(await page.locator('.leaflet-map-pane').getAttribute('style')).toBe(camera);
  expect(state.requests.filter((url) => url.pathname === '/api/geography')).toHaveLength(geographyRequests);
  await page.evaluate(() => {
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'hidden' });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await expect(page.locator('.map-panel')).toHaveAttribute('aria-busy', 'false');
  const hiddenAfter = state.requests.length;
  await page.clock.fastForward(300_001);
  expect(state.requests).toHaveLength(hiddenAfter);
  await page.evaluate(() => {
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'visible' });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await expectSelectedWindow(state, hiddenAfter, '2026-09-15', TODAY);
});

test('a lagged empty seven-day window stays anchored to today and explains partial coverage on a phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.clock.install({ time: FIXED_TIME });
  const state = await installSyntheticRecentApi(page, true);
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/');
  await expect(page.locator('.hero-figure')).toHaveText('7');
  const after = state.requests.length;
  await openRecent(page, 7, 0);
  await expectSelectedWindow(state, after, '2026-10-08', TODAY);
  const notice = page.getByRole('region', { name: 'Recent CPD coverage' });
  await expect(notice).toContainText('2026-09-30');
  await expect(notice).toContainText(/partial|incomplete/i);
  await expect(notice).toContainText(/not evidence|does not mean|does not prove/i);
  for (const theme of ['Dark', 'Light']) {
    await page.getByRole('button', { name: `${theme} theme`, exact: true }).click();
    const contrast = await page.locator('.pill--count').evaluate((badge) => {
      const style = getComputedStyle(badge);
      const luminance = (color: string) => {
        const channels = color.match(/[\d.]+/g)!.slice(0, 3).map((value) => {
          const channel = Number(value) / 255;
          return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
        });
        return channels[0] * 0.2126 + channels[1] * 0.7152 + channels[2] * 0.0722;
      };
      const foreground = luminance(style.color);
      const background = luminance(style.backgroundColor);
      return (Math.max(foreground, background) + 0.05) / (Math.min(foreground, background) + 0.05);
    });
    expect(contrast, `${theme} active-filter count text`).toBeGreaterThanOrEqual(4.5);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);
  expect(errors).toEqual([]);
  await page.screenshot({ path: test.info().outputPath('synthetic-recent-cpd-mobile.png'), fullPage: true });
});

test('failed local polls never become zero and in-flight replies cannot overwrite a manual range', async ({ page }) => {
  await page.clock.install({ time: FIXED_TIME });
  const state = await installSyntheticRecentApi(page);
  await page.goto('/');
  await expect(page.locator('.hero-figure')).toHaveText('7');
  await openRecent(page, 30, 4);
  state.failSelected = true;
  await page.clock.fastForward(300_001);
  await expect(page.locator('.headline')).toContainText('Summary could not be loaded');
  await expect(page.locator('.hero-figure')).toHaveCount(0);
  await expect(page.getByRole('region', { name: 'Recent CPD coverage' }))
    .not.toContainText('0 held Find My Car records match');
  await expect(page.getByRole('combobox', { name: 'Season or month', exact: true })).toHaveValue('recent-30');
  state.failSelected = false;
  await page.clock.fastForward(300_001);
  await expect(page.locator('.hero-figure')).toHaveText('4');
  await expect(page.locator('.map-panel')).toHaveAttribute('aria-busy', 'false');
  state.holdSummaryFrom = '2026-09-15';
  try {
    await page.clock.fastForward(300_001);
    await expect.poll(() => state.releaseHeld.length).toBe(1);
    await expect(page.locator('.map-panel')).toHaveAttribute('aria-busy', 'false');
    const heldAfter = state.requests.length;
    await page.clock.fastForward(300_001);
    expect(state.requests).toHaveLength(heldAfter);
    await page.getByRole('combobox', { name: 'Year', exact: true }).selectOption('2025');
    await expect(page.locator('.hero-figure')).toHaveText('0');
    await expect(page.getByRole('region', { name: 'Recent CPD coverage' })).toHaveCount(0);
    state.holdSummaryFrom = null;
    state.releaseHeld.splice(0).forEach((resolve) => resolve());
    await expect.poll(() => state.finishedHeld).toBe(1);
    await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
    await expect(page.getByRole('combobox', { name: 'Year', exact: true })).toHaveValue('2025');
    await expect(page.locator('.hero-figure')).toHaveText('0');
  } finally {
    state.holdSummaryFrom = null;
    state.releaseHeld.splice(0).forEach((resolve) => resolve());
  }
});
