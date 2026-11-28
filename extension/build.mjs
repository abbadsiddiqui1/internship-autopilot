// Bundles the extension into dist/ (load it in Chrome with "Load unpacked" → extension/dist).
import { cpSync, mkdirSync, rmSync } from 'node:fs'
import { build } from 'esbuild'

rmSync('dist', { recursive: true, force: true })
mkdirSync('dist')
await build({
  entryPoints: ['src/background.ts', 'src/content.ts', 'src/page.ts', 'src/sidepanel.ts', 'src/setup.ts', 'src/simplify.ts', 'src/simplify-main.ts'],
  outdir: 'dist',
  bundle: true,
  format: 'iife',
  target: 'chrome116',
  logLevel: 'warning',
})
cpSync('public', 'dist', { recursive: true })
console.log('built extension/dist')
