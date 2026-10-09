import path from 'node:path';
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
  };
}
