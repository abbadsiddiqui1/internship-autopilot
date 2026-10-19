import { appGet, ASHBY_URL, expect, test, tripwire } from './fixtures'

const field = (path: string) => `[data-field-path="${path}"]`
const pressed = (page: import('@playwright/test').Page, path: string) =>
  page.locator(`${field(path)} [aria-pressed="true"]`).textContent()

test('fills the Ashby form, including Yes/No questions, without clicking a button', async ({ context, worker }) => {
  void worker
  const page = await context.newPage()
  await page.goto(ASHBY_URL)
  await expect(page.locator('#autopilot-pill')).toContainText(/filled/, { timeout: 45_000 })

  await expect(page.locator('#_systemfield_name')).toHaveValue('Test Person')
  await expect(page.locator('#_systemfield_email')).toHaveValue('test.person@example.com')
  await expect(page.locator(`${field('97c7bbfd-651c-49bd-96ce-3c9dfdad2810')} input[type=tel]`)).toHaveValue('(512) 555-0100')
  await expect(page.locator(`${field('1c82a503-f36d-4104-bdc6-9e64c685da55')} input`)).toHaveValue('Test') // required preferred name
  await expect(page.locator(`${field('bb5195d3-6112-448e-815a-82a803aa528c')} input`)).toHaveValue('https://www.linkedin.com/in/test-person')
  expect(await page.locator('#_systemfield_resume').evaluate((el: HTMLInputElement) => el.files?.[0]?.name)).toBe('Test Person Resume.pdf')

  // Yes/No questions: set through Ashby's hidden checkbox, shown as the pressed option.
  expect(await pressed(page, 'ddf8c049-29df-4656-9f52-ab80cdbcd54e')).toBe('Yes') // based in the US
  expect(await pressed(page, '2b8a8d88-e9a5-4881-88ed-64c2d5e6d7f9')).toBe('Yes') // onsite 5 days
  expect(await pressed(page, '8fb6ccf8-2ec3-4ce9-946a-e5c588186112')).toBe('Yes') // authorized
  expect(await pressed(page, 'e2b5c045-216e-448c-b795-d033ae546f05')).toBe('No') // sponsorship
  await expect(page.locator(`${field('0d081b25-7bcb-4cd3-8237-e46fb90d7ae6')} [aria-pressed="true"]`)).toHaveCount(0) // AI policy: mine
  await expect(page.locator(`${field('0d081b25-7bcb-4cd3-8237-e46fb90d7ae6')} .ashby-application-form-input-yesno`)).toHaveAttribute(
    'data-autopilot-status',
    'needs_input',
  )

  // Type-ahead location: typed, then the matching option chosen from the site's own list.
  await expect(page.locator(`${field('_systemfield_location')} input[role=combobox]`)).toHaveValue('Austin, Texas, United States')
  // EEO: decline where the option exists; texting consent never touched.
  const chosen = (path: string) =>
    page.evaluate((path) => [...document.querySelectorAll<HTMLInputElement>(`[data-field-path="${path}"] input:checked`)]
      .map((i) => document.querySelector(`label[for="${i.id}"]`)?.textContent?.trim()), path)
  expect(await chosen('8d7dcc65-3a0b-476a-b679-574b869780bb')).toEqual(['I prefer not to answer']) // gender identity
  expect(await chosen('1e21d43f-548e-481a-aa5f-f048c73f3de3')).toEqual(['I prefer not to answer']) // ethnicity
  expect(await chosen('cf0f1bc7-7ce6-4eb3-aebc-b6562141cb68')).toEqual([]) // age: no rule, optional, left blank
  await expect(page.locator('input[name=communicationConsent]:checked')).toHaveCount(0)

  const wire = await tripwire(page)
  expect(wire.clicks).toEqual([])
  expect(wire.submits).toBe(0)
  await page.screenshot({ path: 'test-results/ashby-filled.png', fullPage: true })
})

test('Ashby: the in-page confirmation after I submit logs the application', async ({ context, worker }) => {
  void worker
  const page = await context.newPage()
  await page.goto(ASHBY_URL)
  await expect(page.locator('#autopilot-pill')).toContainText(/filled/, { timeout: 45_000 })
  await page.getByRole('button', { name: 'Submit Application' }).click() // me
  // Offline the real submission can't finish; show what Ashby shows in place of the form.
  await page.evaluate(() => {
    const entries = [...document.querySelectorAll<HTMLElement>('[data-field-path]')]
    let form: HTMLElement = entries[0]
    while (!entries.every((e) => form.contains(e))) form = form.parentElement!
    form.replaceWith(Object.assign(document.createElement('div'), { textContent: 'Your application was successfully submitted. We’ll be in touch.' }))
  })
  await expect(page.locator('#autopilot-pill')).toContainText('logged your application', { timeout: 15_000 })
  const app = (await appGet<{ applications: any[] }>(page, '/api/applications')).applications.find((a) => a.role_id === 'e2e-abridge')
  expect(app?.status).toBe('Applied')
})
