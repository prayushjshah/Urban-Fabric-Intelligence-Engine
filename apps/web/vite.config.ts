/// <reference types="vitest/config" />
import { fileURLToPath, URL } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const fixtures = fileURLToPath(new URL('../../packages/schema/fixtures', import.meta.url));
// The evidence view reads the committed reports themselves (apps/web/src/evidence): no figure on
// that page is typed in, so the reports are bundled as text at build time.
const reports = fileURLToPath(new URL('../../docs', import.meta.url));

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
      '@fixtures': fixtures,
      '@reports': reports,
    },
  },
  server: { port: 5391, strictPort: true },
  preview: { port: 4391, strictPort: true },
  build: {
    chunkSizeWarningLimit: 1500,
  },
  // MapLibre's worker imports a shared chunk: bundle workers as ES modules.
  worker: { format: 'es' },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.{ts,tsx}'],
  },
});
