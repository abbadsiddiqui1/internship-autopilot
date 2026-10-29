import { expect, test, type Page } from '@playwright/test'

async function counts(page: Page): Promise<{ easy: number; other: number }> {
  const text = (await page.getByTestId('counts').textContent()) ?? ''
  const m = text.replace(/,/g, '').match(/Easy apply (\d+) · Everything else (\d+)/)
  if (!m) throw new Error(`unexpected counts text: ${text}`)
  return { easy: Number(m[1]), other: Number(m[2]) }
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => localStorage.clear())
  await page.goto('/#roles')
  await expect(page.getByTestId('role-row').first()).toBeVisible()
})

test('Easy apply section renders above Everything else', async ({ page }) => {
  await page.getByLabel('Search roles').fill('Zzsynthetic Co 00')
  const easy = page.getByTestId('section-easy')
  const other = page.getByTestId('section-other')
  await expect(easy).toBeVisible()
  await expect(other).toBeVisible()
  const [e, o] = [await easy.boundingBox(), await other.boundingBox()]
  expect(e!.y).toBeLessThan(o!.y)
  // every row between the two headers is an Easy apply system
  const firstRow = page.getByTestId('role-row').first()
  await expect(firstRow).toContainText('Lever')
  expect((await firstRow.boundingBox())!.y).toBeLessThan(o!.y)
})

test('filters change counts', async ({ page }) => {
  const all = await counts(page)
  expect(all.easy).toBeGreaterThan(0)
  await page.getByRole('button', { name: 'Remote', exact: true }).click()
  const remote = await counts(page)
  expect(remote.easy + remote.other).toBeLessThan(all.easy + all.other)
  await page.getByRole('button', { name: 'Quant', exact: true }).click()
  const quantRemote = await counts(page)
  expect(quantRemote.easy + quantRemote.other).toBeLessThan(remote.easy + remote.other)
  await page.getByRole('button', { name: 'Reset' }).click()
  expect(await counts(page)).toEqual(all)
  await page.getByLabel('Degree').selectOption('any')
  const anyDegree = await counts(page)
  expect(anyDegree.easy + anyDegree.other).toBeGreaterThan(all.easy + all.other)
})

test('Mark applied removes the row when Hide applied is on and creates an application', async ({ page }) => {
  await page.getByRole('button', { name: 'Hide applied' }).click()
  const before = await counts(page)
  const row = page.getByTestId('role-row').first()
  const roleId = await row.getAttribute('data-role-id')
  await row.getByRole('button', { name: 'Mark applied' }).click()
  await expect(page.locator(`[data-role-id="${roleId}"]`)).toHaveCount(0)
  const after = await counts(page)
  expect(after.easy + after.other).toBe(before.easy + before.other - 1)
  const apps = await (await page.request.get('/api/applications')).json()
  const app = apps.applications.find((a: { role_id: string }) => a.role_id === roleId)
  expect(app.status).toBe('Applied')
  expect(app.history[0].to_status).toBe('Applied')
})

test('Apply opens the link and asks "Did you submit?" on return', async ({ page }) => {
  const row = page.getByTestId('role-row').nth(1)
  const roleId = await row.getAttribute('data-role-id')
  await row.getByRole('button', { name: 'Apply' }).click()
  await expect.poll(async () => (await (await page.request.get('/api/roles')).json()).roles.find((r: { id: string }) => r.id === roleId).opened_at).toBeTruthy()
  // simulate coming back to the app a while later
  await page.evaluate(() => {
    const p = JSON.parse(localStorage.getItem('apply.pending.v1')!)
    localStorage.setItem('apply.pending.v1', JSON.stringify({ ...p, at: Date.now() - 60_000 }))
    window.dispatchEvent(new Event('focus'))
  })
  await page.getByRole('button', { name: 'Yes, log it' }).click()
  await expect(row.getByText('Applied ✓')).toBeVisible()
})

test('skip hides a role and Skipped view brings it back', async ({ page }) => {
  const row = page.getByTestId('role-row').nth(2)
  const roleId = await row.getAttribute('data-role-id')
  await row.getByRole('button', { name: 'Skip' }).click()
  await expect(page.locator(`[data-role-id="${roleId}"]`)).toHaveCount(0)
  await page.getByRole('button', { name: 'Skipped', exact: true }).click()
  const skipped = page.locator(`[data-role-id="${roleId}"]`)
  await skipped.getByRole('button', { name: 'Unskip' }).click()
  await page.getByRole('button', { name: 'Open', exact: true }).click()
  await expect(page.locator(`[data-role-id="${roleId}"]`)).toHaveCount(1)
})

test('keyboard: j moves selection, / focuses search', async ({ page }) => {
  await page.keyboard.press('j')
  await expect(page.getByTestId('role-row').first()).toHaveAttribute('aria-selected', 'true')
  await page.keyboard.press('j')
  await expect(page.getByTestId('role-row').nth(1)).toHaveAttribute('aria-selected', 'true')
  await page.keyboard.press('/')
  await expect(page.getByLabel('Search roles')).toBeFocused()
})

test('2,000 rows scroll smoothly (virtualized)', async ({ page }) => {
  await page.getByLabel('Degree').selectOption('any')
  await page.getByRole('button', { name: 'US only' }).click() // every row, wherever it is
  const c = await counts(page)
  expect(c.easy + c.other).toBeGreaterThanOrEqual(2000)
  const stats = await page.evaluate(async () => {
    const el = document.querySelector('[data-testid=roles-scroll]') as HTMLElement
    const frames: number[] = []
    let last = performance.now()
    let maxRendered = 0
    while (el.scrollTop + el.clientHeight < el.scrollHeight - 2) {
      el.scrollTop += 300
      await new Promise((r) => requestAnimationFrame(() => r(null)))
      const t = performance.now()
      frames.push(t - last)
      last = t
      maxRendered = Math.max(maxRendered, document.querySelectorAll('[data-testid=role-row]').length)
    }
    frames.sort((a, b) => a - b)
    return { steps: frames.length, p95: frames[Math.floor(frames.length * 0.95)], maxRendered }
  })
  console.log('scroll stats', stats)
  expect(stats.steps).toBeGreaterThan(200)
  expect(stats.maxRendered).toBeLessThan(80) // only visible rows are in the DOM
  expect(stats.p95).toBeLessThan(50) // ~20+ fps worst case while scrolling the full list
})
