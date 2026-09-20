import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { DatabaseSync } from 'node:sqlite';
import { schemaPath } from './config';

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

export function all(db: DatabaseSync, sql: string, params: unknown[] = []): Row[] {
  return db.prepare(sql).all(...(params as never[])) as unknown as Row[];
}

export function get(db: DatabaseSync, sql: string, params: unknown[] = []): Row | undefined {
  return db.prepare(sql).get(...(params as never[])) as unknown as Row | undefined;
}

/**
 * Runs `fn` inside one deferred read transaction so every query in a single response sees
 * the same snapshot, even while an ingestion run commits pages.
 */
export function readSnapshot<T>(db: DatabaseSync, fn: () => T): T {
  db.exec('BEGIN');
  try {
    const result = fn();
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
