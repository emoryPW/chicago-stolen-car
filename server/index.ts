import 'dotenv/config';
import { createApp } from './app';
import { loadConfig } from './config';
import { openDatabase } from './db';

const config = loadConfig();
// Creates the schema when the database file is absent; an empty database stays empty
// (no demo rows) and the API reports not_imported coverage honestly.
const db = openDatabase(config.databasePath, config.busyTimeoutMs);
const app = createApp(db, config);

const server = app.listen(config.port, config.host, () => {
  console.log(`[api] listening on http://${config.host}:${config.port}`);
  console.log(`[api] database ${config.databasePath}`);
});

function shutdown(signal: string): void {
  console.log(`[api] ${signal} received, shutting down`);
  server.close(() => {
    db.close();
    process.exit(0);
  });
}

process.on('SIGINT', () => shutdown('SIGINT'));
process.on('SIGTERM', () => shutdown('SIGTERM'));
