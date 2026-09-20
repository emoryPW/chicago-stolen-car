import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));

export const projectRoot = path.resolve(here, '..');
export const schemaPath = path.join(projectRoot, 'shared', 'schema.sql');

function intFromEnv(name: string, fallback: number): number {
  const raw = process.env[name];
  if (raw === undefined || raw.trim() === '') return fallback;
  const value = Number.parseInt(raw, 10);
  if (!Number.isFinite(value) || value < 0) {
    throw new Error(`Invalid ${name}: expected a nonnegative integer`);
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

export function loadConfig(env: NodeJS.ProcessEnv = process.env): Config {
  const databasePath = path.resolve(
    projectRoot,
    env.DATABASE_PATH && env.DATABASE_PATH.trim() !== ''
      ? env.DATABASE_PATH
      : path.join('data', 'vehicles.sqlite'),
  );
  const ttlRaw = env.CPD_FRESHNESS_TTL_SECONDS;
  return {
    databasePath,
    host: env.HOST && env.HOST.trim() !== '' ? env.HOST : '127.0.0.1',
    port: intFromEnv('PORT', 3001),
    distPath: path.join(projectRoot, 'dist'),
    cpdFreshnessTtlSeconds:
      ttlRaw === undefined || ttlRaw.trim() === '' ? null : intFromEnv('CPD_FRESHNESS_TTL_SECONDS', 172800),
    runStaleSeconds: intFromEnv('RUN_STALE_SECONDS', 900),
    busyTimeoutMs: intFromEnv('SQLITE_BUSY_TIMEOUT_MS', 5000),
  };
}
