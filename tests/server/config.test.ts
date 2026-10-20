import fs from 'node:fs';
import path from 'node:path';
import { parse as parseDotenv } from 'dotenv';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { loadConfig } from '../../server/config';
import { publicRunReason } from '../../server/catalog';
import {
  CPD_SOURCE,
  createTestDb,
  getJson,
  insertRun,
  startServer,
  testConfig,
  type RunningServer,
} from './helpers';

describe('loadConfig reads the environment it is given', () => {
  it('uses passed values rather than the ambient process environment', () => {
    const config = loadConfig({ PORT: '4321', CPD_FRESHNESS_TTL_SECONDS: '3600' });
    expect(config.port).toBe(4321);
    expect(config.cpdFreshnessTtlSeconds).toBe(3600);
  });

  it('applies defaults for an empty environment', () => {
    const config = loadConfig({});
    expect(config.port).toBe(3001);
    expect(config.host).toBe('127.0.0.1');
    expect(config.cpdFreshnessTtlSeconds).toBeNull();
    expect(config.runStaleSeconds).toBe(900);
    expect(config.busyTimeoutMs).toBe(5000);
  });

  it('trims surrounding whitespace on every value', () => {
    const config = loadConfig({ PORT: '  4321  ', HOST: '  0.0.0.0 ', RUN_STALE_SECONDS: ' 60\n' });
    expect(config.port).toBe(4321);
    expect(config.host).toBe('0.0.0.0');
    expect(config.runStaleSeconds).toBe(60);
  });

  it('treats a blank or whitespace-only value as unset', () => {
    expect(loadConfig({ PORT: '', HOST: '   ' }).port).toBe(3001);
    expect(loadConfig({ PORT: '   ' }).host).toBe('127.0.0.1');
    expect(loadConfig({ CPD_FRESHNESS_TTL_SECONDS: '  ' }).cpdFreshnessTtlSeconds).toBeNull();
  });

  it('rejects values that are not exact integers instead of silently truncating them', () => {
    // parseInt would read these as 12, 1 and 3 respectively.
    for (const value of ['12abc', '1e4', '3.5', '0x10', 'abc', '--5', '1 2']) {
      expect(() => loadConfig({ PORT: value })).toThrow(/PORT/);
    }
  });

  it('rejects ports outside 1..65535', () => {
    for (const value of ['0', '-1', '65536', '99999999999999999999']) {
      expect(() => loadConfig({ PORT: value })).toThrow(/PORT/);
    }
    expect(loadConfig({ PORT: '1' }).port).toBe(1);
    expect(loadConfig({ PORT: '65535' }).port).toBe(65535);
  });

  it('rejects non-finite or out-of-range timeouts and windows', () => {
    expect(() => loadConfig({ CPD_FRESHNESS_TTL_SECONDS: '-1' })).toThrow(
      /CPD_FRESHNESS_TTL_SECONDS/,
    );
    expect(() => loadConfig({ CPD_FRESHNESS_TTL_SECONDS: 'Infinity' })).toThrow(
      /CPD_FRESHNESS_TTL_SECONDS/,
    );
    expect(() => loadConfig({ RUN_STALE_SECONDS: '0' })).toThrow(/RUN_STALE_SECONDS/);
    expect(() => loadConfig({ SQLITE_BUSY_TIMEOUT_MS: '-5' })).toThrow(/SQLITE_BUSY_TIMEOUT_MS/);
    expect(() => loadConfig({ SQLITE_BUSY_TIMEOUT_MS: '99999999' })).toThrow(
      /SQLITE_BUSY_TIMEOUT_MS/,
    );
    expect(loadConfig({ SQLITE_BUSY_TIMEOUT_MS: '0' }).busyTimeoutMs).toBe(0);
  });

  it('resolves a relative database path against the project root', () => {
    const config = loadConfig({ DATABASE_PATH: '  data/custom.sqlite ' });
    expect(config.databasePath.endsWith('/data/custom.sqlite')).toBe(true);
  });

  it('defaults DIST_PATH to dist and resolves custom relative or absolute paths', () => {
    expect(loadConfig({}).distPath.endsWith('/dist')).toBe(true);
    expect(loadConfig({ DIST_PATH: '   ' }).distPath.endsWith('/dist')).toBe(true);
    expect(
      loadConfig({ DIST_PATH: '  data/research/candidate-build ' }).distPath.endsWith(
        '/data/research/candidate-build',
      ),
    ).toBe(true);
    expect(loadConfig({ DIST_PATH: '/tmp/isolated-preview-dist' }).distPath).toBe(
      '/tmp/isolated-preview-dist',
    );
  });

  it('parses REQUIRE_DATA strictly and defaults to false', () => {
    expect(loadConfig({}).requireData).toBe(false);
    expect(loadConfig({ REQUIRE_DATA: '   ' }).requireData).toBe(false);
    expect(loadConfig({ REQUIRE_DATA: 'false' }).requireData).toBe(false);
    expect(loadConfig({ REQUIRE_DATA: '0' }).requireData).toBe(false);
    expect(loadConfig({ REQUIRE_DATA: 'true' }).requireData).toBe(true);
    expect(loadConfig({ REQUIRE_DATA: 'TRUE' }).requireData).toBe(true);
    expect(loadConfig({ REQUIRE_DATA: '1' }).requireData).toBe(true);
    for (const invalid of ['yes', 'no', '2', 'maybe']) {
      expect(() => loadConfig({ REQUIRE_DATA: invalid })).toThrow(/REQUIRE_DATA/);
    }
  });

  it('parses API_RATE_LIMIT_MAX strictly, defaulting to 0 (disabled)', () => {
    expect(loadConfig({}).rateLimitMax).toBe(0);
    expect(loadConfig({ API_RATE_LIMIT_MAX: '   ' }).rateLimitMax).toBe(0);
    expect(loadConfig({ API_RATE_LIMIT_MAX: '0' }).rateLimitMax).toBe(0);
    expect(loadConfig({ API_RATE_LIMIT_MAX: ' 0 ' }).rateLimitMax).toBe(0);
    expect(loadConfig({ API_RATE_LIMIT_MAX: '1200' }).rateLimitMax).toBe(1200);
    expect(() => loadConfig({ API_RATE_LIMIT_MAX: '-1' })).toThrow(/API_RATE_LIMIT_MAX/);
    expect(() => loadConfig({ API_RATE_LIMIT_MAX: '-1200' })).toThrow(/API_RATE_LIMIT_MAX/);
    expect(() => loadConfig({ API_RATE_LIMIT_MAX: 'abc' })).toThrow(/API_RATE_LIMIT_MAX/);
    expect(() => loadConfig({ API_RATE_LIMIT_MAX: '1e4' })).toThrow(/API_RATE_LIMIT_MAX/);
    expect(() => loadConfig({ API_RATE_LIMIT_MAX: '1000001' })).toThrow(/API_RATE_LIMIT_MAX/);
  });
});

describe('.env.example documents every server configuration knob', () => {
  const root = path.resolve(__dirname, '..', '..');
  const configSource = fs.readFileSync(path.join(root, 'server', 'config.ts'), 'utf8');
  const envExample = fs.readFileSync(path.join(root, '.env.example'), 'utf8');

  /** Every variable name server/config.ts reads, derived from its source so new knobs are caught. */
  function readEnvNames(source: string): string[] {
    const names = new Set<string>();
    const helperCall = /\b(?:strFromEnv|intFromEnv|boolFromEnv)\(\s*env\s*,\s*['"]([A-Z][A-Z0-9_]*)['"]/g;
    const propertyAccess = /\benv\.([A-Z][A-Z0-9_]*)\b/g;
    const indexAccess = /\benv\[\s*['"]([A-Z][A-Z0-9_]*)['"]\s*\]/g;
    for (const pattern of [helperCall, propertyAccess, indexAccess]) {
      for (const match of source.matchAll(pattern)) names.add(match[1]);
    }
    return [...names].sort();
  }

  it('finds the knobs the server reads (guards the scanner itself)', () => {
    expect(readEnvNames(configSource)).toEqual(
      expect.arrayContaining([
        'DATABASE_PATH',
        'HOST',
        'PORT',
        'CPD_FRESHNESS_TTL_SECONDS',
        'REQUIRE_DATA',
        'API_RATE_LIMIT_MAX',
      ]),
    );
  });

  it('shows every variable loadConfig reads as an active or commented assignment', () => {
    const missing = readEnvNames(configSource).filter(
      (name) => !new RegExp(`^\\s*#?\\s*${name}=`, 'm').test(envExample),
    );
    expect(missing, `undocumented in .env.example: ${missing.join(', ')}`).toEqual([]);
  });

  it('keeps defaults when .env.example is copied to .env', () => {
    expect(loadConfig(parseDotenv(envExample))).toEqual(loadConfig({}));
  });
});

describe('public run reason allowlist', () => {
  it('passes known safe codes through', () => {
    for (const code of [
      'budget_reached',
      'schema_changed',
      'access_denied',
      'interrupted',
      'request_failed',
      'traversal_complete',
    ]) {
      expect(publicRunReason(code)).toBe(code);
    }
  });

  it('drops anything else, including free text that could carry details', () => {
    expect(publicRunReason(null)).toBeNull();
    expect(publicRunReason('')).toBeNull();
    expect(publicRunReason('Budget_Reached')).toBeNull();
    expect(
      publicRunReason('HTTPError 500 for https://example.invalid/resource?$where=id>123'),
    ).toBeNull();
  });
});

describe('meta never publishes an unrecognized run reason', () => {
  let handle: ReturnType<typeof createTestDb>;
  let server: RunningServer | null = null;

  beforeEach(() => {
    handle = createTestDb();
  });

  afterEach(async () => {
    if (server) await server.close();
    server = null;
    handle.cleanup();
  });

  it('reports null instead of stored free text', async () => {
    // Synthetic ledger row: a hypothetical collector that wrote raw error text.
    insertRun(handle.db, {
      id: 'SYNTH-RUN-LEAKY',
      sourceId: CPD_SOURCE,
      status: 'failed',
      startedAt: '2026-09-19T00:00:00Z',
      finishedAt: '2026-09-19T00:05:00Z',
      reason: 'urlopen error timed out for https://example.invalid/Results?VIN=SYNTHVIN1',
    });
    server = await startServer(handle.db, testConfig(handle.file));
    const { status, body, text } = await getJson(server, '/api/meta');
    expect(status).toBe(200);
    const source = body.sources.find((entry: any) => entry.id === CPD_SOURCE);
    expect(source.latestRun.id).toBe('SYNTH-RUN-LEAKY');
    expect(source.latestRun.status).toBe('failed');
    expect(source.latestRun.reason).toBeNull();
    expect(text).not.toContain('example.invalid');
    expect(text).not.toContain('SYNTHVIN1');
  });

  it('keeps a known safe code', async () => {
    insertRun(handle.db, {
      id: 'SYNTH-RUN-BUDGET',
      sourceId: CPD_SOURCE,
      status: 'partial',
      startedAt: '2026-09-19T00:00:00Z',
      finishedAt: '2026-09-19T00:05:00Z',
      reason: 'budget_reached',
    });
    server = await startServer(handle.db, testConfig(handle.file));
    const { body } = await getJson(server, '/api/meta');
    const source = body.sources.find((entry: any) => entry.id === CPD_SOURCE);
    expect(source.latestRun.reason).toBe('budget_reached');
  });
});
