import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { APP, expect, test, token, tripwire } from './fixtures'

const FORMS = resolve(dirname(fileURLToPath(import.meta.url)), '../../tests/fixtures/forms')
const APPLY = 'https://jj.wd5.myworkdayjobs.com/en-US/JJ/job/Cincinnati%2C-Ohio%2C-United-States-of-America/Quality-Data-Science-Co-Op---Summer-2027_R-103629/apply/applyManually'

test('on the real Workday sign-in page nothing is filled, not even the email', async ({ context, worker }) => {
  void worker
  // A saved copy of J&J's real sign-in / create-account page (scripts removed).
  await context.route(APPLY, (route) => route.fulfill({ contentType: 'text/html', body: readFileSync(`${FORMS}/workday-jj-signin.html`, 'utf8') }))
  const page = await context.newPage()
  await page.goto(APPLY)
  await expect(page.locator('#autopilot-pill')).toContainText('sign in or create your account yourself', { timeout: 20_000 })
  await expect(page.locator('[data-automation-id=email]')).toHaveValue('')
  await expect(page.locator('[data-automation-id=password]')).toHaveValue('')
  await expect(page.locator('[data-automation-id=verifyPassword]')).toHaveValue('')
  await expect(page.locator('input[name=beecatcher], [data-automation-id=beecatcher]').first()).toHaveValue('') // the bot trap
  await expect(page.locator('[data-automation-id=createAccountCheckbox]')).not.toBeChecked()
  const wire = await tripwire(page)
  expect(wire.clicks).toEqual([])
  expect(wire.submits).toBe(0)
})

// Workday's application steps are behind a login, and the extension's author never creates employer
// accounts, so these step pages are written from Workday's markup conventions (data-automation-id
// fields, dropdowns drawn as buttons that open a listbox at the end of the page, "Save and Continue").
// Real pages saved with the side panel's "Save this form" replace them as they come in.
const field = (id: string, label: string, control: string) =>
  `<div data-automation-id="formField-${id}"><label for="${id}">${label}<abbr title="required">*</abbr></label>${control}</div>`
const dropdown = (id: string, shown = 'Select One') => `<button type="button" aria-haspopup="listbox" data-automation-id="${id}">${shown}</button>`
// Workday's dropdown behaviour: clicking the button draws a listbox of options; clicking one sets the button text.
const DROPDOWNS = `<script>
  const OPTIONS = { countryDropdown: ['Canada', 'United States of America', 'Mexico'], sourceDropdown: ['LinkedIn', 'Job Board', 'Employee Referral'], degreeDropdown: ['High School', 'Bachelors', 'Masters'] }
  document.addEventListener('click', (e) => {
    const b = e.target.closest('button[aria-haspopup=listbox]')
    if (!b) return
    document.querySelector('[role=listbox]')?.remove()
    const list = document.createElement('ul'); list.setAttribute('role', 'listbox')
    for (const o of OPTIONS[b.dataset.automationId]) {
      const li = document.createElement('li'); li.setAttribute('role', 'option'); li.innerHTML = '<div>' + o + '</div>'
      li.addEventListener('click', () => { b.textContent = o; list.remove() })
      list.append(li)
    }
    document.body.append(list)
  })
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') document.querySelector('[role=listbox]')?.remove() })
</script>`
const STEP_1 = `<div data-automation-id="applyFlowPage"><h2 data-automation-id="progressBarActiveStep">My Information</h2>
  ${field('legalNameSection_firstName', 'First Name', '<input id="legalNameSection_firstName" data-automation-id="legalNameSection_firstName" type="text">')}
  ${field('legalNameSection_lastName', 'Last Name', '<input id="legalNameSection_lastName" data-automation-id="legalNameSection_lastName" type="text">')}
  ${field('countryDropdown', 'Country', dropdown('countryDropdown'))}
  ${field('addressSection_city', 'City', '<input id="addressSection_city" data-automation-id="addressSection_city" type="text">')}
  ${field('phone-number', 'Phone Number', '<input id="phone-number" data-automation-id="phone-number" type="text">')}
  ${field('sourceDropdown', 'How Did You Hear About Us?', dropdown('sourceDropdown'))}
  ${field('degreeDropdown', 'Highest Degree Completed', dropdown('degreeDropdown', 'Masters'))}
  <button type="button" data-automation-id="pageFooterNextButton" id="next">Save and Continue</button></div>${DROPDOWNS}`
const STEP_2 = `<div data-automation-id="applyFlowPage"><h2 data-automation-id="progressBarActiveStep">My Experience</h2>
  <div data-automation-id="formField-resume"><label>Resume/CV</label><input type="file" data-automation-id="file-upload-input-ref"></div>
  ${field('linkedinQuestion', 'LinkedIn', '<input id="linkedinQuestion" data-automation-id="linkedinQuestion" type="text">')}
  <button type="button" data-automation-id="pageFooterNextButton">Save and Continue</button></div>`

test('Workday steps: text fields filled, dropdown options chosen, Save and Continue never clicked', async ({ context, worker }) => {
  const url = APPLY.replace('applyManually', 'applyManually?step=1')
  await context.route(url, (route) => route.fulfill({ contentType: 'text/html', body: `<html><body>${STEP_1}</body></html>` }))
  const page = await context.newPage()
  await page.goto(url)
  await expect(page.locator('#autopilot-pill')).toContainText(/filled/, { timeout: 20_000 })
  await expect(page.locator('#legalNameSection_firstName')).toHaveValue('Test')
  await expect(page.locator('#legalNameSection_lastName')).toHaveValue('Person')
  await expect(page.locator('#addressSection_city')).toHaveValue('Austin')
  await expect(page.locator('#phone-number')).toHaveValue('(512) 555-0100')
  // Chosen from the dropdown's own list.
  await expect(page.locator('[data-automation-id=countryDropdown]')).toHaveText('United States of America')
  await expect(page.locator('[role=listbox]')).toHaveCount(0)
  // No matching option: the list is closed again and the side panel says what to pick.
  await expect(page.locator('[data-automation-id=sourceDropdown]')).toHaveText('Select One')
  await expect(page.locator('[data-automation-id="formField-sourceDropdown"]')).toHaveAttribute('data-autopilot-status', 'needs_input')
  // Already showing a choice: left alone.
  await expect(page.locator('[data-automation-id=degreeDropdown]')).toHaveText('Masters')
  const st = await worker.evaluate(async () => Object.values(await chrome.storage.session.get(null)).find((v: any) => v?.plan?.length) as any)
  expect(st.plan.find((p: any) => p.label === 'How Did You Hear About Us?').note).toBe('Choose “Company careers page”')

  // The next step replaces the page content (I clicked Save and Continue myself): it fills too.
  await page.evaluate((html) => { document.querySelector('[data-automation-id=applyFlowPage]')!.outerHTML = html }, STEP_2)
  await expect(page.locator('#linkedinQuestion')).toHaveValue('https://www.linkedin.com/in/test-person', { timeout: 10_000 })
  expect(await page.locator('[data-automation-id=file-upload-input-ref]').evaluate((el: HTMLInputElement) => el.files?.[0]?.name)).toBe('Test Person Resume.pdf')

  // The only buttons clicked were the two empty dropdowns, to choose in them; never Save and Continue.
  const wire = await tripwire(page)
  expect(wire.clicks.map((c) => c.id).sort()).toEqual(['countryDropdown', 'sourceDropdown'])
  expect(wire.clicks.every((c) => !c.trusted)).toBe(true)
  expect(wire.submits).toBe(0)

  // Past the sign-in: the app now lists this Workday site (its name only).
  const accounts = (await (await page.request.get(`${APP}/api/workday-accounts`, { headers: { 'x-autopilot-token': token() } })).json()).accounts
  expect(accounts.map((a: any) => [a.host, a.tenant])).toContainEqual(['jj.wd5.myworkdayjobs.com', 'JJ'])
})

test('a Save and Continue button dressed as a dropdown is still never clicked', async ({ context, worker }) => {
  void worker
  const url = APPLY.replace('applyManually', 'applyManually?step=3')
  const trap = STEP_1.replace(dropdown('countryDropdown'), '<button type="button" aria-haspopup="listbox" data-automation-id="pageFooterNextButton">Select One</button>')
  await context.route(url, (route) => route.fulfill({ contentType: 'text/html', body: `<html><body>${trap}</body></html>` }))
  const page = await context.newPage()
  await page.goto(url)
  await expect(page.locator('#legalNameSection_firstName')).toHaveValue('Test', { timeout: 20_000 })
  await expect(page.locator('[data-automation-id=sourceDropdown]')).toHaveText('Select One')
  const wire = await tripwire(page)
  expect(wire.clicks.map((c) => c.id)).not.toContain('pageFooterNextButton')
})
