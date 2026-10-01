import type { DatabaseSync, StatementSync } from 'node:sqlite';

/**
 * Per-connection memo of pure SQL reads, valid for exactly one database state.
 *
 * The state is named by a data key read inside the request's own read transaction:
 *   PRAGMA data_version  — moves when ANY OTHER connection (another process included) commits
 *                          a change this connection's next read transaction can see;
 *   PRAGMA schema_version — moves on any schema change, including this connection's own DDL;
 *   total_changes()       — moves on every row this connection itself inserts/updates/deletes
 *                          (data_version deliberately ignores the connection's own commits).
 * Because the key is read in the same transaction as every memoized statement, an entry can
 * only ever hold rows of the snapshot its key names. Any key change drops every entry.
 *
 * Only the SQL result rows are memoized. Everything derived from the clock (freshness labels,
 * stale heartbeats, the Chicago month cap, stale counts) is still computed per request from
 * these rows, so caching changes no response.
 */

export interface ReadCacheLimits {
  /** Most memoized statements kept at once (LRU). */
  maxEntries: number;
  /**
   * Estimated bytes of all memoized rows (LRU). An ESTIMATE, not a hard heap bound: it was
   * measured at 0.69-1.42x the heap actually retained, so the real ceiling is about 1.4x this.
   */
  maxBytes: number;
  /** A single result estimated larger than this is returned but never kept. */
  maxEntryBytes: number;
}

export const DEFAULT_READ_CACHE_LIMITS: ReadCacheLimits = Object.freeze({
  maxEntries: 2048,
  maxBytes: 48 * 1024 * 1024,
  maxEntryBytes: 8 * 1024 * 1024,
});

const KEY_SQL =
  'SELECT (SELECT data_version FROM pragma_data_version) AS dv, ' +
  '(SELECT schema_version FROM pragma_schema_version) AS sv, total_changes() AS tc';

/** Only plain SELECTs are memoized. */
const READ_ONLY_SQL = /^\s*SELECT\b/i;
/** Anything that can read the clock, randomness or connection state is never memoized. */
const VOLATILE_SQL =
  /\b(?:now|random|randomblob|changes|total_changes|last_insert_rowid|current_date|current_time|current_timestamp|julianday|datetime|date|time|strftime|unixepoch|timediff|sqlite_offset)\s*\(|\bcurrent_(?:date|time|timestamp)\b|'now'/i;

export function isMemoizable(sql: string): boolean {
  return READ_ONLY_SQL.test(sql) && !VOLATILE_SQL.test(sql);
}

interface Entry {
  value: unknown;
  bytes: number;
}

export interface ReadCacheStats {
  hits: number;
  misses: number;
  invalidations: number;
  evictions: number;
  oversize: number;
  /** Results holding a BLOB (Uint8Array), which cannot be frozen, so are never kept. */
  uncacheable: number;
  entries: number;
  bytes: number;
}

function containsBinary(value: unknown): boolean {
  if (ArrayBuffer.isView(value)) return true;
  if (value === null || typeof value !== 'object') return false;
  return Object.values(value as Record<string, unknown>).some(containsBinary);
}

function deepFreeze<T>(value: T): T {
  if (value !== null && typeof value === 'object' && !Object.isFrozen(value)) {
    Object.freeze(value);
    for (const child of Object.values(value as Record<string, unknown>)) deepFreeze(child);
  }
  return value;
}

/**
 * Rough heap estimate: four bytes per serialized character plus per-row overhead. Measured at
 * 0.7-1.4x the V8 heap the rows actually retain (2026-10-01, verification copy). Never exact.
 */
function estimateBytes(value: unknown): number {
  try {
    const text = JSON.stringify(value) ?? '';
    const rows = Array.isArray(value) ? value.length : 1;
    return text.length * 4 + rows * 96 + 256;
  } catch {
    return Number.POSITIVE_INFINITY;
  }
}

/**
 * Entry-id text for bound parameters. JSON.stringify alone collapses NaN/undefined/null and
 * 0/-0, so those are tagged apart; anything that is not a plain SQLite-bindable scalar makes
 * the statement unmemoized (null).
 */
function encodeParams(params: unknown[]): string | null {
  const parts: string[] = [];
  for (const p of params) {
    if (p === null) parts.push('n');
    else if (typeof p === 'string') parts.push(`s${JSON.stringify(p)}`);
    else if (typeof p === 'number') parts.push(Object.is(p, -0) ? 'd-0' : `d${p}`);
    else if (typeof p === 'bigint') parts.push(`b${p}`);
    else return null;
  }
  return parts.join(',');
}

export class ReadCache {
  private dataKey: string | null = null;
  private readonly entries = new Map<string, Entry>();
  private readonly slots = new Map<string, object>();
  private bytes = 0;
  private readonly keyStatement: StatementSync;
  private readonly counters = { hits: 0, misses: 0, invalidations: 0, evictions: 0, oversize: 0, uncacheable: 0 };

  constructor(
    db: DatabaseSync,
    private readonly limits: ReadCacheLimits = DEFAULT_READ_CACHE_LIMITS,
  ) {
    this.keyStatement = db.prepare(KEY_SQL);
  }

  /**
   * Must be called inside the caller's read transaction, before any memoized read. Reading the
   * key there pins the snapshot: data read later in the same transaction belongs to this key.
   */
  sync(): string {
    const row = this.keyStatement.get() as Record<string, unknown>;
    const key = `${row.dv}:${row.sv}:${row.tc}`;
    if (key !== this.dataKey) {
      if (this.dataKey !== null) this.counters.invalidations += 1;
      this.entries.clear();
      this.slots.clear();
      this.bytes = 0;
      this.dataKey = key;
    }
    return key;
  }

  read(kind: 'all' | 'get', sql: string, params: unknown[], run: () => unknown): unknown {
    if (!isMemoizable(sql)) return run();
    let id: string;
    const encoded = encodeParams(params);
    if (encoded === null) return run();
    id = `${kind}\u0000${sql}\u0000${encoded}`;
    const hit = this.entries.get(id);
    if (hit) {
      this.counters.hits += 1;
      // Refresh recency: Map iteration order is insertion order.
      this.entries.delete(id);
      this.entries.set(id, hit);
      return hit.value;
    }
    this.counters.misses += 1;
    const raw = run();
    if (containsBinary(raw)) {
      this.counters.uncacheable += 1;
      return raw;
    }
    const value = deepFreeze(raw);
    const bytes = estimateBytes(value) + id.length * 2;
    if (bytes > this.limits.maxEntryBytes) {
      this.counters.oversize += 1;
      return value;
    }
    this.entries.set(id, { value, bytes });
    this.bytes += bytes;
    while (this.entries.size > this.limits.maxEntries || this.bytes > this.limits.maxBytes) {
      const oldest = this.entries.keys().next().value as string;
      const entry = this.entries.get(oldest) as Entry;
      this.entries.delete(oldest);
      this.bytes -= entry.bytes;
      this.counters.evictions += 1;
    }
    return value;
  }

  /** Mutable per-data-key state (cleared with the entries). */
  slot<T extends object>(name: string, create: () => T): T {
    let value = this.slots.get(name) as T | undefined;
    if (!value) {
      value = create();
      this.slots.set(name, value);
    }
    return value;
  }

  stats(): ReadCacheStats {
    return { ...this.counters, entries: this.entries.size, bytes: this.bytes };
  }
}
