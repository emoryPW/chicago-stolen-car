import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { DatabaseSync } from 'node:sqlite';
import { schemaPath } from './config';
import type { ReadCache } from './cache';
import { registerAtlasAreaFunction } from './geography';

export type Row = Record<string, unknown>;

/**
 * Opens (creating when absent) the shared database and applies shared/schema.sql.
 * The schema is idempotent and contains no demo events: an empty database stays empty.
 */
export function openDatabase(databasePath: string, busyTimeoutMs = 5000): DatabaseSync {
  if (databasePath !== ':memory:') {
    fs.mkdirSync(path.dirname(databasePath), { recursive: true });
  }
  const db = new DatabaseSync(databasePath);
  // WAL lets the Python collector write while the API reads; the busy timeout absorbs
  // the short exclusive moments at transaction commit.
  if (databasePath !== ':memory:') {
    db.exec('PRAGMA journal_mode = WAL');
  }
  db.exec(`PRAGMA busy_timeout = ${Number.isInteger(busyTimeoutMs) ? busyTimeoutMs : 5000}`);
  db.exec('PRAGMA foreign_keys = ON');
  db.exec('PRAGMA synchronous = NORMAL');
  db.exec(fs.readFileSync(schemaPath, 'utf8'));
  ensurePublicIdSalt(db);
  registerAtlasAreaFunction(db);
  return db;
}

/**
 * Public identifiers are salted hashes of private source identity. The salt lives in the
 * database so identifiers stay stable across re-imports of the same database and cannot be
 * brute-forced back to a VIN or crime id from published output alone.
 */
function ensurePublicIdSalt(db: DatabaseSync): void {
  const existing = db.prepare('SELECT value FROM schema_meta WHERE key = ?').get('public_id_salt');
  if (existing) return;
  db.prepare('INSERT OR IGNORE INTO schema_meta (key, value) VALUES (?, ?)').run(
    'public_id_salt',
    crypto.randomBytes(24).toString('hex'),
  );
}

/** The memo of the read transaction currently open on a connection, if it has one. */
let active: { db: DatabaseSync; cache: ReadCache } | null = null;

export function activeCache(db: DatabaseSync): ReadCache | null {
  return active !== null && active.db === db ? active.cache : null;
}

/** Rows of a pure read. Inside a cached readSnapshot they may come from the memo, frozen. */
export function all(db: DatabaseSync, sql: string, params: unknown[] = []): Row[] {
  const cache = activeCache(db);
  if (cache) return cache.read('all', sql, params, () => allFresh(db, sql, params)) as Row[];
  return allFresh(db, sql, params);
}

export function get(db: DatabaseSync, sql: string, params: unknown[] = []): Row | undefined {
  const cache = activeCache(db);
  if (cache) return cache.read('get', sql, params, () => getFresh(db, sql, params)) as Row | undefined;
  return getFresh(db, sql, params);
}

/** Never memoized: for statements whose parameters change with the clock. */
export function allFresh(db: DatabaseSync, sql: string, params: unknown[] = []): Row[] {
  return db.prepare(sql).all(...(params as never[])) as unknown as Row[];
}

export function getFresh(db: DatabaseSync, sql: string, params: unknown[] = []): Row | undefined {
  return db.prepare(sql).get(...(params as never[])) as unknown as Row | undefined;
}

/**
 * Runs `fn` inside one deferred read transaction so every query in a single response sees
 * the same snapshot, even while an ingestion run commits pages.
 */
export function readSnapshot<T>(db: DatabaseSync, fn: () => T, cache?: ReadCache): T {
  db.exec('BEGIN');
  const previous = active;
  try {
    if (cache) {
      // First statement of the transaction: it opens the snapshot the key describes.
      cache.sync();
      active = { db, cache };
    }
    let result: T;
    try {
      // `active` is process-global: fn MUST be synchronous, or another request could run
      // while it is set and read this transaction's memo. readSnapshot is the only entry point
      // to the memo; a hand-written BEGIN is simply never memoized.
      result = fn();
      if (cache && result !== null && typeof (result as { then?: unknown }).then === 'function') {
        throw new Error('readSnapshot callbacks must be synchronous');
      }
    } finally {
      active = previous;
    }
    db.exec('COMMIT');
    return result;
  } catch (error) {
    try {
      db.exec('ROLLBACK');
    } catch {
      /* the transaction was already rolled back */
    }
    throw error;
  }
}

export function num(value: unknown): number {
  if (typeof value === 'bigint') return Number(value);
  if (typeof value === 'number') return value;
  if (value === null || value === undefined) return 0;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

export function str(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  return String(value);
}
