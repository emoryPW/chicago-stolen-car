import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';

// 1x1 transparent PNG so Leaflet tile requests stay local and deterministic.
const TRANSPARENT_PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  'base64',
);

const SYNTHETIC_WARNINGS = [
  'SYNTHETIC WARNING 1: Counts are source records, not unique incidents or vehicles.',
  'SYNTHETIC WARNING 2: Official crime reports have no freshness window, so a stale count of zero does not mean this copy is current.',
];

const SYNTHETIC_META = {
  total: 1420,
  dateRange: { from: '2023-11-01', to: '2024-02-20' },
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
      loadedDateRange: { from: '2023-11-01', to: '2024-02-15' },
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
      loadedDateRange: { from: '2023-11-01', to: '2024-01-17' },
      undated: 19,
      mapped: 592,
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

async function installSyntheticApi(page: Page) {
  await page.route('https://tile.openstreetmap.org/**', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'image/png',
      body: TRANSPARENT_PNG,
    });
  });

  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url());
    const view = url.searchParams.get('view') === 'records' ? 'records' : 'analytics';
    const typesParam = url.searchParams.get('types');
    const emptyTypes = typesParam === '';
    const q = url.searchParams.get('q') ?? '';

    if (url.pathname === '/api/meta') {
      await route.fulfill({ status: 200, json: SYNTHETIC_META });
      return;
    }

    if (url.pathname === '/api/summary') {
      const total = emptyTypes ? 0 : q ? 5 : view === 'records' ? 1434 : 1420;
      const mapped = emptyTypes ? 0 : q ? 4 : view === 'records' ? 1392 : 1380;
      const unmapped = total - mapped;
      await route.fulfill({
        status: 200,
        json: {
          total,
          mapped,
          unmapped,
          undated: emptyTypes ? 0 : 19,
          byType: [
            { code: 'TOW', count: 320 },
            { code: 'STLVEH', count: 800 },
            { code: 'PVTTOW', count: 290 },
            { code: 'REPOSS', count: 8 },
            { code: 'ZZSYNTH', count: 2 },
          ],
          monthly: emptyTypes
            ? []
            : [
                { month: '2023-11', count: 310 },
                { month: '2023-12', count: 420 },
                { month: '2024-01', count: 671 },
                { month: '2024-02', count: 0 },
              ],
          dateRange: emptyTypes
            ? { from: null, to: null }
            : { from: '2023-11-01', to: '2024-01-17' },
          counting: {
            view,
            unit: 'source_records',
            suppressed: view === 'analytics' ? 14 : 0,
          },
          warnings: SYNTHETIC_WARNINGS,
        },
      });
      return;
    }

    if (url.pathname === '/api/events') {
      const events = emptyTypes
        ? []
        : Array.from({ length: 25 }, (_, i) => ({
            id: `synth-evt-${i + 1}`,
            recordType: i % 2 === 0 ? 'TOW' : 'STLVEH',
            occurredAt: i === 24 ? null : `2024-01-${String(17 - (i % 15)).padStart(2, '0')}T10:00:00`,
            block: `00${(i % 9) + 1}XX W SYNTHETIC AVE`,
            latitude: i === 3 ? null : 41.88 + (i % 5) * 0.002,
            longitude: i === 3 ? null : -87.63 - (i % 5) * 0.002,
            locationMethod: i === 3 ? 'unmapped' : i % 2 === 0 ? 'block-centroid' : 'source',
            source: i % 2 === 0 ? 'cpd-find-my-car' : 'chicago-crimes',
            description: 'SYNTHETIC TEST RECORD',
            make: null,
            year: 2020,
            lastSeenAt: i % 2 === 0 ? '2026-09-27T07:50:00Z' : null,
            freshness: i % 2 === 0 ? 'stale' : 'not_applicable',
            overlap: view === 'records' && i === 1 ? 'matched_crime_case' : 'none',
          }));
      await route.fulfill({
        status: 200,
        json: {
          total: emptyTypes ? 0 : 1420,
          limit: Number(url.searchParams.get('limit') ?? 25),
          offset: Number(url.searchParams.get('offset') ?? 0),
          events,
          counting: {
            view,
            unit: 'source_records',
            suppressed: view === 'analytics' ? 14 : 0,
          },
          warnings: SYNTHETIC_WARNINGS,
        },
      });
      return;
    }

    if (url.pathname === '/api/map') {
      const mode = url.searchParams.get('mode') === 'heatmap' ? 'heatmap' : 'points';
      if (mode === 'heatmap') {
        await route.fulfill({
          status: 200,
          json: {
            mode: 'heatmap',
            total: emptyTypes ? 0 : 1380,
            truncated: false,
            points: [],
            cells: emptyTypes
              ? []
              : [
                  { latitude: 41.88, longitude: -87.63, count: 42 },
                  { latitude: 41.885, longitude: -87.635, count: 18 },
                ],
            cellSize: Number(url.searchParams.get('cell') ?? 0.005),
            counting: { view, unit: 'source_records', suppressed: view === 'analytics' ? 14 : 0 },
            warnings: SYNTHETIC_WARNINGS,
          },
        });
        return;
      }
      await route.fulfill({
        status: 200,
        json: {
          mode: 'points',
          total: emptyTypes ? 0 : 1380,
          truncated: false,
          points: emptyTypes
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
                  occurredAt: '2024-01-16T09:00:00',
                  source: 'chicago-crimes',
                  locationMethod: 'source',
                  freshness: 'not_applicable',
                  overlap: 'none',
                },
              ],
          cells: [],
          counting: { view, unit: 'source_records', suppressed: view === 'analytics' ? 14 : 0 },
          warnings: SYNTHETIC_WARNINGS,
        },
      });
    }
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

  test('renders compact selection summary, whole-database coverage details, verbatim warnings, and collapsed methodology', async ({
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
    await expect(headline).toContainText('Nov 1, 2023 – Jan 17, 2024');
    await expect(headline).toContainText('source records');

    const coverage = page.locator('.coverage-strip');
    await expect(coverage).toContainText('Whole-database coverage');
    await expect(coverage).toContainText('This database does not contain a complete historical tow archive.');

    // Expand source-specific breakdown
    await coverage.locator('summary').click();
    await expect(coverage).toContainText('Loaded through Feb 15, 2024');
    await expect(coverage).toContainText('12 unmapped of 800 in analytics');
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

  test('uses one filter form, desktop aside vs mobile modal dialog, focus trap, restore, and breakpoint cleanup', async ({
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
      activeInside: document.getElementById('filter-panel')?.contains(document.activeElement) ?? false,
      bodyOverflow: document.body.style.overflow,
    }));
    expect(modalState.activeInside).toBe(true);
    expect(modalState.bodyOverflow).toBe('hidden');

    // Shift+Tab from the first focusable element wraps inside the dialog
    await page.locator('.sidebar__head button').first().focus();
    await page.keyboard.press('Shift+Tab');
    const wrappedInside = await page.evaluate(
      () => document.getElementById('filter-panel')?.contains(document.activeElement) ?? false,
    );
    expect(wrappedInside).toBe(true);

    // Escape closes dialog, restores body overflow, and restores focus to trigger
    await page.keyboard.press('Escape');
    await expect(dialog).not.toHaveAttribute('open', '');
    await expect(trigger).toBeFocused();
    const restoredOverflow = await page.evaluate(() => document.body.style.overflow);
    expect(restoredOverflow).toBe('');

    // Reopen on mobile, then cross breakpoint to desktop -> cleans up modal and renders aside
    await trigger.click();
    await expect(dialog).toHaveAttribute('open', '');
    await page.setViewportSize({ width: 1280, height: 900 });
    await expect(page.locator('aside#filter-panel')).toBeVisible();
    await expect(page.locator('dialog#filter-panel')).toHaveCount(0);
    await expect(page.locator('form.filter-form')).toHaveCount(1);
    const desktopOverflow = await page.evaluate(() => document.body.style.overflow);
    expect(desktopOverflow).toBe('');

    // Filter interactions: switch to All source rows and debounced block search
    await page.getByRole('button', { name: 'All source rows' }).click();
    await expect(page.locator('.headline')).toContainText('All source rows view');

    const searchInput = page.getByLabel('Search normalised occurrence block text');
    await searchInput.fill('001XX W SYNTHETIC');
    await expect(page.locator('.headline .hero-figure')).toHaveText('5');
  });

  test('provides a single keyboard entry for the monthly chart and bounded accessible records region', async ({
    page,
  }) => {
    await installSyntheticApi(page);
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/');
    await page.locator('svg.chart-svg').waitFor();

    // Only one tab stop in the chart SVG, none on individual columns
    await expect(page.locator('svg.chart-svg[tabindex="0"]')).toHaveCount(1);
    await expect(page.locator('svg.chart-svg g[tabindex="0"]')).toHaveCount(0);

    const chartSvg = page.locator('svg.chart-svg');
    const readout = page.locator('.chart-readout');

    // Pointer hover updates readout with aria-live="off"
    await page.locator('.chart-column').first().hover();
    await expect(readout).toContainText('310 records · Nov 2023');
    await expect(readout).toHaveAttribute('aria-live', 'off');

    // Keyboard navigation sets aria-live="polite" and steps through months
    await chartSvg.focus();
    await page.keyboard.press('Home');
    await expect(readout).toContainText('310 records · Nov 2023');
    await expect(readout).toHaveAttribute('aria-live', 'polite');

    await page.keyboard.press('ArrowRight');
    await expect(readout).toContainText('420 records · Dec 2023');

    await page.keyboard.press('End');
    await expect(readout).toContainText('Not collected · Feb 2024');

    // Table alternative preserves Not collected semantics
    await page.getByRole('button', { name: 'Table' }).click();
    await expect(page.locator('.chart-panel table')).toContainText('Not collected');

    // Bounded accessible records region
    const recordsRegion = page.locator('.table-scroll--records');
    await expect(recordsRegion).toHaveAttribute('role', 'region');
    await expect(recordsRegion).toHaveAttribute('tabindex', '0');
  });
});
