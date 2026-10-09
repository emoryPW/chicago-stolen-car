import fs from 'node:fs';
import path from 'node:path';
import express, { type NextFunction, type Request, type Response } from 'express';
import type { DatabaseSync } from 'node:sqlite';
import { buildAnalysis } from './analysis';
import { ReadCache } from './cache';
import { listMapClusters } from './clusters';
import type { Config } from './config';
import { readSnapshot } from './db';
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
  parseMapParams,
  parsePaging,
} from './validate';

type Handler = (req: Request, res: Response) => unknown;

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
}

export function createApp(db: DatabaseSync, config: Config, options: AppOptions = {}): express.Express {
  const app = express();
  const cache = options.readCache === false ? undefined : (options.readCache ?? new ReadCache(db));
  app.disable('x-powered-by');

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
    '/api/meta',
    route((_req, res) => {
      const body = readSnapshot(db, () => buildMeta(db, config), cache);
      res.json(body);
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
        const { mode, cell, zoom } = parseMapParams(query);
        const where = buildWhere(filters, filters.view);
        // `total` is every matching mapped row; points are an evenly spaced sample of at most
        // MAP_POINT_LIMIT of them, cells and clusters are not sampled.
        const total = countMapped(db, where);
        const shared = {
          total,
          counting: counting(db, filters, filters.view),
          warnings: buildWarnings(db, filters, filters.view, config, now),
        };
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

  // `npm start` serves the built UI next to the API; in dev Vite proxies /api instead.
  // Mounted unconditionally (after /api routes) so a candidate build directory created after
  // server startup is served without restarting the process.
  const indexHtml = path.join(config.distPath, 'index.html');
  app.use(express.static(config.distPath));
  app.use((req: Request, res: Response, next: NextFunction) => {
    if (req.method !== 'GET' || !fs.existsSync(indexHtml)) return next();
    res.sendFile(indexHtml);
  });

  app.use((error: unknown, _req: Request, res: Response, _next: NextFunction) => {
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
