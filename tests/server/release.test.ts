import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { build as viteBuild } from 'vite';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { isClientAvailable, loadConfig, preflightProduction, projectRoot } from '../../server/config';
import {
  CPD_SOURCE,
  CRIME_SOURCE,
  createTestDb,
  getJson,
  insertEvent,
  startServer,
  testConfig,
  type RunningServer,
} from './helpers';

interface RawHttpResponse {
  status: number;
  headers: http.IncomingHttpHeaders;
  body: string;
}

function rawRequest(
  server: RunningServer,
  targetPath: string,
  options: { method?: string; headers?: Record<string, string> } = {},
): Promise<RawHttpResponse> {
  const parsed = new URL(server.url);
  return new Promise((resolve, reject) => {
    const req = http.request(
      {
        host: parsed.hostname,
        port: parsed.port,
        path: targetPath,
        method: options.method ?? 'GET',
        headers: options.headers ?? {},
      },
      (res) => {
        let body = '';
        res.setEncoding('utf8');
        res.on('data', (chunk) => {
          body += chunk;
        });
        res.on('end', () => {
          resolve({
            status: res.statusCode ?? 0,
            headers: res.headers,
            body,
          });
        });
      },
    );
    req.on('error', reject);
    req.end();
  });
}

describe('2026-10-11 release: bbox and weekdays filters', () => {
  let handle: ReturnType<typeof createTestDb>;
  let server: RunningServer;

  beforeAll(async () => {
    handle = createTestDb();
    // Record 1: 2026-01-05 is Monday (weekday 1).
    // Coords: 41.88, -87.63. Mapped (source).
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey: 'RELEASE-CRIME-1',
      recordType: 'STLVEH',
      occurredAt: '2026-01-05T10:00:00',
      block: '010XX N ALPHA AVE',
      latitude: 41.88,
      longitude: -87.63,
      locationMethod: 'source',
      caseKey: 'MATCH-CASE-1',
    });

    // Record 2: 2026-01-07 is Wednesday (weekday 3).
    // Coords: 41.90, -87.65. Mapped (source).
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey: 'RELEASE-CRIME-2',
      recordType: 'STLVEH',
      occurredAt: '2026-01-07T12:00:00',
      block: '020XX N BETA AVE',
      latitude: 41.9,
      longitude: -87.65,
      locationMethod: 'source',
    });

    // Record 3: 2026-01-11 is Sunday (weekday 7).
    // Coords: 41.85, -87.60. Mapped (block-centroid).
    insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: 'RELEASE-CPD-TOW-1',
      recordType: 'TOW',
      occurredAt: '2026-01-11',
      block: '030XX S GAMMA ST',
      latitude: 41.85,
      longitude: -87.6,
      locationMethod: 'block-centroid',
    });

    // Record 4: 2024-02-29 is Thursday (weekday 4, leap day).
    // Unmapped: latitude null.
    insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: 'RELEASE-CPD-PVT-1',
      recordType: 'PVTTOW',
      occurredAt: '2024-02-29',
      block: '040XX W DELTA RD',
      locationMethod: 'unmapped',
    });

    // Record 5: Undated record (occurredAt null).
    // Coords: 41.88, -87.63.
    insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: 'RELEASE-CPD-UNDATED-1',
      recordType: 'TOW',
      block: '010XX N ALPHA AVE',
      latitude: 41.88,
      longitude: -87.63,
      locationMethod: 'block-centroid',
    });

    // Record 6: CPD STLVEH matched to Record 1 (suppressed in analytics view).
    // Coords: 41.88, -87.63. Date: 2026-01-05 (Monday = 1).
    insertEvent(handle.db, {
      sourceId: CPD_SOURCE,
      rowKey: 'RELEASE-CPD-STL-MATCHED',
      recordType: 'STLVEH',
      occurredAt: '2026-01-05',
      block: '010XX N ALPHA AVE',
      latitude: 41.88,
      longitude: -87.63,
      locationMethod: 'block-centroid',
      caseKey: 'MATCH-CASE-1',
    });

    server = await startServer(handle.db, testConfig(handle.file));
  });

  afterAll(async () => {
    await server.close();
    handle.cleanup();
  });

  describe('bbox filtering', () => {
    it('applies inclusive coordinate boundaries and excludes unmapped records', async () => {
      // Bbox encompassing records 1, 5 (and suppressed 6 in records view).
      // Exact bounds: west -87.64, south 41.87, east -87.62, north 41.89.
      const res = await getJson(server, '/api/summary?bbox=-87.64,41.87,-87.62,41.89');
      expect(res.status).toBe(200);
      expect(res.body.total).toBe(2); // Record 1 and Record 5
      expect(res.body.mapped).toBe(2);
      expect(res.body.unmapped).toBe(0);
      expect(res.body.counting.suppressed).toBe(1);

      // In records view, Record 6 is also retained.
      const recordsRes = await getJson(
        server,
        '/api/summary?bbox=-87.64,41.87,-87.62,41.89&view=records',
      );
      expect(recordsRes.body.total).toBe(3);
      expect(recordsRes.body.counting.suppressed).toBe(0);
    });

    it('handles exact boundary matches inclusively', async () => {
      // Record 1 is at latitude 41.88, longitude -87.63.
      // Set north = 41.88 and east = -87.63 exactly:
      const res = await getJson(server, '/api/summary?bbox=-87.70,41.80,-87.63,41.88');
      expect(res.status).toBe(200);
      expect(res.body.total).toBe(2); // Records 1 and 5 lie on border
    });

    it('excludes records lying outside the bounding box', async () => {
      // Box outside Chicago coordinates:
      const res = await getJson(server, '/api/summary?bbox=-88.5,41.0,-88.0,41.5');
      expect(res.status).toBe(200);
      expect(res.body.total).toBe(0);
      expect(res.body.mapped).toBe(0);
    });

    it('filters consistently across events, map and analysis', async () => {
      const bboxQuery = 'bbox=-87.70,41.80,-87.60,41.95';
      const summary = (await getJson(server, `/api/summary?${bboxQuery}`)).body;
      const events = (await getJson(server, `/api/events?${bboxQuery}&limit=50`)).body;
      const mapPoints = (await getJson(server, `/api/map?${bboxQuery}`)).body;
      const mapClusters = (await getJson(server, `/api/map?${bboxQuery}&mode=clusters`)).body;
      const analysis = (await getJson(server, `/api/analysis?${bboxQuery}`)).body;

      expect(summary.total).toBe(4); // Records 1, 2, 3, 5 (Record 4 is unmapped)
      expect(events.total).toBe(summary.total);
      expect(events.events).toHaveLength(summary.total);
      expect(mapPoints.total).toBe(summary.mapped);
      expect(mapClusters.total).toBe(summary.mapped);
      expect(analysis.total).toBe(summary.total);
      expect(analysis.mapped).toBe(summary.mapped);
      expect(analysis.unmapped).toBe(0);
    });

    it('rejects malformed, empty, zero-area and inverted bounding boxes with 400', async () => {
      const bad = [
        '/api/summary?bbox=',
        '/api/summary?bbox=1,2,3',
        '/api/summary?bbox=1,2,3,4,5',
        '/api/summary?bbox=west,south,east,north',
        '/api/summary?bbox=0,10,0,20', // west == east
        '/api/summary?bbox=10,10,5,20', // west > east
        '/api/summary?bbox=0,20,10,20', // south == north
        '/api/summary?bbox=0,20,10,10', // south > north
        '/api/summary?bbox=-181,0,0,10',
        '/api/summary?bbox=0,-91,10,0',
        '/api/summary?bbox=0,0,181,10',
        '/api/summary?bbox=0,0,10,91',
        '/api/summary?bbox=170,0,-170,10', // antimeridian crossing
        '/api/summary?bbox=10,20,30,40&bbox=10,20,30,40', // repeated parameter
      ];
      for (const url of bad) {
        const res = await getJson(server, url);
        expect(res.status, url).toBe(400);
        expect(res.body.error).toMatch(/bbox/i);
      }
    });
  });

  describe('weekdays filtering', () => {
    it('filters by single and multiple calendar weekdays (1=Mon..7=Sun)', async () => {
      // Monday = 1 (Record 1).
      const mon = await getJson(server, '/api/summary?weekdays=1');
      expect(mon.status).toBe(200);
      expect(mon.body.total).toBe(1);

      // Wednesday = 3 (Record 2).
      const wed = await getJson(server, '/api/summary?weekdays=3');
      expect(wed.status).toBe(200);
      expect(wed.body.total).toBe(1);

      // Sunday = 7 (Record 3).
      const sun = await getJson(server, '/api/summary?weekdays=7');
      expect(sun.status).toBe(200);
      expect(sun.body.total).toBe(1);

      // Thursday = 4 (Record 4, leap day 2024-02-29).
      const thu = await getJson(server, '/api/summary?weekdays=4');
      expect(thu.status).toBe(200);
      expect(thu.body.total).toBe(1);

      // Multiple weekdays: Mon + Wed + Sun = 1,3,7 (records 1, 2, 3).
      const multi = await getJson(server, '/api/summary?weekdays=1,3,7');
      expect(multi.status).toBe(200);
      expect(multi.body.total).toBe(3);

      // Deduplication and unordered input:
      const dup = await getJson(server, '/api/summary?weekdays=7,1,3,1,7');
      expect(dup.status).toBe(200);
      expect(dup.body.total).toBe(3);
    });

    it('treats empty weekdays= as explicit none resulting in zero records', async () => {
      const summary = await getJson(server, '/api/summary?weekdays=');
      expect(summary.status).toBe(200);
      expect(summary.body.total).toBe(0);
      expect(summary.body.mapped).toBe(0);

      const events = await getJson(server, '/api/events?weekdays=');
      expect(events.status).toBe(200);
      expect(events.body.total).toBe(0);
      expect(events.body.events).toHaveLength(0);

      const analysis = await getJson(server, '/api/analysis?weekdays=');
      expect(analysis.status).toBe(200);
      expect(analysis.body.total).toBe(0);
      expect(analysis.body.monthly.buckets).toHaveLength(0);
    });

    it('allows weekdays= (empty) combined with dated=unknown as valid zero', async () => {
      const res = await getJson(server, '/api/summary?weekdays=&dated=unknown');
      expect(res.status).toBe(200);
      expect(res.body.total).toBe(0);
      expect(res.body.undated).toBe(0);
    });

    it('rejects nonempty weekdays combined with dated=unknown with 400', async () => {
      const res1 = await getJson(server, '/api/summary?weekdays=1&dated=unknown');
      expect(res1.status).toBe(400);
      expect(res1.body.error).toMatch(/weekdays/i);

      const res2 = await getJson(server, '/api/analysis?weekdays=1,2&dated=unknown');
      expect(res2.status).toBe(400);
      expect(res2.body.error).toMatch(/weekdays/i);
    });

    it('excludes undated records when nonempty weekdays is selected', async () => {
      // Record 5 is undated. Any nonempty weekday selection excludes it.
      const allDays = await getJson(server, '/api/summary?weekdays=1,2,3,4,5,6,7');
      expect(allDays.status).toBe(200);
      // All dated records: 1 (Mon), 2 (Wed), 3 (Sun), 4 (Thu) = 4 dated records.
      expect(allDays.body.total).toBe(4);
      expect(allDays.body.undated).toBe(0);
    });

    it('rejects invalid, out-of-range, non-integer or repeated weekdays parameters', async () => {
      const bad = [
        '/api/summary?weekdays=0',
        '/api/summary?weekdays=8',
        '/api/summary?weekdays=-1',
        '/api/summary?weekdays=1.5',
        '/api/summary?weekdays=Mon',
        '/api/summary?weekdays=1,',
        '/api/summary?weekdays=,1',
        '/api/summary?weekdays=1,,2',
        '/api/summary?weekdays=1,2,3,4,5,6,7,8',
        '/api/summary?weekdays=1&weekdays=2',
      ];
      for (const url of bad) {
        const res = await getJson(server, url);
        expect(res.status, url).toBe(400);
        expect(res.body.error).toMatch(/weekdays/i);
      }
    });

    it('preserves marginal facets under weekdays filter', async () => {
      // Weekdays=1 (Monday, Record 1 STLVEH).
      // byType facet should still report counts for other types on Monday.
      const res = await getJson(server, '/api/summary?weekdays=1');
      expect(res.status).toBe(200);
      expect(res.body.total).toBe(1);
      const stlveh = res.body.byType.find((t: any) => t.code === 'STLVEH');
      expect(stlveh.count).toBe(1);
    });
  });

  describe('combined bbox and weekdays', () => {
    it('combines bbox and weekdays filters conjunctively', async () => {
      // Box covers Records 1 (41.88, -87.63) and 2 (41.90, -87.65), excluding Record 3 (41.85, -87.60).
      // Record 1 is Mon (weekday 1), Record 2 is Wed (weekday 3).
      const both = await getJson(
        server,
        '/api/summary?bbox=-87.70,41.86,-87.62,41.95&weekdays=1',
      );
      expect(both.status).toBe(200);
      expect(both.body.total).toBe(1); // Only Record 1 matches both
      expect(both.body.mapped).toBe(1);

      const wedOnly = await getJson(
        server,
        '/api/summary?bbox=-87.70,41.86,-87.62,41.95&weekdays=3',
      );
      expect(wedOnly.status).toBe(200);
      expect(wedOnly.body.total).toBe(1); // Only Record 2 matches both

      const noneMatch = await getJson(
        server,
        '/api/summary?bbox=-87.70,41.86,-87.62,41.95&weekdays=7',
      );
      expect(noneMatch.status).toBe(200);
      expect(noneMatch.body.total).toBe(0);
    });
  });
});

describe('2026-10-11 release: /api/ready, headers, 404 policy and preflight', () => {
  let tmpDir: string;
  let testDist: string;
  let badStaticRoot: string;
  let builtJsAsset: string;
  let builtCssAsset: string;
  let handle: ReturnType<typeof createTestDb>;
  let server: RunningServer;
  let badServer: RunningServer;

  const PRIVATE_SENTINEL = 'SYNTHETIC_PRIVATE_SENTINEL_NEVER_SERVE_998877';

  beforeAll(async () => {
    tmpDir = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'cva-ready-test-')));
    const viteSrc = path.join(tmpDir, 'vite-src');
    testDist = path.join(viteSrc, 'dist');
    fs.mkdirSync(path.join(viteSrc, 'public'), { recursive: true });
    fs.mkdirSync(path.join(viteSrc, 'src'), { recursive: true });
    fs.writeFileSync(
      path.join(viteSrc, 'index.html'),
      '<!doctype html><html><head><link rel="icon" type="image/svg+xml" href="/favicon.svg" /><link rel="stylesheet" href="/src/style.css" /></head><body><div id="root">UI</div><script type="module" src="/src/main.js"></script></body></html>',
    );
    fs.writeFileSync(
      path.join(viteSrc, 'public', 'favicon.svg'),
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="5"/></svg>',
    );
    fs.writeFileSync(
      path.join(viteSrc, 'src', 'main.js'),
      'console.log("synthetic-client-loaded");',
    );
    fs.writeFileSync(
      path.join(viteSrc, 'src', 'style.css'),
      'body { margin: 0; background: #fff; }',
    );

    await viteBuild({
      configFile: false,
      envFile: false,
      root: viteSrc,
      publicDir: path.join(viteSrc, 'public'),
      logLevel: 'silent',
      build: {
        outDir: 'dist',
        emptyOutDir: true,
      },
    });

    const assetEntries = fs.readdirSync(path.join(testDist, 'assets'));
    builtJsAsset = assetEntries.find((f) => f.endsWith('.js'))!;
    builtCssAsset = assetEntries.find((f) => f.endsWith('.css'))!;

    fs.writeFileSync(
      path.join(testDist, 'assets', 'index-abcdef12.js'),
      'console.log("fingerprinted");',
    );
    fs.writeFileSync(
      path.join(testDist, 'assets', 'space asset-123456.js'),
      'console.log("space-asset");',
    );

    badStaticRoot = path.join(tmpDir, 'bad-static-root');
    fs.cpSync(testDist, badStaticRoot, { recursive: true });

    const sentinels: [string, string][] = [
      ['.env', `SECRET_KEY=${PRIVATE_SENTINEL}`],
      ['.git/config', `[core]\nsentinel = ${PRIVATE_SENTINEL}`],
      ['.dockerignore', PRIVATE_SENTINEL],
      ['package.json', `{"name":"synthetic-private-package","sentinel":"${PRIVATE_SENTINEL}"}`],
      ['package-lock.json', `{"name":"synthetic-lock","sentinel":"${PRIVATE_SENTINEL}"}`],
      ['tsconfig.json', `{"compilerOptions":{},"sentinel":"${PRIVATE_SENTINEL}"}`],
      ['vite.config.ts', `// ${PRIVATE_SENTINEL}`],
      ['compose.yaml', `services:\n  app:\n    sentinel: ${PRIVATE_SENTINEL}`],
      ['Dockerfile', `FROM scratch\nLABEL sentinel="${PRIVATE_SENTINEL}"`],
      ['README.md', `# Private Readme ${PRIVATE_SENTINEL}`],
      ['CLAUDE.md', `# Instructions ${PRIVATE_SENTINEL}`],
      ['server/config.ts', `export const secret = "${PRIVATE_SENTINEL}";`],
      ['server/app.ts', `// ${PRIVATE_SENTINEL}`],
      ['shared/schema.sql', `-- ${PRIVATE_SENTINEL}`],
      ['src/App.tsx', `// ${PRIVATE_SENTINEL}`],
      ['docs/PLAN.md', `# Plan ${PRIVATE_SENTINEL}`],
      ['scripts/smoke-release.mjs', `// ${PRIVATE_SENTINEL}`],
      ['deploy/nginx.conf', `# ${PRIVATE_SENTINEL}`],
      ['data/vehicles.sqlite', `SQLite format 3\0${PRIVATE_SENTINEL}`],
      ['ingestion/cli.py', `# ${PRIVATE_SENTINEL}`],
      ['tests/server/release.test.ts', `// ${PRIVATE_SENTINEL}`],
      ['node_modules/pkg/index.js', `// ${PRIVATE_SENTINEL}`],
      ['public/favicon.svg', `<svg><!-- ${PRIVATE_SENTINEL} --></svg>`],
      ['dist/index.html', `<!-- ${PRIVATE_SENTINEL} -->`],
      ['artifacts/report.md', `# Artifact ${PRIVATE_SENTINEL}`],
      ['assets/.hidden.js', `// ${PRIVATE_SENTINEL}`],
    ];

    for (const [relPath, content] of sentinels) {
      const fullPath = path.join(badStaticRoot, relPath);
      fs.mkdirSync(path.dirname(fullPath), { recursive: true });
      fs.writeFileSync(fullPath, content);
    }

    handle = createTestDb();
    insertEvent(handle.db, {
      sourceId: CRIME_SOURCE,
      rowKey: 'READY-EV-1',
      recordType: 'STLVEH',
      occurredAt: '2026-01-01T00:00:00',
    });

    server = await startServer(
      handle.db,
      testConfig(handle.file, { distPath: testDist, requireData: true }),
    );

    badServer = await startServer(
      handle.db,
      testConfig(handle.file, { distPath: badStaticRoot, requireData: true }),
    );
  });

  afterAll(async () => {
    await server.close();
    await badServer.close();
    handle.cleanup();
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  it('returns 200 and all-true booleans on /api/ready when ready', async () => {
    const res = await getJson(server, '/api/ready');
    expect(res.status).toBe(200);
    expect(res.body).toEqual({
      ok: true,
      checks: {
        database: true,
        schema: true,
        client: true,
        data: true,
      },
    });
  });

  it('returns 503 on /api/ready when built client is missing', async () => {
    const missingDistServer = await startServer(
      handle.db,
      testConfig(handle.file, {
        distPath: path.join(tmpDir, 'nonexistent-dist'),
        requireData: true,
      }),
    );
    try {
      const res = await getJson(missingDistServer, '/api/ready');
      expect(res.status).toBe(503);
      expect(res.body.ok).toBe(false);
      expect(res.body.checks.client).toBe(false);
      expect(res.body.checks.database).toBe(true);
      expect(res.body.checks.schema).toBe(true);
      expect(res.body.checks.data).toBe(true);
    } finally {
      await missingDistServer.close();
    }
  });

  it('returns 503 on /api/ready when requireData=true on empty database', async () => {
    const emptyDb = createTestDb();
    const emptyServer = await startServer(
      emptyDb.db,
      testConfig(emptyDb.file, { distPath: testDist, requireData: true }),
    );
    try {
      const res = await getJson(emptyServer, '/api/ready');
      expect(res.status).toBe(503);
      expect(res.body.ok).toBe(false);
      expect(res.body.checks.data).toBe(false);
      expect(res.body.checks.client).toBe(true);
      expect(res.body.checks.database).toBe(true);
      expect(res.body.checks.schema).toBe(true);
    } finally {
      await emptyServer.close();
      emptyDb.cleanup();
    }
  });

  it('supports normal empty development database when requireData=false', async () => {
    const emptyDb = createTestDb();
    const devServer = await startServer(
      emptyDb.db,
      testConfig(emptyDb.file, { distPath: testDist, requireData: false }),
    );
    try {
      const res = await getJson(devServer, '/api/ready');
      expect(res.status).toBe(200);
      expect(res.body.ok).toBe(true);
      expect(res.body.checks).toEqual({
        database: true,
        schema: true,
        client: true,
        data: true,
      });
    } finally {
      await devServer.close();
      emptyDb.cleanup();
    }
  });

  it('sets security headers and exact CSP on all responses', async () => {
    const raw = await fetch(`${server.url}/api/ready`);
    expect(raw.headers.get('x-content-type-options')).toBe('nosniff');
    expect(raw.headers.get('x-frame-options')).toBe('DENY');
    expect(raw.headers.get('referrer-policy')).toBe('strict-origin-when-cross-origin');

    const csp = raw.headers.get('content-security-policy') ?? '';
    expect(csp).toContain("'self'");
    expect(csp).toContain("'sha256-rs+++hLvipMu7nOm81P28dogBjtGvQUsEtealVIspYQ='");
    expect(csp).toContain("'unsafe-inline'");
    expect(csp).toContain('tile.openstreetmap.org');
  });

  it('sets Cache-Control: no-store on all API endpoints', async () => {
    for (const ep of ['/api/health', '/api/ready', '/api/summary', '/api/events']) {
      const raw = await fetch(`${server.url}${ep}`);
      expect(raw.headers.get('cache-control'), ep).toBe('no-store');
    }
  });

  it('sets immutable caching on existing fingerprinted assets and revalidating cache on HTML', async () => {
    const assetRes = await fetch(`${server.url}/assets/index-abcdef12.js`);
    expect(assetRes.status).toBe(200);
    expect(assetRes.headers.get('cache-control')).toBe(
      'public, max-age=31536000, immutable',
    );

    const spaRes = await fetch(`${server.url}/records`);
    expect(spaRes.status).toBe(200);
    expect(spaRes.headers.get('cache-control')).toBe('no-cache');
  });

  it('serves built static assets and index with encoded paths, separators, dots, and spaces, preserving cache headers', async () => {
    // 1. Genuine Vite-emitted asset
    const directJs = await rawRequest(badServer, `/assets/${builtJsAsset}`);
    expect(directJs.status).toBe(200);
    expect(directJs.headers['cache-control']).toBe('public, max-age=31536000, immutable');
    expect(directJs.body).toContain('synthetic-client-loaded');

    // HEAD request on built asset returns empty body and identical status/cache-control
    const headJs = await rawRequest(badServer, `/assets/${builtJsAsset}`, { method: 'HEAD' });
    expect(headJs.status).toBe(200);
    expect(headJs.headers['cache-control']).toBe('public, max-age=31536000, immutable');
    expect(headJs.body).toBe('');

    // Encoded 'assets' segment
    const encodedDirJs = await rawRequest(badServer, `/%61ssets/${builtJsAsset}`);
    expect(encodedDirJs.status).toBe(200);
    expect(encodedDirJs.headers['cache-control']).toBe('public, max-age=31536000, immutable');

    // Encoded separator %2f
    const encodedSlashJs = await rawRequest(badServer, `/assets%2f${builtJsAsset}`);
    expect(encodedSlashJs.status).toBe(200);
    expect(encodedSlashJs.headers['cache-control']).toBe('public, max-age=31536000, immutable');

    // Encoded dot %2e in asset filename
    const encodedDotJs = await rawRequest(
      badServer,
      `/assets/${builtJsAsset.replace('.js', '%2ejs')}`,
    );
    expect(encodedDotJs.status).toBe(200);
    expect(encodedDotJs.headers['cache-control']).toBe('public, max-age=31536000, immutable');

    // Repeated separators
    const repeatedSlashJs = await rawRequest(badServer, `//assets//${builtJsAsset}`);
    expect(repeatedSlashJs.status).toBe(200);
    expect(repeatedSlashJs.headers['cache-control']).toBe('public, max-age=31536000, immutable');

    // Built CSS asset
    const cssRes = await rawRequest(badServer, `/assets/${builtCssAsset}`);
    expect(cssRes.status).toBe(200);
    expect(cssRes.headers['cache-control']).toBe('public, max-age=31536000, immutable');

    // Existing asset with space
    const spaceRes = await rawRequest(badServer, '/assets/space%20asset-123456.js');
    expect(spaceRes.status).toBe(200);
    expect(spaceRes.headers['cache-control']).toBe('public, max-age=31536000, immutable');
    expect(spaceRes.body).toBe('console.log("space-asset");');

    const spaceHead = await rawRequest(badServer, '/assets/space%20asset-123456.js', {
      method: 'HEAD',
    });
    expect(spaceHead.status).toBe(200);
    expect(spaceHead.body).toBe('');

    // Favicon (direct, encoded letter, encoded dot)
    const favDirect = await rawRequest(badServer, '/favicon.svg');
    expect(favDirect.status).toBe(200);
    expect(favDirect.headers['cache-control']).toBe('no-cache');
    expect(favDirect.body).toContain('<svg');

    const favHead = await rawRequest(badServer, '/favicon.svg', { method: 'HEAD' });
    expect(favHead.status).toBe(200);
    expect(favHead.headers['cache-control']).toBe('no-cache');
    expect(favHead.body).toBe('');

    const favEncoded = await rawRequest(badServer, '/%66avicon.svg');
    expect(favEncoded.status).toBe(200);
    expect(favEncoded.headers['cache-control']).toBe('no-cache');

    const favDot = await rawRequest(badServer, '/favicon%2esvg');
    expect(favDot.status).toBe(200);
    expect(favDot.headers['cache-control']).toBe('no-cache');

    // Root HTML and explicit index.html
    const rootRes = await rawRequest(badServer, '/');
    expect(rootRes.status).toBe(200);
    expect(rootRes.headers['cache-control']).toBe('no-cache');
    expect(rootRes.body).toContain('<!doctype html>');

    const indexRes = await rawRequest(badServer, '/index.html');
    expect(indexRes.status).toBe(200);
    expect(indexRes.headers['cache-control']).toBe('no-cache');

    const encodedIndex = await rawRequest(badServer, '/%69ndex.html');
    expect(encodedIndex.status).toBe(200);
    expect(encodedIndex.headers['cache-control']).toBe('no-cache');

    const dotIndex = await rawRequest(badServer, '/index%2ehtml');
    expect(dotIndex.status).toBe(200);
    expect(dotIndex.headers['cache-control']).toBe('no-cache');

    // Extensionless SPA routes (direct and encoded)
    for (const spaRoute of ['/records', '/%72ecords', '/analysis', '/%61nalysis']) {
      const spa = await rawRequest(badServer, spaRoute);
      expect(spa.status).toBe(200);
      expect(spa.headers['cache-control']).toBe('no-cache');
      expect(spa.body).toContain('<!doctype html>');

      const spaHead = await rawRequest(badServer, spaRoute, { method: 'HEAD' });
      expect(spaHead.status).toBe(200);
      expect(spaHead.headers['cache-control']).toBe('no-cache');
      expect(spaHead.body).toBe('');
    }
  });

  it('rejects direct and encoded private paths, hidden paths, traversal, and root documents with sanitized 404', async () => {
    const targets = [
      // Direct & encoded hidden files
      '/.env',
      '/%2eenv',
      '/%2Eenv',
      '/.git/config',
      '/%2egit/config',
      '/.dockerignore',
      '/%2edockerignore',
      '/assets/.hidden.js',
      '/assets/%2ehidden.js',

      // Direct & encoded private directories
      '/server/config.ts',
      '/%73erver/config.ts',
      '/server%2fconfig.ts',
      '/%73erver%2fconfig%2ets',
      '/data',
      '/data/vehicles.sqlite',
      '/%64ata/vehicles.sqlite',
      '/shared/schema.sql',
      '/%73hared/schema.sql',
      '/src/App.tsx',
      '/%73rc/App.tsx',
      '/src%2fApp.tsx',
      '/docs/PLAN.md',
      '/%64ocs/PLAN.md',
      '/docs%2fPLAN.md',
      '/scripts/smoke-release.mjs',
      '/%73cripts/smoke-release.mjs',
      '/deploy/nginx.conf',
      '/%64eploy/nginx.conf',
      '/ingestion/cli.py',
      '/%69ngestion/cli.py',
      '/tests/server/release.test.ts',
      '/%74ests/server/release.test.ts',
      '/node_modules/pkg/index.js',
      '/%6eode_modules/pkg/index.js',
      '/node_modules%2fpkg%2findex.js',
      '/public/favicon.svg',
      '/%70ublic/favicon.svg',
      '/dist/index.html',
      '/%64ist/index.html',
      '/artifacts/report.md',
      '/%61rtifacts/report.md',

      // Mixed-case directory variants
      '/SERVER/config.ts',
      '/Server/config.ts',
      '/%53erver/config.ts',
      '/SRC/App.tsx',
      '/Docs/PLAN.md',
      '/Scripts/smoke-release.mjs',
      '/Deploy/nginx.conf',
      '/Node_Modules/pkg/index.js',
      '/DATA/vehicles.sqlite',
      '/ASSETS/missing',
      '/Assets',

      // Decoded API paths reserved against SPA fallback
      '/%61pi',
      '/%61pi/summary',
      '/%61pi/unknown',
      '/%41PI/summary',
      '//api/summary',

      // Repeated separators
      '//server//config.ts',
      '///%73erver///config.ts',
      '///.env',
      '///%2eenv',
      '//assets//missing.js',

      // Direct and encoded traversal
      '/..',
      '/../server/config.ts',
      '/%2e%2e',
      '/%2e%2e/server/config.ts',
      '/%2E%2E/server/config.ts',
      '/assets/../server/config.ts',
      '/assets/%2e%2e/server/config.ts',
      '/assets/..%2fserver/config.ts',
      '/assets/.',
      '/assets/./index-abcdef12.js',
      '/assets/%2e/index-abcdef12.js',
      '/.',

      // Root configuration and extensionless project documents
      '/package.json',
      '/%70ackage.json',
      '/package%2ejson',
      '/package-lock.json',
      '/tsconfig.json',
      '/vite.config.ts',
      '/compose.yaml',
      '/README.md',
      '/CLAUDE.md',
      '/Dockerfile',
      '/dockerfile',
      '/%44ockerfile',
      '/DOCKERFILE',

      // Missing assets and missing extension paths
      '/assets',
      '/assets/',
      '/%61ssets',
      '/%61ssets/',
      '/assets/missing',
      '/%61ssets/missing',
      '/assets/missing.js',
      '/%61ssets/missing.js',
      '/assets%2fmissing',
      '/missing.js',
      '/missing%2ejs',
      '/missing.json',
      '/missing%2ejson',
    ];

    for (const target of targets) {
      const res = await rawRequest(badServer, target);
      expect(res.status, `Expected 404 for ${target}`).toBe(404);
      expect(res.headers['cache-control'], `Expected no-store for ${target}`).toBe('no-store');
      expect(res.headers['x-content-type-options']).toBe('nosniff');
      expect(res.headers['x-frame-options']).toBe('DENY');
      expect(res.headers['referrer-policy']).toBe('strict-origin-when-cross-origin');
      expect(res.headers['content-security-policy']).toContain("default-src 'self'");
      expect(res.body).toBe('Not found');
      expect(res.body).not.toContain(PRIVATE_SENTINEL);
      expect(res.body).not.toContain(target);
    }
  });

  it('rejects malformed percent, incomplete escapes, invalid UTF-8, NUL bytes, backslashes, and double encoding with sanitized 400', async () => {
    const targets = [
      // Malformed % and incomplete escapes
      '/%',
      '/%2',
      '/%a',
      '/%G0',
      '/%0G',
      '/assets/%',
      '/assets/%2',
      '/100%',
      '/records%',

      // Invalid UTF-8 byte sequences
      '/%C0%AF',
      '/%E0%80%AF',
      '/%E0%A4%A',
      '/%FF',
      '/%FE',
      '/%ED%A0%80',

      // Embedded NUL
      '/%00',
      '/assets/index%00.js',
      '/%00/server/config.ts',
      '/records%00',

      // Raw and encoded backslashes
      '/server\\config.ts',
      '/\\server\\config.ts',
      '/assets\\index-abcdef12.js',
      '/%5cserver/config.ts',
      '/server%5cconfig.ts',
      '/server%5Cconfig.ts',
      '/assets%5cindex-abcdef12.js',

      // Double-encoded dots, slashes, and residual %HH escapes
      '/%252eenv',
      '/%252e%252e/server/config.ts',
      '/server%252fconfig.ts',
      '/missing%252ejs',
      '/%2561ssets/missing',
      '/%2573erver/config.ts',
      '/%255cserver',
      '/%2500',
    ];

    for (const target of targets) {
      const res = await rawRequest(badServer, target);
      expect(res.status, `Expected 400 for ${target}`).toBe(400);
      expect(res.headers['cache-control'], `Expected no-store for ${target}`).toBe('no-store');
      expect(res.headers['x-content-type-options']).toBe('nosniff');
      expect(res.headers['x-frame-options']).toBe('DENY');
      expect(res.headers['referrer-policy']).toBe('strict-origin-when-cross-origin');
      expect(res.headers['content-security-policy']).toContain("default-src 'self'");
      expect(res.body).toBe('Bad request');
      expect(res.body).not.toContain(PRIVATE_SENTINEL);
      expect(res.body).not.toContain(target);
    }
  });

  describe('production startup preflight and readiness checks', () => {
    it('throws if requireData=true and built client index.html is missing', () => {
      const conf = testConfig(handle.file, {
        distPath: path.join(tmpDir, 'no-such-dist'),
        requireData: true,
      });
      expect(() => preflightProduction(conf)).toThrow(
        /Production startup preflight failed: built client is missing/,
      );
    });

    it('rejects project root and its symlink alias in preflight and /api/ready', async () => {
      // 1. Direct projectRoot
      const rootConf = testConfig(handle.file, {
        distPath: projectRoot,
        requireData: true,
      });
      expect(() => preflightProduction(rootConf)).toThrow(
        /Production startup preflight failed: built client is missing/,
      );

      const rootServer = await startServer(handle.db, testConfig(handle.file, { distPath: projectRoot }));
      try {
        const res = await getJson(rootServer, '/api/ready');
        expect(res.status).toBe(503);
        expect(res.body.checks.client).toBe(false);
      } finally {
        await rootServer.close();
      }

      // 2. Symlink alias to projectRoot
      const symlinkRoot = path.join(tmpDir, 'symlink-to-project-root');
      fs.symlinkSync(projectRoot, symlinkRoot, 'dir');
      const symlinkConf = testConfig(handle.file, {
        distPath: symlinkRoot,
        requireData: true,
      });
      expect(() => preflightProduction(symlinkConf)).toThrow(
        /Production startup preflight failed: built client is missing/,
      );

      const symlinkServer = await startServer(handle.db, testConfig(handle.file, { distPath: symlinkRoot }));
      try {
        const res = await getJson(symlinkServer, '/api/ready');
        expect(res.status).toBe(503);
        expect(res.body.checks.client).toBe(false);
      } finally {
        await symlinkServer.close();
      }
    });

    it('rejects non-file index.html directory in preflight and /api/ready', async () => {
      const dirIndexDist = path.join(tmpDir, 'dir-index-dist');
      fs.mkdirSync(path.join(dirIndexDist, 'index.html'), { recursive: true });
      const conf = testConfig(handle.file, {
        distPath: dirIndexDist,
        requireData: true,
      });
      expect(() => preflightProduction(conf)).toThrow(
        /Production startup preflight failed: built client is missing/,
      );

      const dirIndexServer = await startServer(handle.db, testConfig(handle.file, { distPath: dirIndexDist }));
      try {
        const res = await getJson(dirIndexServer, '/api/ready');
        expect(res.status).toBe(503);
        expect(res.body.checks.client).toBe(false);
      } finally {
        await dirIndexServer.close();
      }
    });

    it('throws if requireData=true and database file does not exist', () => {
      const conf = testConfig(path.join(tmpDir, 'nonexistent-db.sqlite'), {
        distPath: testDist,
        requireData: true,
      });
      expect(() => preflightProduction(conf)).toThrow(
        /Production startup preflight failed: database file does not exist/,
      );
    });

    it('throws if requireData=true and database contains no events', () => {
      const emptyDb = createTestDb();
      try {
        const conf = testConfig(emptyDb.file, { distPath: testDist, requireData: true });
        expect(() => preflightProduction(conf)).toThrow(
          /Production startup preflight failed: database contains no events/,
        );
      } finally {
        emptyDb.cleanup();
      }
    });

    it('succeeds without error when requireData=true and database has compatible events and client', () => {
      const conf = testConfig(handle.file, { distPath: testDist, requireData: true });
      expect(() => preflightProduction(conf)).not.toThrow();
    });

    it('is a no-op when requireData=false', () => {
      const conf = testConfig(path.join(tmpDir, 'no-such-db.sqlite'), {
        distPath: path.join(tmpDir, 'no-such-dist'),
        requireData: false,
      });
      expect(() => preflightProduction(conf)).not.toThrow();
    });

    it('evaluates readiness at request time supporting builds created after startup', async () => {
      const lateDist = path.join(tmpDir, 'late-build-dist');
      const lateServer = await startServer(
        handle.db,
        testConfig(handle.file, { distPath: lateDist, requireData: false }),
      );
      try {
        const beforeBuild = await getJson(lateServer, '/api/ready');
        expect(beforeBuild.status).toBe(503);
        expect(beforeBuild.body.checks.client).toBe(false);

        const beforeSpa = await rawRequest(lateServer, '/');
        expect(beforeSpa.status).toBe(404);
        expect(beforeSpa.headers['cache-control']).toBe('no-store');

        // Build is created while server is running
        fs.cpSync(testDist, lateDist, { recursive: true });

        const afterBuild = await getJson(lateServer, '/api/ready');
        expect(afterBuild.status).toBe(200);
        expect(afterBuild.body.checks.client).toBe(true);

        const afterSpa = await rawRequest(lateServer, '/');
        expect(afterSpa.status).toBe(200);
        expect(afterSpa.headers['cache-control']).toBe('no-cache');
        expect(afterSpa.body).toContain('<!doctype html>');
      } finally {
        await lateServer.close();
      }
    });

    it('preserves default build path dist and isClientAvailable unit helper', () => {
      expect(loadConfig({}).distPath.endsWith('/dist')).toBe(true);
      expect(isClientAvailable(testDist)).toBe(true);
      expect(isClientAvailable(projectRoot)).toBe(false);
      expect(isClientAvailable(path.join(tmpDir, 'nonexistent'))).toBe(false);
    });
  });

  describe('input bounds, API 404/400 policy, and rate limiting', () => {
    it('returns JSON 404 with no-store on unknown API endpoints', async () => {
      const raw = await fetch(`${server.url}/api/unknown-endpoint`);
      expect(raw.status).toBe(404);
      expect(raw.headers.get('cache-control')).toBe('no-store');
      const json = await raw.json();
      expect(json).toEqual({ error: 'Unknown endpoint' });
    });

    it('returns JSON 400 with no-store on invalid API filter parameters', async () => {
      const rawBbox = await fetch(`${server.url}/api/summary?bbox=invalid`);
      expect(rawBbox.status).toBe(400);
      expect(rawBbox.headers.get('cache-control')).toBe('no-store');
      const bboxJson = await rawBbox.json();
      expect(bboxJson.error).toMatch(/bbox/i);

      const rawWeekdays = await fetch(`${server.url}/api/summary?weekdays=0`);
      expect(rawWeekdays.status).toBe(400);
      expect(rawWeekdays.headers.get('cache-control')).toBe('no-store');
      const weekdaysJson = await rawWeekdays.json();
      expect(weekdaysJson.error).toMatch(/weekdays/i);
    });

    it('accepts valid offsets including 500025 and 690600 without artificial caps', async () => {
      const res1 = await getJson(server, '/api/events?offset=500025');
      expect(res1.status).toBe(200);
      expect(res1.body.offset).toBe(500025);
      expect(Array.isArray(res1.body.events)).toBe(true);

      const res2 = await getJson(server, '/api/events?offset=690600');
      expect(res2.status).toBe(200);
      expect(res2.body.offset).toBe(690600);
      expect(Array.isArray(res2.body.events)).toBe(true);
    });

    it('rejects invalid syntax, negative and unsafe offset bounds with 400', async () => {
      for (const bad of ['-1', 'abc', '1.5', '1000000000', '-500']) {
        const res = await getJson(server, `/api/events?offset=${bad}`);
        expect(res.status, bad).toBe(400);
        expect(res.body.error).toMatch(/nonnegative integer/i);
      }
    });

    it('rejects oversized parameter value > 1024 characters with 400', async () => {
      const longParam = 'A'.repeat(1025);
      const res = await getJson(server, `/api/summary?q=${longParam}`);
      expect(res.status).toBe(400);
    });

    it('does not rate limit multiple forwarded clients under default configuration', async () => {
      for (let i = 0; i < 20; i++) {
        const clientIp = `198.51.100.${(i % 10) + 1}`;
        const res = await getJson(server, '/api/meta', {
          'X-Forwarded-For': clientIp,
        });
        expect(res.status).toBe(200);
      }
    });

    it('limits request rate for direct socket when rateLimitMax is explicitly configured and keeps readiness unblocked', async () => {
      const rateLimitedServer = await startServer(
        handle.db,
        testConfig(handle.file, { distPath: testDist }),
        { rateLimitMax: 5 },
      );
      try {
        for (let i = 0; i < 5; i++) {
          const res = await getJson(rateLimitedServer, '/api/meta');
          expect(res.status).toBe(200);
        }
        const blocked = await getJson(rateLimitedServer, '/api/meta');
        expect(blocked.status).toBe(429);
        expect(blocked.body.error).toMatch(/too many requests/i);

        const spoofed = await getJson(rateLimitedServer, '/api/meta', {
          'X-Forwarded-For': '203.0.113.199',
        });
        expect(spoofed.status).toBe(429);

        const readyRes = await getJson(rateLimitedServer, '/api/ready');
        expect(readyRes.status).toBe(200);
        expect(readyRes.body.ok).toBe(true);

        const healthRes = await getJson(rateLimitedServer, '/api/health');
        expect(healthRes.status).toBe(200);
        expect(healthRes.body.ok).toBe(true);
      } finally {
        await rateLimitedServer.close();
      }
    });
  });
});
