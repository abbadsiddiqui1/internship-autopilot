import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig } from '@playwright/test'

// Reuse the Chromium the frontend tests installed (same Playwright version).
process.env.PLAYWRIGHT_BROWSERS_PATH ??= resolve(dirname(fileURLToPath(import.meta.url)), '../frontend/node_modules/playwright-core/.local-browsers')

export default defineConfig({
  testDir: './e2e',
  workers: 1,
  timeout: 90_000,
  webServer: {
    command: 'cd .. && uv run python scripts/ext_e2e_env.py && INTERN_CONFIG=.e2e-ext/config.yaml uv run intern serve',
    url: 'http://127.0.0.1:8767/',
    reuseExistingServer: false,
    timeout: 120_000,
  },
})
