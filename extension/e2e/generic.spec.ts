import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, FORMS, test, tripwire } from './fixtures'

const JAZZHR = 'https://healthpeak.applytojob.com/apply/ss4v1Qi95q/Forward-Deployed-Software-Engineer-Internship'

test('the general filler fills a JazzHR form by its labels', async ({ context, worker }) => {
  void worker
  const page = await context.newPage()
  await page.goto(JAZZHR)
  await expect(page.locator('#autopilot-pill')).toContainText(/filled/, { timeout: 45_000 })
  await expect(page.locator('#resumator-firstname-value')).toHaveValue('Test')
  await expect(page.locator('#resumator-lastname-value')).toHaveValue('Person')
  await expect(page.locator('#resumator-email-value')).toHaveValue('test.person@example.com') // "Email Address", not the address
  await expect(page.locator('#resumator-phone-value')).toHaveValue('(512) 555-0100')
  await expect(page.locator('#resumator-city-value')).toHaveValue('Austin')
  await expect(page.locator('#resumator-state-value')).toHaveValue('TX')
  await expect(page.locator('#resumator-address-value')).toHaveValue('') // no street address in the profile
  expect(await page.locator('#resumator-resume-value').evaluate((el: HTMLInputElement) => el.files?.[0]?.name)).toBe('Test Person Resume.pdf')
  // Sponsorship (two checkboxes for one question): "No", copied from the profile.
  await expect(page.locator('input[name^="resumator-checkbox-2977574"]:checked')).toHaveCount(1)
  await expect(page.locator('input[name="resumator-checkbox-2977574-2"]')).toBeChecked()
  // Referral question: not in the profile, left alone.
  await expect(page.locator('input[name^="resumator-checkbox-2936528"]:checked')).toHaveCount(0)
  const wire = await tripwire(page)
  expect(wire.clicks).toEqual([])
  expect(wire.submits).toBe(0)
})

test('the general filler stays off search boxes and other non-application forms', async ({ context, worker }) => {
  void worker
  await context.route('https://jobs.jobvite.com/acme/jobs', (route) =>
    route.fulfill({
      contentType: 'text/html',
      body: `<html><body><form><label>Location <select name="l"><option>Any</option></select></label>
        <label>Category <select name="c"><option>Any</option></select></label>
        <label>Keyword <input name="q"></label><label>Team <input name="t"></label></form></body></html>`,
    }),
  )
  const page = await context.newPage()
  await page.goto('https://jobs.jobvite.com/acme/jobs')
  await page.waitForTimeout(3000)
  await expect(page.locator('#autopilot-pill')).toHaveCount(0)
  await expect(page.locator('input[name=q]')).toHaveValue('')
})

test('Save this form works where no form was recognized, and keeps fields inside web components', async ({ context, worker }) => {
  // SmartRecruiters-style: the fields live in a web component's shadow root, so a plain page copy misses them.
  const url = 'https://jobs.smartrecruiters.com/oneclick-ui/company/Example/publication/abc'
  await context.route(url, (route) => route.fulfill({ contentType: 'text/html', body: `<html><body><h1>Apply</h1>
    <sr-form></sr-form><script>
      customElements.define('sr-form', class extends HTMLElement {
        connectedCallback() {
          const r = this.attachShadow({ mode: 'open' })
          r.innerHTML = '<label for="fn">First name</label><input id="fn" name="firstName"><label for="em">Email</label><input id="em" name="email">'
        }
      })
    </script></body></html>` }))
  const page = await context.newPage()
  await page.goto(url)
  await page.locator('sr-form').evaluate((el) => { (el.shadowRoot!.querySelector('#fn') as HTMLInputElement).setAttribute('value', 'Typed Name') })
  await page.waitForTimeout(1500)
  const tabId = await worker.evaluate(async () => (await chrome.tabs.query({ url: 'https://jobs.smartrecruiters.com/*' }))[0].id)
  const res = await worker.evaluate(async (id) => chrome.tabs.sendMessage(id!, { type: 'capture' }), tabId)
  expect(res.saved).toMatch(/^logs\/captures\/jobs\.smartrecruiters\.com-.*\.html$/)
  const html = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), '../../.e2e-ext', res.saved), 'utf8')
  expect(html).toContain('2 in 1 shadow roots')
  expect(html).toContain('name="firstName"')
  expect(html).toContain('<label for="em">Email</label>')
  expect(html).not.toContain('Typed Name') // values never saved
})

test('on Rippling the "Résumé" field gets the resume the role calls for', async ({ context, worker }) => {
  void worker
  const page = await context.newPage()
  await page.goto(readFileSync(resolve(FORMS, 'rippling-overland.url'), 'utf8').trim())
  await expect(page.locator('#autopilot-pill')).toContainText(/SWE resume attached/, { timeout: 45_000 })
  // Rippling takes the file and clears its input; the box then shows it.
  await expect(page.locator('[data-testid="field"]').first()).toContainText('Total 1 file selected')
  const wire = await tripwire(page)
  expect(wire.clicks).toEqual([])
  expect(wire.submits).toBe(0)
})
