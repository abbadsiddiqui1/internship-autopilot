import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { APP, EXT_ID, expect, GH_URL, test, token } from './fixtures'

const OPENED = resolve(dirname(fileURLToPath(import.meta.url)), '../../.e2e-ext/opened.log')
const opened = () => {
  try {
    return readFileSync(OPENED, 'utf8').trim().split('\n').filter(Boolean)
  } catch {
    return []
  }
}

test('an apply session opens the first role; after I submit, Next role opens the next', async ({ context, worker }) => {
  const page = await context.newPage()
  const headers = { 'x-autopilot-token': token() }
  // Earlier tests applied to these roles; start from a clean slate.
  const apps = (await (await page.request.get(`${APP}/api/applications`, { headers })).json()).applications as { id: number; role_id: string }[]
  for (const a of apps.filter((a) => ['e2e-together', 'e2e-waabi', 'e2e-abridge'].includes(a.role_id)))
    await page.request.delete(`${APP}/api/applications/${a.id}`, { headers })
  const before = opened().length
  const start = await page.request.post(`${APP}/api/sessions`, {
    headers: { 'x-autopilot-token': token() },
    data: { role_ids: ['e2e-together', 'e2e-waabi', 'e2e-abridge'] },
  })
  expect(start.ok()).toBeTruthy()
  expect(opened().slice(before)).toEqual([GH_URL]) // the app opened the first role

  // Chrome shows it; the extension fills it; I submit; the confirmation page appears.
  await context.route(`${GH_URL}/confirmation`, (route) =>
    route.fulfill({ contentType: 'text/html', body: '<html><body><h1>Thank you for applying.</h1></body></html>' }),
  )
  await page.goto(GH_URL)
  await expect(page.locator('#autopilot-pill')).toContainText(/filled/, { timeout: 45_000 })
  await page.getByRole('button', { name: /submit application/i }).click()
  await page.goto(`${GH_URL}/confirmation`)
  await expect(page.locator('#autopilot-pill')).toContainText('Next role in the side panel (2 left)', { timeout: 15_000 })

  // The side panel offers Next role; it opens the second role.
  const tabId = await worker.evaluate(async () => (await chrome.tabs.query({ url: 'https://job-boards.greenhouse.io/*' }))[0].id)
  const panel = await context.newPage()
  await panel.addInitScript((id) => {
    chrome.tabs.query = (async () => [{ id }]) as unknown as typeof chrome.tabs.query
  }, tabId)
  await panel.goto(`chrome-extension://${EXT_ID}/sidepanel.html`)
  await expect(panel.getByText('Logged as Applied in the app')).toBeVisible()
  await panel.getByRole('button', { name: 'Next role (2 left)' }).click()
  await expect.poll(() => opened().slice(before)).toEqual([GH_URL, 'https://jobs.lever.co/waabi/480d9d41-33d0-429a-8883-7f9ec305a30f/apply'])
  const cur = await (await page.request.get(`${APP}/api/sessions/current`, { headers: { 'x-autopilot-token': token() } })).json()
  expect([cur.session.current.id, cur.session.applied, cur.session.left]).toEqual(['e2e-waabi', 1, 1])
})
