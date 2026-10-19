/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { readFileSync } from 'node:fs'
import { defineConfig } from 'vite'

// The built app is served by FastAPI at http://localhost:8765; `npm run dev` proxies /api there.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    // The API wants the app's token (SPEC §15.2); in dev the proxy adds it from data/auth.json.
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8765',
        configure: (proxy) => {
          proxy.on('proxyReq', (req) => {
            req.removeHeader('origin')
            try {
              req.setHeader('x-autopilot-token', JSON.parse(readFileSync(new URL('../data/auth.json', import.meta.url), 'utf8')).token)
            } catch {
              // no token yet: the server creates it on first start
            }
          })
        },
      },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test-setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
  },
})
