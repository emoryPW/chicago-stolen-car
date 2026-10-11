import fs from 'node:fs';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));

export const projectRoot = path.resolve(here, '..');
export const schemaPath = path.join(projectRoot, 'shared', 'schema.sql');

/**
 * Exact decimal integer syntax only. `parseInt` would silently accept '12abc' as 12 and
 * '1e4' as 1, which turns a typo into a quietly wrong deployment.
 */
const INTEGER = /^[+-]?\d+$/;

interface Range {
  min: number;
  max: number;
}

/** Ranges are bounded so a misconfigured value fails at startup rather than at runtime. */
const PORT_RANGE: Range = { min: 1, max: 65535 };
const TTL_RANGE: Range = { min: 0, max: 31_536_000 }; // up to one year
const RUN_STALE_RANGE: Range = { min: 1, max: 2_592_000 }; // up to 30 days
const BUSY_TIMEOUT_RANGE: Range = { min: 0, max: 600_000 }; // up to 10 minutes
const RATE_LIMIT_RANGE: Range = { min: 0, max: 1_000_000 };

function strFromEnv(env: NodeJS.ProcessEnv, name: string, fallback: string): string {
  const raw = env[name];
  if (raw === undefined) return fallback;
  const text = raw.trim();
  return text === '' ? fallback : text;
}

function intFromEnv(
  env: NodeJS.ProcessEnv,
  name: string,
  fallback: number,
  range: Range,
): number {
  const raw = env[name];
  if (raw === undefined || raw.trim() === '') return fallback;
  const text = raw.trim();
  if (!INTEGER.test(text)) {
    throw new Error(`Invalid ${name}: expected an integer between ${range.min} and ${range.max}`);
  }
  const value = Number(text);
  if (!Number.isSafeInteger(value) || value < range.min || value > range.max) {
    throw new Error(`Invalid ${name}: expected an integer between ${range.min} and ${range.max}`);
  }
  return value;
}

function boolFromEnv(env: NodeJS.ProcessEnv, name: string, fallback: boolean): boolean {
  const raw = env[name];
  if (raw === undefined || raw.trim() === '') return fallback;
  const text = raw.trim().toLowerCase();
  if (text === 'true' || text === '1') return true;
  if (text === 'false' || text === '0') return false;
  throw new Error(`Invalid ${name}: expected a boolean (true or false)`);
}

export interface Config {
  databasePath: string;
  host: string;
  port: number;
  /** Serve the built frontend from dist/ when present (npm start). */
  distPath: string;
  /**
   * Overrides the stored Find My Car observation TTL at read time. Freshness is evaluated
   * on every request, so observations expire without a collector run.
   */
  cpdFreshnessTtlSeconds: number | null;
  /** A `running` import run whose heartbeat is older than this is reported as interrupted. */
  runStaleSeconds: number;
  /** SQLite busy timeout so API reads never fail while a collector holds a write lock. */
  busyTimeoutMs: number;
  /**
   * Opt-in production requirement: when true, startup preflight and /api/ready require an
   * existing, schema-compatible, non-empty database and built client.
   */
  requireData?: boolean;
  /**
   * Bounded per-IP request rate limit per 60s window for /api routes (0 disables).
   * Disabled by default (0) because production deployments run behind Nginx ingress rate limits.
   */
  rateLimitMax: number;
}

/**
 * Reads configuration from the supplied environment only. Nothing here falls back to the
 * ambient `process.env`, so tests and embedders get exactly the configuration they pass.
 */
export function loadConfig(env: NodeJS.ProcessEnv = process.env): Config {
  const databasePath = path.resolve(
    projectRoot,
    strFromEnv(env, 'DATABASE_PATH', path.join('data', 'vehicles.sqlite')),
  );
  const distPath = path.resolve(
    projectRoot,
    strFromEnv(env, 'DIST_PATH', 'dist'),
  );
  const ttlRaw = env.CPD_FRESHNESS_TTL_SECONDS;
  return {
    databasePath,
    host: strFromEnv(env, 'HOST', '127.0.0.1'),
    port: intFromEnv(env, 'PORT', 3001, PORT_RANGE),
    distPath,
    // Unset means "use the TTL stored with the source"; a supplied value must still be valid.
    cpdFreshnessTtlSeconds:
      ttlRaw === undefined || ttlRaw.trim() === ''
        ? null
        : intFromEnv(env, 'CPD_FRESHNESS_TTL_SECONDS', 172800, TTL_RANGE),
    runStaleSeconds: intFromEnv(env, 'RUN_STALE_SECONDS', 900, RUN_STALE_RANGE),
    busyTimeoutMs: intFromEnv(env, 'SQLITE_BUSY_TIMEOUT_MS', 5000, BUSY_TIMEOUT_RANGE),
    requireData: boolFromEnv(env, 'REQUIRE_DATA', false),
    rateLimitMax: intFromEnv(env, 'API_RATE_LIMIT_MAX', 0, RATE_LIMIT_RANGE),
  };
}

/**
 * Shared client availability check.
 * Requires a regular, readable index.html and rejects a static directory whose
 * filesystem identity (device/inode) equals the project root, covering symlinks
 * and case aliases.
 */
export function isClientAvailable(distPath: string, root: string = projectRoot): boolean {
  try {
    const distStat = fs.statSync(distPath);
    if (!distStat.isDirectory()) {
      return false;
    }
    const rootStat = fs.statSync(root);
    if (distStat.dev === rootStat.dev && distStat.ino === rootStat.ino) {
      return false;
    }
    const indexHtml = path.join(distPath, 'index.html');
    const indexStat = fs.statSync(indexHtml);
    if (!indexStat.isFile()) {
      return false;
    }
    fs.accessSync(indexHtml, fs.constants.R_OK);
    return true;
  } catch {
    return false;
  }
}

/**
 * Production startup preflight when `config.requireData` is true.
 * Runs BEFORE `openDatabase()` so a missing or empty mounted volume fails fast
 * rather than silently initializing an empty schema. Never exposes paths or SQL.
 */
export function preflightProduction(config: Config): void {
  if (!config.requireData) return;

  if (!isClientAvailable(config.distPath)) {
    throw new Error('Production startup preflight failed: built client is missing');
  }

  if (config.databasePath === ':memory:' || !fs.existsSync(config.databasePath)) {
    throw new Error('Production startup preflight failed: database file does not exist');
  }

  let probe: DatabaseSync | null = null;
  try {
    probe = new DatabaseSync(config.databasePath, { readOnly: true });
    const metaTable = probe
      .prepare("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_meta'")
      .get();
    if (!metaTable) {
      throw new Error('Production startup preflight failed: database schema is missing');
    }
    const versionRow = probe
      .prepare("SELECT value FROM schema_meta WHERE key = 'schema_version'")
      .get() as { value?: unknown } | undefined;
    if (!versionRow || versionRow.value !== '1') {
      throw new Error('Production startup preflight failed: unsupported schema version');
    }
    const eventsTable = probe
      .prepare("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'events'")
      .get();
    if (!eventsTable) {
      throw new Error('Production startup preflight failed: events table is missing');
    }
    const countRow = probe.prepare('SELECT COUNT(*) AS c FROM events').get() as
      | { c?: unknown }
      | undefined;
    if (Number(countRow?.c ?? 0) <= 0) {
      throw new Error('Production startup preflight failed: database contains no events');
    }
  } catch (error) {
    if (error instanceof Error && error.message.startsWith('Production startup preflight failed:')) {
      throw error;
    }
    throw new Error('Production startup preflight failed: unable to verify database');
  } finally {
    if (probe) {
      try {
        probe.close();
      } catch {
        /* ignore */
      }
    }
  }
}
