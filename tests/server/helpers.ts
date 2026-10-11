import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import { once } from 'node:events';
import type { AddressInfo } from 'node:net';
import type { DatabaseSync } from 'node:sqlite';
import { createApp, type AppOptions } from '../../server/app';
import type { Config } from '../../server/config';
import { openDatabase } from '../../server/db';

/**
 * All fixtures are obviously synthetic: fabricated identifiers, fabricated streets and
 * fabricated dates. No real vehicle, plate, VIN or case number appears in this repository.
 */

export const CRIME_SOURCE = 'chicago-crimes';
export const CPD_SOURCE = 'cpd-find-my-car';

export interface Fixture {
  sourceId: string;
  rowKey: string;
  recordType: string;
  occurredAt?: string | null;
  block?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  locationMethod?: 'source' | 'block-centroid' | 'unmapped';
  description?: string | null;
  make?: string | null;
  year?: number | null;
  lastSeenAt?: string;
  caseKey?: string | null;
}

export function testConfig(databasePath: string, overrides: Partial<Config> = {}): Config {
  return {
    databasePath,
    host: '127.0.0.1',
    port: 0,
    distPath: path.join(os.tmpdir(), 'chicago-vehicle-atlas-no-dist'),
    cpdFreshnessTtlSeconds: 3600,
    runStaleSeconds: 900,
    busyTimeoutMs: 2000,
    rateLimitMax: 0,
    ...overrides,
  };
}

export function createTestDb(): { db: DatabaseSync; file: string; cleanup: () => void } {
  const file = path.join(
    fs.mkdtempSync(path.join(os.tmpdir(), 'cva-test-')),
    'vehicles.sqlite',
  );
  const db = openDatabase(file, 2000);
  return {
    db,
    file,
    cleanup: () => {
      db.close();
      fs.rmSync(path.dirname(file), { recursive: true, force: true });
    },
  };
}

/** Mirrors the collector's opaque-id rule: a salted hash, never the private row key. */
function publicId(rowKey: string): string {
  return crypto.createHash('sha256').update(`test-salt|${rowKey}`).digest('hex').slice(0, 24);
}

export function insertEvent(db: DatabaseSync, fixture: Fixture): string {
  const id = publicId(`${fixture.sourceId}|${fixture.rowKey}`);
  const occurredAt = fixture.occurredAt ?? null;
  const occurredDate = occurredAt ? occurredAt.slice(0, 10) : null;
  const seen = fixture.lastSeenAt ?? '2026-09-20T00:00:00Z';
  db.prepare(
    `INSERT INTO events (public_id, source_id, source_row_key, record_type, occurred_at,
       occurred_date, block, block_key, latitude, longitude, location_method, description,
       vehicle_make, vehicle_year, first_seen_at, last_seen_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
  ).run(
    id,
    fixture.sourceId,
    fixture.rowKey,
    fixture.recordType,
    occurredAt,
    occurredDate,
    fixture.block ?? null,
    fixture.block ?? null,
    fixture.latitude ?? null,
    fixture.longitude ?? null,
    fixture.locationMethod ?? (fixture.latitude != null ? 'source' : 'unmapped'),
    fixture.description ?? null,
    fixture.make ?? null,
    fixture.year ?? null,
    seen,
    seen,
  );
  if (fixture.caseKey) {
    const row = db
      .prepare('SELECT id FROM events WHERE source_id = ? AND source_row_key = ?')
      .get(fixture.sourceId, fixture.rowKey) as { id: number };
    db.prepare('INSERT INTO event_case_keys (event_id, case_key) VALUES (?, ?)').run(
      row.id,
      fixture.caseKey,
    );
  }
  return id;
}

export function insertRun(
  db: DatabaseSync,
  run: {
    id: string;
    sourceId: string;
    status: string;
    startedAt: string;
    heartbeatAt?: string;
    finishedAt?: string | null;
    reason?: string | null;
    pagesCommitted?: number;
    rowsSeen?: number;
    pageBudget?: number | null;
    requestedFrom?: string | null;
    requestedTo?: string | null;
    /** Private replay material. Objects are stored as JSON; strings are stored verbatim, so
     *  a test can plant malformed JSON and check that the API still answers. */
    querySignature?: Record<string, unknown> | string;
    cursor?: Record<string, unknown> | string | null;
  },
): void {
  const encode = (value: Record<string, unknown> | string | null | undefined, fallback: string) => {
    if (value === undefined) return fallback;
    if (value === null) return null;
    return typeof value === 'string' ? value : JSON.stringify(value);
  };
  db.prepare(
    `INSERT INTO import_runs (id, source_id, status, started_at, heartbeat_at, finished_at,
       requested_from, requested_to, page_budget, pages_committed, rows_seen, rows_written,
       reason, query_signature, cursor)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
  ).run(
    run.id,
    run.sourceId,
    run.status,
    run.startedAt,
    run.heartbeatAt ?? run.startedAt,
    run.finishedAt ?? null,
    run.requestedFrom ?? null,
    run.requestedTo ?? null,
    run.pageBudget ?? null,
    run.pagesCommitted ?? 0,
    run.rowsSeen ?? 0,
    0,
    run.reason ?? null,
    encode(run.querySignature, '{"private":"replay-parameters"}'),
    encode(run.cursor, '{"private":"cursor"}'),
  );
}

export interface RunningServer {
  url: string;
  close: () => Promise<void>;
}

export async function startServer(
  db: DatabaseSync,
  config: Config,
  options: AppOptions = {},
): Promise<RunningServer> {
  const server = createApp(db, config, options).listen(0, '127.0.0.1');
  await once(server, 'listening');
  const { port } = server.address() as AddressInfo;
  return {
    url: `http://127.0.0.1:${port}`,
    close: () =>
      new Promise<void>((resolve, reject) =>
        server.close((error) => (error ? reject(error) : resolve())),
      ),
  };
}

export async function getJson(
  server: RunningServer,
  pathAndQuery: string,
  headers: Record<string, string> = {},
): Promise<{ status: number; body: any; text: string }> {
  const response = await fetch(`${server.url}${pathAndQuery}`, { headers });
  const text = await response.text();
  return { status: response.status, body: text ? JSON.parse(text) : null, text };
}
