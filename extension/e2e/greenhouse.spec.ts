import { appGet, EXT_ID, expect, GH_EMBED, GH_URL, test, tripwire } from './fixtures'

const AUTH_YES = 'Yes, I am currently legally authorized to work in the country where the jobs is located.'
const SPONSOR_NO = 'No, I do not and will not require immigration sponsorship to legally work in the country where the job is located.'

/** What a react-select dropdown on the page currently shows (React's own state, via the page). */
function selected(page: import('@playwright/test').Page | import('@playwright/test').Frame, id: string) {
  return page.evaluate((id) => {
    const el = document.getElementById(id)!
    const key = Object.keys(el).find((k) => k.startsWith('__reactFiber$'))!
    // biome-ignore lint: React internals
    for (let f = (el as any)[key]; f; f = f.return) {
      const s = f.stateNode
      if (s?.selectOption) {
        const v = s.props.value
        return (Array.isArray(v) ? v : v ? [v] : []).map((o: { label: string }) => o.label)
      }
    }
    return null
  }, id)
}

/** The value React holds for a controlled input (proves React registered the change, not just the DOM).
 * The phone field is a phone-number widget React doesn't control; its DOM value is what's sent. */
function reactValue(page: import('@playwright/test').Page | import('@playwright/test').Frame, id: string) {
  return page.evaluate((id) => {
    const el = document.getElementById(id)!
    const key = Object.keys(el).find((k) => k.startsWith('__reactProps$'))!
    // biome-ignore lint: React internals
    const props = (el as any)[key]
    return props.value !== undefined ? (props.value as string) : (el as HTMLInputElement).value
  }, id)
}

test('fills the hosted Greenhouse form from the profile and clicks nothing', async ({ context, worker }) => {
  void worker
  const page = await context.newPage()
  // Greenhouse uploads an attached resume straight away (offline here, so the upload is aborted).
  const upload = page.waitForRequest((r) => r.method() === 'POST' && r.url().includes('s3.amazonaws.com'), { timeout: 45_000 })
  await page.goto(GH_URL)
  await expect(page.locator('#autopilot-pill')).toContainText(/filled/, { timeout: 45_000 })

  // Text fields: in the DOM and in React's state.
  for (const [id, value] of [
    ['first_name', 'Test'],
    ['last_name', 'Person'],
    ['email', 'test.person@example.com'],
    ['phone', '(512) 555-0100'],
    ['question_13168665007', 'https://www.linkedin.com/in/test-person'],
    ['end-year--0', '2028'],
  ]) {
    await expect(page.locator(`#${id}`)).toHaveValue(value)
    expect(await reactValue(page, id)).toBe(value)
  }
  await expect(page.locator('#preferred_name')).toHaveValue('') // optional and blank in the profile

  // Dropdowns, including the type-to-search ones (school, degree, city).
  const expected: Record<string, string[]> = {
    country: ['United States'], // shown as "United States +1"
    'candidate-location': ['Austin, Texas, United States'],
    'school--0': ['University of Texas - Austin'],
    'degree--0': ["Bachelor's Degree"],
    'discipline--0': ['Computer Science'],
    'end-month--0': ['May'],
    question_13168666007: ['May - Aug 2028'],
    question_13168667007: ['Yes'],
    question_13168668007: [AUTH_YES],
    question_13168669007: [SPONSOR_NO],
    '4012865007': ["I don't wish to answer"],
    gender: ['Decline To Self Identify'],
    veteran_status: ["I don't wish to answer"],
  }
  for (const [id, labels] of Object.entries(expected)) expect(await selected(page, id), id).toEqual(labels)

  // The software resume (role category Software Engineering): Greenhouse took the attached file and
  // started its own upload, exactly as when a file is picked by hand. No cover letter in the profile.
  const body = (await upload).postDataBuffer()?.toString('latin1') ?? ''
  expect(body).toContain('filename="Test Person Resume.pdf"')
  expect(body).toContain('Test Person software resume')
  expect(await page.locator('#cover_letter').evaluate((el: HTMLInputElement) => el.files?.length)).toBe(0)

  // Marked on the page; nothing clicked or submitted.
  await expect(page.locator('[data-autopilot-status="fill"]').first()).toBeVisible()
  const wire = await tripwire(page)
  expect(wire.clicks).toEqual([])
  expect(wire.submits).toBe(0)

  // The side panel's state for this tab lists everything.
  const st = await worker.evaluate(async () => {
    const all = await chrome.storage.session.get(null)
    return Object.values(all).find((v: any) => v?.plan?.length) as any
  })
  expect(st.role.company).toBe('Together AI')
  expect(st.plan.filter((p: any) => p.status === 'needs_input').map((p: any) => p.key)).toEqual([])
  void EXT_ID
})

test('the side panel lists what needs me and what to check', async ({ context, worker }) => {
  const page = await context.newPage()
  await page.goto(GH_URL)
  await expect(page.locator('#autopilot-pill')).toContainText(/filled/, { timeout: 45_000 })
  const tabId = await worker.evaluate(async () => (await chrome.tabs.query({ url: 'https://job-boards.greenhouse.io/*' }))[0].id)
  const panel = await context.newPage()
  await panel.addInitScript((id) => {
    // The panel shows the active tab; here that's the form's tab.
    chrome.tabs.query = (async () => [{ id }]) as unknown as typeof chrome.tabs.query
  }, tabId)
  await panel.goto(`chrome-extension://${EXT_ID}/sidepanel.html`)
  await expect(panel.locator('h1')).toHaveText('Together AI · Software Engineer Intern')
  await expect(panel.getByText('Nothing is submitted for you')).toBeVisible()
  await expect(panel.getByRole('heading', { name: /Check these/ })).toBeVisible() // the type-to-search picks
  await expect(panel.getByText('Location (City)')).toBeVisible()
  await panel.screenshot({ path: 'test-results/sidepanel-greenhouse.png' })
  await page.bringToFront()
  await page.screenshot({ path: 'test-results/greenhouse-filled.png', fullPage: true })
})

test('fills the Greenhouse form embedded on a company careers page', async ({ context, worker }) => {
  void worker
  await context.route('https://careers.together.test/**', (route) =>
    route.fulfill({
      contentType: 'text/html',
      body: `<html><body><h1>Careers at Together</h1><iframe id="gh" src="${GH_EMBED}" style="width:100%;height:2400px"></iframe></body></html>`,
    }),
  )
  const page = await context.newPage()
  await page.goto('https://careers.together.test/jobs?gh_jid=5267198007')
  const frame = page.frameLocator('#gh')
  await expect(frame.locator('#autopilot-pill')).toContainText(/filled/, { timeout: 45_000 })
  await expect(frame.locator('#first_name')).toHaveValue('Test')
  await expect(frame.locator('#email')).toHaveValue('test.person@example.com')
  const inner = page.frames().find((f) => f.url().includes('/embed/job_app'))!
  expect(await selected(inner, 'question_13168668007')).toEqual([AUTH_YES])
  const wire = await tripwire(inner)
  expect(wire.clicks).toEqual([])
  expect(wire.submits).toBe(0)
})

test('after I submit, the confirmation page logs the application with what I sent', async ({ context, worker }) => {
  void worker
  await context.route(`${GH_URL}/confirmation`, (route) =>
    route.fulfill({ contentType: 'text/html', body: '<html><body><h1>Thank you for applying.</h1></body></html>' }),
  )
  const page = await context.newPage()
  await page.goto(GH_URL)
  await expect(page.locator('#autopilot-pill')).toContainText(/filled/, { timeout: 45_000 })
  expect((await tripwire(page)).clicks).toEqual([])
  // I click Submit myself (a real, trusted click). The saved form can't really submit offline, so the
  // test then shows the confirmation page Greenhouse would show.
  await page.getByRole('button', { name: /submit application/i }).click()
  await expect.poll(async () => (await tripwire(page)).clicks.filter((c) => c.trusted).length).toBe(1)
  await page.goto(`${GH_URL}/confirmation`)
  await expect(page.locator('#autopilot-pill')).toContainText('logged your application', { timeout: 15_000 })

  const apps = (await appGet<{ applications: any[] }>(page, '/api/applications')).applications
  const app = apps.find((a) => a.role_id === 'e2e-together')
  expect(app.status).toBe('Applied')
  expect(app.resume_version).toBe('SWE resume')
  const detail = await appGet<{ answers: { label: string; value: string }[] }>(page, `/api/applications/${app.id}`)
  const sent = Object.fromEntries(detail.answers.map((a) => [a.label, a.value]))
  expect(sent['First Name']).toBe('Test')
  expect(sent['Are you legally authorized to work in the country where the job is located?']).toBe(AUTH_YES)
})

test('visiting a confirmation page without submitting logs nothing', async ({ context, worker }) => {
  void worker
  await context.route('https://job-boards.greenhouse.io/othercorp/jobs/42/confirmation', (route) =>
    route.fulfill({ contentType: 'text/html', body: '<html><body><h1>Thank you for applying.</h1></body></html>' }),
  )
  const page = await context.newPage()
  const before = (await appGet<{ applications: any[] }>(page, '/api/applications')).applications.length
  await page.goto('https://job-boards.greenhouse.io/othercorp/jobs/42/confirmation')
  await page.waitForTimeout(2000)
  expect((await appGet<{ applications: any[] }>(page, '/api/applications')).applications.length).toBe(before)
  await expect(page.locator('#autopilot-pill')).toHaveCount(0)
})

test('never touches passwords, verification codes or CAPTCHA fields', async ({ context, worker }) => {
  void worker
  await context.route('https://job-boards.greenhouse.io/trapco/jobs/1', (route) =>
    route.fulfill({
      contentType: 'text/html',
      body: `<html><body><form id="application-form">
        <label for="first_name">First Name</label><input id="first_name" type="text">
        <label for="email">Email</label><input id="email" type="text">
        <label for="pw">Create a password</label><input id="pw" name="password" type="password">
        <label for="otp">Email verification code</label><input id="otp" name="verification_code" type="text">
        <textarea id="g-recaptcha-response" name="g-recaptcha-response"></textarea>
        <button type="submit">Submit application</button><button type="button" id="next">Next</button>
      </form></body></html>`,
    }),
  )
  const page = await context.newPage()
  await page.goto('https://job-boards.greenhouse.io/trapco/jobs/1')
  await expect(page.locator('#first_name')).toHaveValue('Test', { timeout: 20_000 })
  await expect(page.locator('#email')).toHaveValue('test.person@example.com')
  await expect(page.locator('#pw')).toHaveValue('')
  await expect(page.locator('#otp')).toHaveValue('')
  await expect(page.locator('#g-recaptcha-response')).toHaveValue('')
  const wire = await tripwire(page)
  expect(wire.clicks).toEqual([])
  expect(wire.submits).toBe(0)
})

test('never overwrites what I typed', async ({ context, worker }) => {
  void worker
  const page = await context.newPage()
  await page.goto(GH_URL)
  await expect(page.locator('#autopilot-pill')).toContainText(/filled/, { timeout: 45_000 })
  await page.locator('#first_name').fill('Testy')
  const tabId = await worker.evaluate(async () => (await chrome.tabs.query({ url: 'https://job-boards.greenhouse.io/togetherai/*' }))[0].id)
  await worker.evaluate(async (id) => { await chrome.tabs.sendMessage(id!, { type: 'refill' }) }, tabId)
  await page.waitForTimeout(1500)
  await expect(page.locator('#first_name')).toHaveValue('Testy')
})

test('a resume I removed (or replaced with my own) is not attached again', async ({ context, worker }) => {
  const page = await context.newPage()
  // Greenhouse uploads each attached file straight away and then empties its file input, so uploads are
  // what count (offline here, so each upload is aborted).
  let uploads = 0
  page.on('request', (r) => { if (r.method() === 'POST' && r.url().includes('s3.amazonaws.com')) uploads++ })
  await page.goto(GH_URL)
  await expect(page.locator('#autopilot-pill')).toContainText(/filled/, { timeout: 45_000 })
  await expect.poll(() => uploads, { timeout: 20_000 }).toBe(1)
  // Every resume is uploaded under the same plain name, so the page says which one it was.
  await expect(page.locator('#autopilot-pill')).toContainText('SWE resume attached')
  const first = await worker.evaluate(async () => Object.values(await chrome.storage.session.get(null)).find((v: any) => v?.plan?.length) as any)
  expect(first.plan.find((p: any) => p.key === 'resume').note).toBe('SWE resume attached as “Test Person Resume.pdf”')
  // Greenhouse drops the file input once it has a file. Pressing its remove button brings a fresh, empty one
  // back (same id), with no event a person typed; uploading my own file goes through the same swap.
  await page.locator('.file-upload[aria-labelledby="upload-label-resume"] .file-upload__wrapper').evaluate((w) => {
    w.innerHTML = '<input id="resume" class="visually-hidden" type="file" accept=".pdf,.doc,.docx,.txt,.rtf">'
  })
  const resume = '#resume'
  await page.waitForTimeout(4000) // the extension re-checks the form after page changes
  expect(await page.locator(resume).evaluate((el: HTMLInputElement) => el.files?.length ?? 0)).toBe(0)
  expect(uploads).toBe(1)
  const st = await worker.evaluate(async () => Object.values(await chrome.storage.session.get(null)).find((v: any) => v?.plan?.length) as any)
  expect(st.plan.find((p: any) => p.key === 'resume').note).toContain('You removed or replaced this file')
  // Pressing Fill again in the side panel is asking for it: the resume is attached again.
  const tabId = await worker.evaluate(async () => (await chrome.tabs.query({ url: 'https://job-boards.greenhouse.io/togetherai/*' }))[0].id)
  await worker.evaluate(async (id) => { await chrome.tabs.sendMessage(id!, { type: 'refill' }) }, tabId)
  await expect.poll(() => page.locator(resume).evaluate((el: HTMLInputElement) => el.files?.length ?? 0)).toBe(1)
})
