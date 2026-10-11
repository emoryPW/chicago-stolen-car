import 'dotenv/config';
import { createApp } from './app';
import { loadConfig, preflightProduction } from './config';
import { openDatabase } from './db';

const config = loadConfig();
preflightProduction(config);
// Creates the schema when the database file is absent; an empty database stays empty
// (no demo rows) and the API reports not_imported coverage honestly.
const db = openDatabase(config.databasePath, config.busyTimeoutMs);
const app = createApp(db, config);

const server = app.listen(config.port, config.host, () => {
  console.log(`[api] listening on http://${config.host}:${config.port}`);
  console.log(`[api] database ${config.databasePath}`);
});

let shuttingDown = false;
function shutdown(signal: string): void {
  if (shuttingDown) return;
  shuttingDown = true;
  console.log(`[api] ${signal} received, shutting down`);
  const timer = setTimeout(() => {
    console.error('[api] shutdown timed out, forcing exit');
    try {
      db.close();
    } catch {
      /* ignore */
    }
    process.exit(1);
  }, 5000);
  timer.unref();

  server.close((err) => {
    clearTimeout(timer);
    try {
      db.close();
    } catch {
      /* ignore */
    }
    if (err) {
      console.error('[api] error during shutdown:', err.name);
      process.exit(1);
    }
    process.exit(0);
  });
}

process.on('SIGINT', () => shutdown('SIGINT'));
process.on('SIGTERM', () => shutdown('SIGTERM'));
