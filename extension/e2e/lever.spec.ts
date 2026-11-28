import { appGet, expect, LEVER_URL, test, tripwire } from './fixtures'

const q = (name: string) => `[name="${name}"]`
const CARD = 'cards[1560d2c1-d9a8-48f0-9c04-4ecdfae9e744]'

test('fills the Lever form: resume first, then the profile, drafts and radios', async ({ context, worker }) => {
  void worker
  const page = await context.newPage()
  await page.goto(LEVER_URL)
  await expect(page.locator('#autopilot-pill')).toContainText(/filled/, { timeout: 45_000 })

  expect(await page.locator(q('resume')).evaluate((el: HTMLInputElement) => el.files?.[0]?.name)).toBe('Test Person Resume.pdf')
  await expect(page.locator(q('name'))).toHaveValue('Test Person')
  await expect(page.locator(q('email'))).toHaveValue('test.person@example.com')
  await expect(page.locator(q('phone'))).toHaveValue('(512) 555-0100')
  await expect(page.locator(q('org'))).toHaveValue('Campus Robotics Lab')
  await expect(page.locator(q('urls[LinkedIn or Personal Website ]'))).toHaveValue('https://www.linkedin.com/in/test-person')
  await expect(page.locator(q('urls[GitHub]'))).toHaveValue('https://github.com/test-person')
  await expect(page.locator(q('urls[Portfolio ]'))).toHaveValue('https://github.com/test-person') // no portfolio: GitHub
  await expect(page.locator(q(`${CARD}[field0]`))).toHaveValue('Summer 2027') // when can you start
  // "How many months": not a profile fact, so it gets the role's draft, marked for review (amber).
  await expect(page.locator(q(`${CARD}[field1]`))).toHaveValue(/^E2E draft for Waabi/)
  await expect(page.locator(q(`${CARD}[field1]`))).toHaveAttribute('data-autopilot-status', 'review')
  await expect(page.locator(`${q(`${CARD}[field5]`)}[value="No"]`)).toBeChecked() // sponsorship, copied
  await expect(page.locator(`${q(`${CARD}[field2]`)}:checked`)).toHaveCount(0) // full-time? not in the profile
  // The optional "aspect of Waabi" question matches my saved "why" answer, so its reviewed draft goes in.
  await expect(page.locator(q(`${CARD}[field6]`))).toHaveValue(/^E2E draft for Waabi/)

  // Full-time availability isn't in the profile: highlighted red for me.
  await expect(page.locator('li.application-question', { has: page.locator(q(`${CARD}[field2]`)) }).first()).toHaveAttribute(
    'data-autopilot-status',
    'needs_input',
  )
  const wire = await tripwire(page)
  expect(wire.clicks).toEqual([])
  expect(wire.submits).toBe(0)
  await page.screenshot({ path: 'test-results/lever-filled.png', fullPage: true })
})

test('Lever: after I submit, the thanks page logs the application', async ({ context, worker }) => {
  void worker
  const thanks = LEVER_URL.replace(/\/apply$/, '/thanks')
  await context.route(thanks, (route) =>
    route.fulfill({ contentType: 'text/html', body: '<html><body><h3>Application submitted!</h3></body></html>' }),
  )
  const page = await context.newPage()
  await page.goto(LEVER_URL)
  await expect(page.locator('#autopilot-pill')).toContainText(/filled/, { timeout: 45_000 })
  await page.locator('#btn-submit').click() // me, clicking Submit
  await page.goto(thanks)
  await expect(page.locator('#autopilot-pill')).toContainText('logged your application', { timeout: 15_000 })
  const app = (await appGet<{ applications: any[] }>(page, '/api/applications')).applications.find((a) => a.role_id === 'e2e-waabi')
  expect(app?.status).toBe('Applied')
  const detail = await appGet<{ answers: { label: string; value: string; source: string }[] }>(page, `/api/applications/${app.id}`)
  const name = detail.answers.find((a) => a.label === 'Full name')!
  expect([name.value, name.source]).toEqual(['Test Person', 'contact.first_name + contact.last_name'])
})
