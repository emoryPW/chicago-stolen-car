#!/usr/bin/env node
/**
 * Chicago Vehicle Atlas — release smoke test runner.
 *
 * Usage:
 *   node scripts/smoke-release.mjs
 *   node scripts/smoke-release.mjs --base-url http://127.0.0.1:3001
 *   node scripts/smoke-release.mjs --dist-path dist --db-path data/research/release-2026-10-11/preview.sqlite
 *
 * Verifies:
 * 1. GET /api/health returns 200 and { ok: true }.
 * 2. GET /api/ready returns 200 with all checks true against populated data and built UI.
 * 3. Security headers (CSP, X-Content-Type-Options: nosniff, X-Frame-Options: DENY, Referrer-Policy).
 * 4. Cache-Control policy: no-store on /api responses.
 * 5. Built UI delivery: GET / returns 200 HTML with early-theme script and root element.
 * 6. Private path protection and unknown route 404s (/data, /server, /shared, /.env, /api/unknown).
 * 7. Empty development database vs strict production startup (REQUIRE_DATA=true).
 * 8. Clean signal handling and shutdown on SIGTERM (exit code 0).
 *
 * Only synthetic databases and local ports are used during autonomous runs.
 */

import { spawn } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { DatabaseSync } from 'node:sqlite';

const here = path.dirname(fileURLToPath(import.meta.url));
const projectRoot = path.resolve(here, '..');
const schemaPath = path.join(projectRoot, 'shared', 'schema.sql');

let terminationSignal = null;
const abortController = new AbortController();
const activeOwnedChildren = new Set();
const activeTempDirs = new Set();
let firstFetchExecuted = false;

function signalExitCode(sig) {
  if (sig === 'SIGTERM') return 143;
  if (sig === 'SIGINT') return 130;
  return 1;
}

function handleTerminationSignal(sig) {
  if (terminationSignal) return;
  terminationSignal = sig;
  const err = new SmokeError('signal', `Smoke runner interrupted by ${sig}`);
  err.isTermination = true;
  err.signal = sig;
  abortController.abort(err);
}

process.on('SIGTERM', () => handleTerminationSignal('SIGTERM'));
process.on('SIGINT', () => handleTerminationSignal('SIGINT'));

class SmokeError extends Error {
  constructor(step, message) {
    super(`[${step}] ${message}`);
    this.name = 'SmokeError';
    this.step = step;
  }
}

function log(step, msg) {
  console.log(`[smoke] [${step}] ${msg}`);
}

function fail(step, msg) {
  throw new SmokeError(step, msg);
}

function checkNotAborted() {
  if (abortController.signal.aborted) {
    throw (
      abortController.signal.reason ||
      new SmokeError('signal', `Smoke runner interrupted by ${terminationSignal || 'signal'}`)
    );
  }
}

function raceWithAbort(promise) {
  if (abortController.signal.aborted) {
    return Promise.reject(
      abortController.signal.reason ||
      new SmokeError('signal', `Smoke runner interrupted by ${terminationSignal || 'signal'}`)
    );
  }
  return new Promise((resolve, reject) => {
    const onAbort = () => {
      reject(
        abortController.signal.reason ||
        new SmokeError('signal', `Smoke runner interrupted by ${terminationSignal || 'signal'}`)
      );
    };
    abortController.signal.addEventListener('abort', onAbort, { once: true });
    promise.then(
      (val) => {
        abortController.signal.removeEventListener('abort', onAbort);
        resolve(val);
      },
      (err) => {
        abortController.signal.removeEventListener('abort', onAbort);
        reject(err);
      }
    );
  });
}

function sleep(ms) {
  return new Promise((resolve, reject) => {
    if (abortController.signal.aborted) {
      return reject(
        abortController.signal.reason ||
        new SmokeError('signal', `Smoke runner interrupted by ${terminationSignal || 'signal'}`)
      );
    }
    const timer = setTimeout(() => {
      abortController.signal.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      reject(
        abortController.signal.reason ||
        new SmokeError('signal', `Smoke runner interrupted by ${terminationSignal || 'signal'}`)
      );
    };
    abortController.signal.addEventListener('abort', onAbort, { once: true });
  });
}

function createTrackedTempDir(prefix) {
  checkNotAborted();
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), prefix));
  activeTempDirs.add(dir);
  return dir;
}

function removeTrackedTempDir(dir) {
  if (!dir) return;
  try {
    fs.rmSync(dir, { recursive: true, force: true });
  } catch {
    /* ignore cleanup errors */
  } finally {
    activeTempDirs.delete(dir);
  }
}

async function cleanupAllOwnedResources() {
  for (const child of Array.from(activeOwnedChildren)) {
    await stopChildProcess(child);
  }
  for (const dir of Array.from(activeTempDirs)) {
    removeTrackedTempDir(dir);
  }
}

/**
 * Allocates an unoccupied ephemeral port dynamically.
 */
async function getAvailablePort() {
  checkNotAborted();
  return raceWithAbort(
    new Promise((resolve, reject) => {
      const srv = net.createServer();
      srv.unref();
      srv.on('error', reject);
      srv.listen(0, '127.0.0.1', () => {
        const { port } = srv.address();
        srv.close((err) => {
          if (err) reject(err);
          else resolve(String(port));
        });
      });
    })
  );
}

/**
 * Spawns an owned child server process and waits for trusted listen confirmation
 * from the child's own stdout stream before proceeding to any HTTP gates.
 * Fails immediately if the child exits, errors, or hits EADDRINUSE before listening.
 */
async function startOwnedServer({ env, cwd = projectRoot, timeoutMs = 15000 }) {
  checkNotAborted();
  const host = env.HOST || '127.0.0.1';
  const port = String(env.PORT);
  const expectedSignal = `[api] listening on http://${host}:${port}`;

  const child = spawn(
    'node',
    ['--import', 'tsx', 'server/index.ts'],
    {
      cwd,
      env,
      stdio: ['ignore', 'pipe', 'pipe'],
    }
  );

  activeOwnedChildren.add(child);
  child.once('close', () => activeOwnedChildren.delete(child));

  let stdoutText = '';
  let stderrText = '';

  try {
    await new Promise((resolve, reject) => {
      let settled = false;

      const onAbort = () => {
        if (!settled) {
          settled = true;
          clearTimeout(timer);
          reject(
            abortController.signal.reason ||
            new SmokeError('startup', `Startup cancelled by ${terminationSignal || 'signal'}`)
          );
        }
      };
      abortController.signal.addEventListener('abort', onAbort, { once: true });

      const timer = setTimeout(() => {
        if (!settled) {
          settled = true;
          abortController.signal.removeEventListener('abort', onAbort);
          reject(
            new SmokeError(
              'startup',
              `Child server failed to emit listen confirmation within ${timeoutMs}ms on ${host}:${port}. stderr: ${stderrText.trim()}`
            )
          );
        }
      }, timeoutMs);

      child.on('close', (code, signal) => {
        if (!settled) {
          settled = true;
          clearTimeout(timer);
          abortController.signal.removeEventListener('abort', onAbort);
          reject(
            new SmokeError(
              'startup',
              `Child server exited prematurely before listening on ${host}:${port} (code=${code}, signal=${signal}). stderr: ${stderrText.trim()}`
            )
          );
        }
      });

      child.on('error', (err) => {
        if (!settled) {
          settled = true;
          clearTimeout(timer);
          abortController.signal.removeEventListener('abort', onAbort);
          reject(new SmokeError('startup', `Failed to spawn child server: ${err.message}`));
        }
      });

      child.stdout.on('data', (d) => {
        stdoutText += d.toString();
        if (!settled && stdoutText.includes(expectedSignal)) {
          settled = true;
          clearTimeout(timer);
          abortController.signal.removeEventListener('abort', onAbort);
          resolve();
        }
      });

      child.stderr.on('data', (d) => {
        const s = d.toString();
        stderrText += s;
        if (!s.includes('ExperimentalWarning')) {
          process.stderr.write(s);
        }
      });
    });

    checkNotAborted();
    log('startup', `Owned server (pid=${child.pid}) listening on http://${host}:${port}`);
    return child;
  } catch (err) {
    await stopChildProcess(child);
    throw err;
  }
}

/**
 * Bounded graceful termination of a specific child process: sends SIGTERM,
 * waits for graceful exit, then forces SIGKILL only on the target PID if needed.
 * Never performs blanket or pattern kills.
 */
async function stopChildProcess(child, { graceMs = 4000 } = {}) {
  if (!child) return;
  activeOwnedChildren.delete(child);
  if (child.exitCode !== null || child.signalCode !== null) return;
  const pid = child.pid;
  if (!pid) return;

  try {
    child.kill('SIGTERM');
  } catch {
    return;
  }

  const exited = await new Promise((resolve) => {
    if (child.exitCode !== null || child.signalCode !== null) {
      return resolve(true);
    }
    let done = false;
    const timer = setTimeout(() => {
      if (!done) {
        done = true;
        resolve(false);
      }
    }, graceMs);

    child.once('close', () => {
      if (!done) {
        done = true;
        clearTimeout(timer);
        resolve(true);
      }
    });
  });

  if (!exited && (child.exitCode === null && child.signalCode === null)) {
    try {
      process.kill(pid, 'SIGKILL');
    } catch {
      /* process may have exited concurrently */
    }
    await new Promise((resolve) => {
      if (child.exitCode !== null || child.signalCode !== null) return resolve();
      const fallbackTimer = setTimeout(resolve, 1000);
      child.once('close', () => {
        clearTimeout(fallbackTimer);
        resolve();
      });
    });
  }
}

function parseArgs(args) {
  const result = {
    baseUrl: process.env.BASE_URL || null,
    distPath: process.env.DIST_PATH || null,
    dbPath: process.env.DATABASE_PATH || null,
    port: process.env.SMOKE_PORT || null,
  };
  for (let i = 0; i < args.length; i++) {
    if (args[i] === '--base-url' && args[i + 1]) result.baseUrl = args[++i];
    if (args[i] === '--dist-path' && args[i + 1]) result.distPath = args[++i];
    if (args[i] === '--db-path' && args[i + 1]) result.dbPath = args[++i];
    if (args[i] === '--port' && args[i + 1]) result.port = args[++i];
  }
  return result;
}

function createSyntheticDb(dbPath, { seedEvent = true } = {}) {
  checkNotAborted();
  fs.mkdirSync(path.dirname(dbPath), { recursive: true });
  if (fs.existsSync(dbPath)) fs.unlinkSync(dbPath);
  const db = new DatabaseSync(dbPath);
  db.exec('PRAGMA journal_mode = WAL');
  db.exec('PRAGMA foreign_keys = ON');
  db.exec(fs.readFileSync(schemaPath, 'utf8'));
  db.prepare("INSERT OR IGNORE INTO schema_meta (key, value) VALUES ('public_id_salt', ?)").run(
    crypto.randomBytes(24).toString('hex')
  );

  if (seedEvent) {
    db.prepare(`
      INSERT INTO events (
        public_id, source_id, source_row_key, record_type, occurred_at, occurred_date,
        block, block_key, latitude, longitude, location_method, description,
        first_seen_at, last_seen_at
      ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    `).run(
      'synth-smoke-event-id-01',
      'chicago-crimes',
      'SYNTH-SMOKE-ROW-1',
      'STLVEH',
      '2026-09-15T12:00:00',
      '2026-09-15',
      '001XX N STATE ST',
      '100 N STATE ST',
      41.8840,
      -87.6278,
      'source',
      'MOTOR VEHICLE THEFT',
      '2026-09-20T00:00:00Z',
      '2026-09-20T00:00:00Z'
    );
  }
  db.close();
}

async function abortableFetch(url, options = {}) {
  checkNotAborted();
  const delayMs = Number(process.env.SMOKE_FETCH_DELAY_MS || 0);
  if (!firstFetchExecuted && delayMs > 0) {
    firstFetchExecuted = true;
    await sleep(delayMs);
    checkNotAborted();
  }
  return raceWithAbort(fetch(url, { ...options, signal: abortController.signal }));
}

async function fetchWithRetry(url, options = {}, maxRetries = 20, delayMs = 250) {
  for (let i = 0; i < maxRetries; i++) {
    checkNotAborted();
    try {
      return await abortableFetch(url, options);
    } catch (err) {
      checkNotAborted();
      if (i === maxRetries - 1) throw err;
      await sleep(delayMs);
    }
  }
}

function assertChildAlive(child, step) {
  if (!child) return;
  if (child.exitCode !== null || child.signalCode !== null) {
    fail(
      step,
      `Child server exited prematurely during ${step} (code=${child.exitCode}, signal=${child.signalCode})`
    );
  }
}

async function verifyServerEndpoints(baseUrl, child = null) {
  checkNotAborted();
  assertChildAlive(child, 'health');
  log('health', `Checking GET ${baseUrl}/api/health`);
  const healthRes = await fetchWithRetry(`${baseUrl}/api/health`);
  checkNotAborted();
  if (healthRes.status !== 200) fail('health', `Expected 200, got ${healthRes.status}`);
  const healthJson = await raceWithAbort(healthRes.json());
  if (!healthJson.ok) fail('health', 'Expected ok: true in response');
  assertChildAlive(child, 'health');

  checkNotAborted();
  assertChildAlive(child, 'ready');
  log('ready', `Checking GET ${baseUrl}/api/ready`);
  const readyRes = await abortableFetch(`${baseUrl}/api/ready`);
  checkNotAborted();
  if (readyRes.status !== 200) fail('ready', `Expected 200, got ${readyRes.status}`);
  const readyJson = await raceWithAbort(readyRes.json());
  if (!readyJson.ok || !readyJson.checks?.database || !readyJson.checks?.schema || !readyJson.checks?.client || !readyJson.checks?.data) {
    fail('ready', `Readiness checks incomplete: ${JSON.stringify(readyJson)}`);
  }
  assertChildAlive(child, 'ready');

  checkNotAborted();
  assertChildAlive(child, 'headers');
  log('headers', 'Checking security and cache headers on /api/summary');
  const sumRes = await abortableFetch(`${baseUrl}/api/summary`);
  checkNotAborted();
  if (sumRes.status !== 200) fail('headers', `Expected 200, got ${sumRes.status}`);
  const cacheControl = sumRes.headers.get('cache-control');
  if (cacheControl !== 'no-store') fail('headers', `Expected Cache-Control: no-store, got ${cacheControl}`);
  const xcto = sumRes.headers.get('x-content-type-options');
  if (xcto !== 'nosniff') fail('headers', `Expected nosniff, got ${xcto}`);
  const xfo = sumRes.headers.get('x-frame-options');
  if (xfo !== 'DENY') fail('headers', `Expected DENY, got ${xfo}`);
  const refPol = sumRes.headers.get('referrer-policy');
  if (refPol !== 'strict-origin-when-cross-origin') {
    fail('headers', `Expected Referrer-Policy: strict-origin-when-cross-origin, got ${refPol}`);
  }
  const csp = sumRes.headers.get('content-security-policy');
  const expectedThemeHash = "'sha256-rs+++hLvipMu7nOm81P28dogBjtGvQUsEtealVIspYQ='";
  if (!csp || !csp.includes("default-src 'self'") || !csp.includes(expectedThemeHash)) {
    fail('headers', `Expected CSP with theme script hash, got ${csp}`);
  }
  assertChildAlive(child, 'headers');

  checkNotAborted();
  assertChildAlive(child, 'ui');
  log('ui', `Checking GET ${baseUrl}/ for built UI`);
  const uiRes = await abortableFetch(`${baseUrl}/`);
  checkNotAborted();
  if (uiRes.status !== 200) fail('ui', `Expected 200, got ${uiRes.status}`);
  const uiCache = uiRes.headers.get('cache-control');
  if (!uiCache || !uiCache.includes('no-cache')) {
    fail('ui', `Expected HTML Cache-Control to include no-cache, got ${uiCache}`);
  }
  const uiHtml = await raceWithAbort(uiRes.text());
  if (!uiHtml.includes('<div id="root"></div>') || !uiHtml.includes('cva.theme')) {
    fail('ui', 'UI HTML missing root container or early theme script');
  }
  assertChildAlive(child, 'ui');

  checkNotAborted();
  const assetMatch = uiHtml.match(/\/assets\/[A-Za-z0-9._-]+-[A-Za-z0-9_-]{6,}\.(?:js|css)/);
  if (assetMatch) {
    const assetPath = assetMatch[0];
    log('asset-cache', `Checking fingerprinted asset ${assetPath} immutable caching`);
    const assetRes = await abortableFetch(`${baseUrl}${assetPath}`);
    checkNotAborted();
    if (assetRes.status !== 200) fail('asset-cache', `Expected 200 for ${assetPath}, got ${assetRes.status}`);
    const assetCache = assetRes.headers.get('cache-control') || '';
    if (!assetCache.includes('immutable') || !assetCache.includes('max-age=31536000')) {
      fail('asset-cache', `Expected immutable cache header for ${assetPath}, got ${assetCache}`);
    }
  }

  checkNotAborted();
  assertChildAlive(child, 'assets-404');
  log('assets-404', 'Checking missing asset paths return actual 404 rather than SPA fallback');
  const missingAssetRes = await abortableFetch(`${baseUrl}/assets/nonexistent-file.js`);
  checkNotAborted();
  if (missingAssetRes.status !== 404) fail('assets-404', `Expected 404, got ${missingAssetRes.status}`);
  const missingFileRes = await abortableFetch(`${baseUrl}/nonexistent.png`);
  checkNotAborted();
  if (missingFileRes.status !== 404) fail('assets-404', `Expected 404 for missing image, got ${missingFileRes.status}`);

  checkNotAborted();
  assertChildAlive(child, '404-api');
  log('404-api', 'Checking unknown API endpoint returns 404');
  const unknownApiRes = await abortableFetch(`${baseUrl}/api/nonexistent-route-xyz`);
  checkNotAborted();
  if (unknownApiRes.status !== 404) fail('404-api', `Expected 404, got ${unknownApiRes.status}`);

  checkNotAborted();
  assertChildAlive(child, '404-private');
  log('404-private', 'Checking private project paths return 404');
  for (const privPath of ['/data/vehicles.sqlite', '/server/index.ts', '/shared/schema.sql', '/.env']) {
    checkNotAborted();
    const res = await abortableFetch(`${baseUrl}${privPath}`);
    checkNotAborted();
    if (res.status !== 404) fail('404-private', `Path ${privPath} returned status ${res.status}, expected 404`);
  }
  assertChildAlive(child, 'complete');
}

async function testEmptyDevVsStrictData(distPath) {
  checkNotAborted();
  const tmpDir = createTrackedTempDir('cva-smoke-strict-');
  let devChild = null;

  try {
    const missingDb = path.join(tmpDir, 'missing', 'vehicles.sqlite');
    const emptyDb = path.join(tmpDir, 'empty.sqlite');
    createSyntheticDb(emptyDb, { seedEvent: false });

    // 0. Strict mode with missing DB must fail preflight without creating the DB
    log('missing-guard', 'Verifying REQUIRE_DATA=true rejects missing database without creating files');
    const missingPort = await getAvailablePort();
    const missingChild = spawn(
      'node',
      ['--import', 'tsx', 'server/index.ts'],
      {
        cwd: projectRoot,
        env: {
          ...process.env,
          HOST: '127.0.0.1',
          PORT: missingPort,
          DATABASE_PATH: missingDb,
          DIST_PATH: distPath,
          REQUIRE_DATA: 'true',
        },
        stdio: ['ignore', 'pipe', 'pipe'],
      }
    );
    activeOwnedChildren.add(missingChild);
    missingChild.once('close', () => activeOwnedChildren.delete(missingChild));

    let missingExit;
    try {
      missingExit = await raceWithAbort(
        new Promise((resolve) => missingChild.on('close', resolve))
      );
    } finally {
      await stopChildProcess(missingChild);
    }
    checkNotAborted();
    if (missingExit === 0 || fs.existsSync(missingDb)) {
      fail('missing-guard', `Expected missing DB to be rejected without file creation (exit=${missingExit})`);
    }
    log('missing-guard', 'Missing database cleanly rejected without creating file');

    // 1. Strict mode with empty DB must fail preflight
    log('strict-guard', 'Verifying REQUIRE_DATA=true rejects empty database on startup');
    const strictPort = await getAvailablePort();
    const failedChild = spawn(
      'node',
      ['--import', 'tsx', 'server/index.ts'],
      {
        cwd: projectRoot,
        env: {
          ...process.env,
          HOST: '127.0.0.1',
          PORT: strictPort,
          DATABASE_PATH: emptyDb,
          DIST_PATH: distPath,
          REQUIRE_DATA: 'true',
        },
        stdio: ['ignore', 'pipe', 'pipe'],
      }
    );
    activeOwnedChildren.add(failedChild);
    failedChild.once('close', () => activeOwnedChildren.delete(failedChild));

    let stderrOutput = '';
    failedChild.stderr.on('data', (d) => { stderrOutput += d.toString(); });

    let exitCode;
    try {
      exitCode = await raceWithAbort(
        new Promise((resolve) => failedChild.on('close', resolve))
      );
    } finally {
      await stopChildProcess(failedChild);
    }
    checkNotAborted();
    if (exitCode === 0) {
      fail('strict-guard', 'Expected server to exit non-zero with empty DB and REQUIRE_DATA=true');
    }
    if (!stderrOutput.includes('Production startup preflight failed:')) {
      fail('strict-guard', `Unexpected error message: ${stderrOutput}`);
    }
    log('strict-guard', 'Empty database cleanly rejected by preflight');

    // 2. Development mode (REQUIRE_DATA=false) starts cleanly on empty DB
    log('dev-empty', 'Verifying REQUIRE_DATA=false permits empty database for local dev');
    const devPort = await getAvailablePort();
    devChild = await startOwnedServer({
      env: {
        ...process.env,
        HOST: '127.0.0.1',
        PORT: devPort,
        DATABASE_PATH: emptyDb,
        DIST_PATH: distPath,
        REQUIRE_DATA: 'false',
      },
    });

    const readyRes = await fetchWithRetry(`http://127.0.0.1:${devPort}/api/ready`);
    const readyJson = await raceWithAbort(readyRes.json());
    if (readyRes.status !== 200 || !readyJson.ok) {
      fail('dev-empty', `Expected 200 ok for dev empty DB, got status ${readyRes.status}: ${JSON.stringify(readyJson)}`);
    }
  } finally {
    if (devChild) await stopChildProcess(devChild);
    removeTrackedTempDir(tmpDir);
  }
  log('dev-empty', 'Dev empty DB verified');
}

async function testSignalHandling(distPath) {
  checkNotAborted();
  log('signal', 'Testing clean SIGTERM shutdown');
  const tmpDir = createTrackedTempDir('cva-smoke-signal-');
  const synthDb = path.join(tmpDir, 'signal.sqlite');
  createSyntheticDb(synthDb, { seedEvent: true });

  let child = null;
  try {
    const signalPort = await getAvailablePort();
    child = await startOwnedServer({
      env: {
        ...process.env,
        HOST: '127.0.0.1',
        PORT: signalPort,
        DATABASE_PATH: synthDb,
        DIST_PATH: distPath,
        REQUIRE_DATA: 'true',
      },
    });

    const health = await fetchWithRetry(`http://127.0.0.1:${signalPort}/api/health`);
    if (health.status !== 200) fail('signal', `Server failed to start, status ${health.status}`);

    // Send SIGTERM
    child.kill('SIGTERM');
    const exitCode = await raceWithAbort(
      new Promise((resolve) => {
        const timeout = setTimeout(() => {
          child.kill('SIGKILL');
          resolve(-1);
        }, 6000);
        child.on('close', (code) => {
          clearTimeout(timeout);
          resolve(code);
        });
      })
    );

    if (exitCode !== 0) {
      fail('signal', `Server did not exit with code 0 on SIGTERM (got ${exitCode})`);
    }
    log('signal', 'SIGTERM clean shutdown verified (exit code 0)');
  } finally {
    if (child) await stopChildProcess(child);
    removeTrackedTempDir(tmpDir);
  }
}

async function main() {
  const args = parseArgs(process.argv.slice(2));

  // Determine dist path for client files
  const distCandidate = args.distPath || (
    fs.existsSync(path.join(projectRoot, 'data/research/release-2026-10-11/build/index.html'))
      ? path.join(projectRoot, 'data/research/release-2026-10-11/build')
      : path.join(projectRoot, 'dist')
  );

  if (args.baseUrl) {
    // External running server mode (e.g. Docker container or preview server)
    log('mode', `Testing running server at ${args.baseUrl} (external target mode; child ownership cannot be proven)`);
    await verifyServerEndpoints(args.baseUrl);
    log('complete', `All endpoints and headers verified against external target ${args.baseUrl}`);
    return;
  }

  // Self-contained ephemeral smoke suite
  log('mode', 'Running self-contained smoke suite with synthetic data and ephemeral server');
  if (!fs.existsSync(path.join(distCandidate, 'index.html'))) {
    fail('dist', `Built client not found at ${distCandidate}. Run npm run build or provide --dist-path.`);
  }

  const tmpDir = createTrackedTempDir('cva-smoke-full-');
  const synthDb = path.join(tmpDir, 'vehicles.sqlite');
  createSyntheticDb(synthDb, { seedEvent: true });

  const port = args.port || (await getAvailablePort());
  let serverChild = null;

  try {
    serverChild = await startOwnedServer({
      env: {
        ...process.env,
        HOST: '127.0.0.1',
        PORT: port,
        DATABASE_PATH: synthDb,
        DIST_PATH: distCandidate,
        REQUIRE_DATA: 'true',
      },
    });

    const baseUrl = `http://127.0.0.1:${port}`;
    await verifyServerEndpoints(baseUrl, serverChild);
    log('suite', 'Endpoint checks passed against ephemeral server');
  } finally {
    if (serverChild) await stopChildProcess(serverChild);
    removeTrackedTempDir(tmpDir);
  }

  // Preflight and signal handling checks
  await testEmptyDevVsStrictData(distCandidate);
  await testSignalHandling(distCandidate);

  log('summary', 'Release smoke test completed successfully. All gates passed.');
}

main()
  .then(async () => {
    await cleanupAllOwnedResources();
    if (terminationSignal) {
      const code = signalExitCode(terminationSignal);
      console.error(`[smoke] Interrupted by ${terminationSignal}`);
      process.exit(code);
    }
    process.exit(0);
  })
  .catch(async (err) => {
    await cleanupAllOwnedResources();
    if (terminationSignal) {
      const code = signalExitCode(terminationSignal);
      console.error(`[smoke] Interrupted by ${terminationSignal}: ${err.message || err}`);
      process.exit(code);
    }
    if (err instanceof SmokeError) {
      console.error(`[smoke] FAILED: ${err.message}`);
    } else {
      console.error('[smoke] Unhandled failure:', err);
    }
    process.exit(1);
  });
