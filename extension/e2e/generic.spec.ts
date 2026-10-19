import { expect, test, tripwire } from './fixtures'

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
