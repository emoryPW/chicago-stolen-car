import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

// Dev: Vite on 5173 proxies /api to the Express API on 3001 (docs/API.md § Runtime).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target: 'http://localhost:3001',
        changeOrigin: false,
      },
    },
  },
  preview: { port: 4173 },
  build: {
    outDir: 'dist',
    sourcemap: false,
  },
  test: {
    // Frontend unit tests cover pure helpers only; no DOM environment dependency.
    // Backend suites under tests/ (tests/server/**) run in the same node environment —
    // they were silently skipped while `include` listed src/ only.
    environment: 'node',
    include: ['src/**/*.test.ts', 'tests/**/*.test.ts', 'server/**/*.test.ts'],
    exclude: ['node_modules/**', 'dist/**', 'tests/e2e/**'],
  },
});
