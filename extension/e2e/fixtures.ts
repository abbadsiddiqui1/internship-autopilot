// Loads the built extension into Chromium, pairs it with the test app (.e2e-ext on port 8767) and
// replays the saved application forms offline (tests/fixtures/forms). Every page also gets a tripwire
// that records any click on a button or link and any submission of the application form, so tests
// can prove the extension never clicks or submits anything.
import { existsSync, readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { type BrowserContext, test as base, chromium, expect, type Page, type Worker } from '@playwright/test'

const HERE = dirname(fileURLToPath(import.meta.url))
export const APP = 'http://127.0.0.1:8767'
export const EXT_ID = 'fdbfibhfiaaonjlakcekcnkogjmlkmhk'
export const FORMS = resolve(HERE, '../../tests/fixtures/forms')
export const GH_URL = 'https://job-boards.greenhouse.io/togetherai/jobs/5267198007'
export const GH_EMBED = 'https://job-boards.greenhouse.io/embed/job_app?for=togetherai&token=5267198007'
export const ASHBY_URL = 'https://jobs.ashbyhq.com/abridge/aab11857-7ed3-4fc5-aab3-35256601117e/application'
export const LEVER_URL = 'https://jobs.lever.co/waabi/480d9d41-33d0-429a-8883-7f9ec305a30f/apply'

// Counts submissions of the application form (any form holding fields the extension filled). Pages
// can submit unrelated forms of their own: Lever's "Apply with LinkedIn" widget submits a hidden form to
// load its button, which is LinkedIn's script, not the application.
const TRIPWIRE = `
(() => {
  window.__ap = { clicks: [], submits: 0, otherForms: [] }
  const count = (f) => {
    if (f && f.querySelector && f.querySelector('[data-autopilot-key]')) window.__ap.submits++
    else window.__ap.otherForms.push((f && f.action) || '')
  }
  document.addEventListener('click', (e) => {
    const t = e.target && e.target.closest && e.target.closest('button, input[type=submit], input[type=button], [role=button], a')
    if (t) window.__ap.clicks.push({ text: (t.textContent || t.value || t.tagName).trim().slice(0, 40), trusted: e.isTrusted, id: t.getAttribute('data-automation-id') })
  }, true)
  document.addEventListener('submit', (e) => count(e.target), true)
  const submit = HTMLFormElement.prototype.submit
  HTMLFormElement.prototype.submit = function () { count(this); return submit.call(this) }
  const requestSubmit = HTMLFormElement.prototype.requestSubmit
  HTMLFormElement.prototype.requestSubmit = function (...a) { count(this); return requestSubmit.apply(this, a) }
})()
`

export const token = () => JSON.parse(readFileSync(resolve(HERE, '../../.e2e-ext/auth.json'), 'utf8')).token as string

export async function appGet<T>(page: Page, path: string): Promise<T> {
  const r = await page.request.get(APP + path, { headers: { 'x-autopilot-token': token() } })
  expect(r.ok(), `${path}: ${r.status()}`).toBeTruthy()
  return r.json()
}

/** Clicks on buttons/links and submissions recorded in a frame, excluding ones the test itself made. */
export async function tripwire(frame: { evaluate: Page['evaluate'] }) {
  return frame.evaluate(() => (window as unknown as { __ap: { clicks: { text: string; trusted: boolean; id: string | null }[]; submits: number } }).__ap)
}

async function pairExtension(context: BrowserContext) {
  const page = await context.newPage()
  const code = (await appGet<{ code: string }>(page, '/api/ext/pairing-code')).code
  await page.goto(`chrome-extension://${EXT_ID}/setup.html`)
  await page.locator('details summary').click()
  await page.fill('#app', APP)
  await page.fill('#code', code)
  await page.click('button[type=submit]')
  await expect(page.locator('#result')).toContainText('Paired')
  await page.close()
}

export const test = base.extend<{ context: BrowserContext; worker: Worker }>({
  // biome-ignore lint: Playwright fixture signature
  context: async ({}, use, testInfo) => {
    // The saved forms are copies of company pages (their scripts included), kept on this Mac and out of
    // the repo. In a fresh clone, capture them first: npm run capture.
    testInfo.skip(!existsSync(FORMS), 'saved application forms not present (run npm run capture)')
    const dist = resolve(HERE, '../dist')
    const context = await chromium.launchPersistentContext('', {
      channel: 'chromium',
      args: [`--disable-extensions-except=${dist}`, `--load-extension=${dist}`],
      viewport: { width: 1280, height: 900 },
    })
    await context.addInitScript(TRIPWIRE)
    // Everything off this Mac comes from the saved forms; anything not in them is aborted. Routes run
    // newest first, so the catch-all abort goes in first and each saved form falls back to it.
    await context.route(/^https?:\/\/(?!127\.0\.0\.1|localhost)/, (route) => route.abort())
    for (const har of ['rippling-overland', 'jazzhr-healthpeak', 'ashby-abridge', 'lever-waabi', 'greenhouse-together-embed', 'greenhouse-together']) {
      await context.routeFromHAR(`${FORMS}/${har}.har.zip`, { url: /^https:\/\//, notFound: 'fallback' })
    }
    await use(context)
    await context.close()
  },
  worker: async ({ context }, use) => {
    const worker = context.serviceWorkers()[0] ?? (await context.waitForEvent('serviceworker'))
    expect(worker.url()).toContain(EXT_ID)
    await pairExtension(context)
    await use(worker)
  },
})

export { expect }
