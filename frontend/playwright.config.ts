import { defineConfig } from '@playwright/test'

// Browsers live in node_modules (installed with PLAYWRIGHT_BROWSERS_PATH=0), not ~/Library/Caches.
process.env.PLAYWRIGHT_BROWSERS_PATH = '0'

export default defineConfig({
  testDir: './e2e',
  workers: 1,
  timeout: 60_000,
  use: { baseURL: 'http://127.0.0.1:8766', viewport: { width: 1440, height: 900 } },
  webServer: {
    command: 'cd .. && uv run python scripts/e2e_env.py && INTERN_CONFIG=.e2e/config.yaml uv run intern serve',
    url: 'http://127.0.0.1:8766/api/status',
    reuseExistingServer: false,
    timeout: 120_000,
  },
})
