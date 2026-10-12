import fs from 'node:fs';
import path from 'node:path';
import express, { type NextFunction, type Request, type Response } from 'express';
import type { DatabaseSync } from 'node:sqlite';
import type { ReadyChecks, ReadyResponse } from '../shared/api';
import { buildAnalysis } from './analysis';
import { aggregateDistricts } from './areas';
import { ReadCache } from './cache';
import { listMapClusters } from './clusters';
import { isClientAvailable, type Config } from './config';
import { readSnapshot } from './db';
import { getGeographyCatalog, registerAtlasAreaFunction } from './geography';
import { buildMeta, buildWarnings, listSources, serializeContext } from './meta';
import {
  buildFacetWhere,
  buildSourceFacetWhere,
  buildWhere,
  bySource,
  byType,
  counting,
  countMapped,
  dateBounds,
  listEvents,
  listMapCells,
  listMapPoints,
  monthly,
  totals,
} from './query';
import {
  asQuery,
  HttpError,
  MAP_POINT_LIMIT,
  parseFilters,
  parseGeographyScheme,
  parseMapParams,
  parsePaging,
} from './validate';

type Handler = (req: Request, res: Response) => unknown;

/** Exact SHA-256 hash of the early inline theme script in index.html. */
export const THEME_SCRIPT_HASH = "'sha256-rs+++hLvipMu7nOm81P28dogBjtGvQUsEtealVIspYQ='";

export const CSP_POLICY = [
  "default-src 'self'",
  `script-src 'self' ${THEME_SCRIPT_HASH}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: https://*.tile.openstreetmap.org https://tile.openstreetmap.org",
  "connect-src 'self'",
  "font-src 'self'",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
].join('; ');

const RESERVED_FIRST_SEGMENTS = new Set([
  'api',
  'artifacts',
  'data',
  'deploy',
  'dist',
  'docs',
  'ingestion',
  'node_modules',
  'public',
  'scripts',
  'server',
  'shared',
  'src',
  'tests',
]);

const RESERVED_ROOT_FILES = new Set([
  'dockerfile',
  'makefile',
  'license',
  'procfile',
  'cname',
]);

function sendBadRequest(res: Response): void {
  res.setHeader('Cache-Control', 'no-store');
  res.status(400).type('text/plain').send('Bad request');
}

function sendNotFound(res: Response): void {
  res.setHeader('Cache-Control', 'no-store');
  res.status(404).type('text/plain').send('Not found');
}

/** Wraps a handler so validation errors become 400 and everything else a sanitized 500. */
function route(handler: Handler) {
  return (req: Request, res: Response, next: NextFunction) => {
    try {
      handler(req, res);
    } catch (error) {
      next(error);
    }
  };
}

export interface AppOptions {
  /** The memo of pure reads for this connection; false turns it off (tests compare both). */
  readCache?: ReadCache | false;
  /** Optional bounded per-IP request rate limit per 60s window (0 disables). */
  rateLimitMax?: number;
}

export function createApp(db: DatabaseSync, config: Config, options: AppOptions = {}): express.Express {
  registerAtlasAreaFunction(db);
  const app = express();
  const cache = options.readCache === false ? undefined : (options.readCache ?? new ReadCache(db));
  app.disable('x-powered-by');

  // Security headers applied on all responses.
  app.use((_req: Request, res: Response, next: NextFunction) => {
    res.setHeader('Content-Security-Policy', CSP_POLICY);
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('X-Frame-Options', 'DENY');
    res.setHeader('Referrer-Policy', 'strict-origin-when-cross-origin');
    next();
  });

  // Bounded in-memory per-IP rate limiter for API protection without external dependencies.
  // Disabled by default (0) behind mandatory Nginx ingress recipe.
  const rateLimitMax =
    options.rateLimitMax !== undefined ? options.rateLimitMax : (config.rateLimitMax ?? 0);
  if (rateLimitMax > 0) {
    const windowMs = 60_000;
    const maxBuckets = 4096;
    const buckets = new Map<string, { count: number; resetAt: number }>();

    app.use('/api', (req: Request, res: Response, next: NextFunction) => {
      // Readiness and liveness probes must never be blocked by the application rate limiter.
      const subpath = req.path.replace(/\/+$/, '');
      if (subpath === '/health' || subpath === '/ready') {
        return next();
      }

      const now = Date.now();
      // Bounded opt-in direct/socket behavior: do not trust spoofable forwarded headers.
      const ip = req.socket.remoteAddress || 'peer';
      let bucket = buckets.get(ip);
      if (!bucket || now >= bucket.resetAt) {
        if (buckets.size >= maxBuckets) {
          const oldestKey = buckets.keys().next().value;
          if (oldestKey !== undefined) buckets.delete(oldestKey);
        }
        bucket = { count: 0, resetAt: now + windowMs };
        buckets.set(ip, bucket);
      }
      bucket.count += 1;
      if (bucket.count > rateLimitMax) {
        res.setHeader('Cache-Control', 'no-store');
        res.status(429).json({ error: 'Too many requests' });
        return;
      }
      next();
    });
  }

  // All API responses must never be cached by browsers or shared proxies.
  app.use('/api', (_req: Request, res: Response, next: NextFunction) => {
    res.setHeader('Cache-Control', 'no-store');
    next();
  });

  const knownSourceIds = () => listSources(db, config).map((source) => source.id);

  app.get(
    '/api/health',
    route((_req, res) => {
      // A successful query only proves the database is readable, not that imports are
      // complete or fresh; /api/meta carries coverage.
      db.prepare('SELECT 1 AS ok').get();
      res.json({ ok: true });
    }),
  );

  app.get(
    '/api/ready',
    route((_req, res) => {
      let dbOk = false;
      let schemaOk = false;
      let dataOk = false;

      try {
        const dbCheck = db.prepare('SELECT 1 AS ok').get();
        dbOk = Boolean(dbCheck);
      } catch {
        dbOk = false;
      }

      if (dbOk) {
        try {
          const schemaRow = db
            .prepare("SELECT value FROM schema_meta WHERE key = 'schema_version'")
            .get() as { value?: unknown } | undefined;
          schemaOk = schemaRow?.value === '1';
        } catch {
          schemaOk = false;
        }

        try {
          const countRow = db.prepare('SELECT COUNT(*) AS c FROM events').get() as
            | { c?: unknown }
            | undefined;
          const count = Number(countRow?.c ?? 0);
          dataOk = config.requireData ? count > 0 : count >= 0;
        } catch {
          dataOk = false;
        }
      }

      const clientOk = isClientAvailable(config.distPath);

      const checks: ReadyChecks = {
        database: dbOk,
        schema: schemaOk,
        client: clientOk,
        data: dataOk,
      };
      const ok = checks.database && checks.schema && checks.client && checks.data;
      const body: ReadyResponse = { ok, checks };
      res.status(ok ? 200 : 503).json(body);
    }),
  );

  app.get(
    '/api/meta',
    route((_req, res) => {
      const body = readSnapshot(db, () => buildMeta(db, config), cache);
      res.json(body);
    }),
  );

  app.get(
    '/api/geography',
    route((req, res) => {
      const query = asQuery(req.query);
      const scheme = parseGeographyScheme(query, 'scheme');
      const catalog = getGeographyCatalog(scheme);
      res.json(catalog.response);
    }),
  );

  app.get(
    '/api/summary',
    route((req, res) => {
      const body = readSnapshot(db, () => {
        const now = new Date();
        const sourceIds = knownSourceIds();
        const filters = parseFilters(asQuery(req.query), sourceIds);
        const where = buildWhere(filters, filters.view);
        const base = totals(db, where);
        return {
          ...base,
          byType: byType(db, buildFacetWhere(filters, filters.view), filters.types),
          bySource: bySource(db, buildSourceFacetWhere(filters, filters.view), sourceIds),
          monthly: monthly(db, where, filters, now),
          dateRange: dateBounds(db, where),
          counting: counting(db, filters, filters.view),
          warnings: buildWarnings(db, filters, filters.view, config, now),
        };
      }, cache);
      res.json(body);
    }),
  );

  app.get(
    '/api/analysis',
    route((req, res) => {
      const body = readSnapshot(db, () => {
        const now = new Date();
        const sourceIds = knownSourceIds();
        const filters = parseFilters(asQuery(req.query), sourceIds);
        return buildAnalysis(db, filters, sourceIds, config, now);
      }, cache);
      res.json(body);
    }),
  );

  app.get(
    '/api/events',
    route((req, res) => {
      const body = readSnapshot(db, () => {
        const now = new Date();
        const query = asQuery(req.query);
        const sources = listSources(db, config);
        const filters = parseFilters(
          query,
          sources.map((source) => source.id),
        );
        const paging = parsePaging(query);
        const where = buildWhere(filters, filters.view);
        const ctx = serializeContext(sources, now);
        return {
          total: totals(db, where).total,
          limit: paging.limit,
          offset: paging.offset,
          events: listEvents(db, where, paging, ctx),
          counting: counting(db, filters, filters.view),
          warnings: buildWarnings(db, filters, filters.view, config, now),
        };
      }, cache);
      res.json(body);
    }),
  );

  app.get(
    '/api/map',
    route((req, res) => {
      const body = readSnapshot(db, () => {
        const now = new Date();
        const query = asQuery(req.query);
        const sources = listSources(db, config);
        const filters = parseFilters(
          query,
          sources.map((source) => source.id),
        );
        const { mode, cell, zoom, scheme } = parseMapParams(query);
        const where = buildWhere(filters, filters.view);
        // `total` is every matching mapped row; points are an evenly spaced sample of at most
        // MAP_POINT_LIMIT of them, cells and clusters are not sampled.
        const total = countMapped(db, where);
        const shared = {
          total,
          counting: counting(db, filters, filters.view),
          warnings: buildWarnings(db, filters, filters.view, config, now),
        };
        if (mode === 'districts') {
          const baseTotals = totals(db, where);
          const districtResult = aggregateDistricts(
            db,
            where,
            scheme ?? 'police',
            total,
            baseTotals.unmapped,
          );
          return {
            mode,
            total,
            truncated: false,
            points: [],
            cells: [],
            areas: districtResult.areas,
            geography: districtResult.geography,
            counting: shared.counting,
            warnings: shared.warnings,
          };
        }
        if (mode === 'heatmap') {
          return {
            mode,
            ...shared,
            truncated: false,
            points: [],
            cells: listMapCells(db, where, cell),
            cellSize: cell,
          };
        }
        if (mode === 'clusters') {
          const clusterResult = listMapClusters(db, where, zoom, total);
          return {
            mode,
            total,
            truncated: false,
            points: [],
            cells: [],
            clusters: clusterResult.clusters,
            cellSize: clusterResult.cellSize,
            requestedCellSize: clusterResult.requestedCellSize,
            coarsened: clusterResult.coarsened,
            maxClusters: clusterResult.maxClusters,
            scope: clusterResult.scope,
            counting: shared.counting,
            warnings: shared.warnings,
          };
        }
        const ctx = serializeContext(sources, now);
        return {
          mode,
          ...shared,
          truncated: total > MAP_POINT_LIMIT,
          points: listMapPoints(db, where, ctx, total),
          cells: [],
        };
      }, cache);
      res.json(body);
    }),
  );

  app.use('/api', (_req: Request, res: Response) => {
    res.status(404).json({ error: 'Unknown endpoint' });
  });

  // Canonical guard for all non-API paths before static serving and SPA fallback.
  app.use((req: Request, res: Response, next: NextFunction) => {
    const rawPathname = req.path;

    if (rawPathname.includes('\\')) {
      sendBadRequest(res);
      return;
    }

    let decodedPathname: string;
    try {
      decodedPathname = decodeURIComponent(rawPathname);
    } catch {
      sendBadRequest(res);
      return;
    }

    if (
      !decodedPathname.startsWith('/') ||
      decodedPathname.includes('\0') ||
      decodedPathname.includes('\\') ||
      /%[0-9a-fA-F]{2}/.test(decodedPathname)
    ) {
      sendBadRequest(res);
      return;
    }

    const rawSegments = decodedPathname.split('/').filter(Boolean);
    if (rawSegments.some((seg) => seg === '.' || seg === '..' || seg.startsWith('.'))) {
      sendNotFound(res);
      return;
    }

    const firstSegmentLower = rawSegments.length > 0 ? rawSegments[0].toLowerCase() : '';
    if (RESERVED_FIRST_SEGMENTS.has(firstSegmentLower)) {
      sendNotFound(res);
      return;
    }

    if (rawSegments.length === 1 && RESERVED_ROOT_FILES.has(firstSegmentLower)) {
      sendNotFound(res);
      return;
    }

    const canonicalPath = '/' + rawSegments.join('/');
    res.locals.canonicalPath = canonicalPath;
    next();
  });

  // `npm start` serves the built UI next to the API; in dev Vite proxies /api instead.
  // Mounted unconditionally (after /api routes) so a candidate build directory created after
  // server startup is served without restarting the process.
  const indexHtml = path.join(config.distPath, 'index.html');
  const staticMiddleware = express.static(config.distPath, {
    index: false,
    redirect: false,
    setHeaders: (res, filePath) => {
      const rel = path.relative(config.distPath, filePath).replace(/\\/g, '/');
      if (
        rel.startsWith('assets/') &&
        /-[A-Za-z0-9_-]{6,}\.[a-z0-9]+$/i.test(path.basename(filePath))
      ) {
        res.setHeader('Cache-Control', 'public, max-age=31536000, immutable');
      } else {
        res.setHeader('Cache-Control', 'no-cache');
      }
    },
  });

  // Invoke static serving only for the public build surface.
  app.use((req: Request, res: Response, next: NextFunction) => {
    const canonicalPath = (res.locals.canonicalPath as string) ?? '';
    const isPublicBuildFile =
      canonicalPath === '/favicon.svg' ||
      canonicalPath === '/index.html' ||
      canonicalPath.startsWith('/assets/');

    if (isPublicBuildFile && isClientAvailable(config.distPath)) {
      return staticMiddleware(req, res, next);
    }
    next();
  });

  // Missing static assets or paths with file extensions return a real 404 rather than SPA HTML.
  app.use((_req: Request, res: Response, next: NextFunction) => {
    const canonicalPath = (res.locals.canonicalPath as string) ?? '';
    const canonicalLower = canonicalPath.toLowerCase();
    const ext = path.posix.extname(canonicalPath);
    if (
      ext !== '' ||
      canonicalLower === '/assets' ||
      canonicalLower.startsWith('/assets/')
    ) {
      sendNotFound(res);
      return;
    }
    next();
  });

  // Legitimate extensionless SPA routes fall back to index.html with revalidation.
  app.use((req: Request, res: Response) => {
    if (req.method !== 'GET' && req.method !== 'HEAD') {
      sendNotFound(res);
      return;
    }
    if (!isClientAvailable(config.distPath)) {
      sendNotFound(res);
      return;
    }
    res.setHeader('Cache-Control', 'no-cache');
    res.sendFile(indexHtml);
  });

  app.use((error: unknown, _req: Request, res: Response, _next: NextFunction) => {
    res.setHeader('Cache-Control', 'no-store');
    if (error instanceof HttpError) {
      res.status(error.status).json({ error: error.message });
      return;
    }
    // Never leak SQL, stack traces or source payloads to clients or logs.
    console.error('[api] request failed:', error instanceof Error ? error.name : 'unknown error');
    res.status(500).json({ error: 'Internal server error' });
  });

  return app;
}
