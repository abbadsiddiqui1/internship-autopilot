import { expect, test, type Locator, type Page } from '@playwright/test'

async function drag(page: Page, from: Locator, to: Locator) {
  const a = (await from.boundingBox())!
  const b = (await to.boundingBox())!
  await page.mouse.move(a.x + a.width / 2, a.y + a.height / 2)
  await page.mouse.down()
  const steps = 12
  for (let i = 1; i <= steps; i++) {
    await page.mouse.move(a.x + a.width / 2 + ((b.x + b.width / 2 - a.x - a.width / 2) * i) / steps, a.y + a.height / 2 + ((b.y + 40 - a.y - a.height / 2) * i) / steps)
  }
  await page.mouse.up()
  // dnd-kit swallows clicks for 50 ms after a drop; a person never clicks that fast
  await page.waitForTimeout(100)
}

test.beforeEach(async ({ page }) => {
  await page.goto('/#applications')
  await expect(page.getByTestId('app-card').first()).toBeVisible()
})

test('flags appear for seeded old applications', async ({ page }) => {
  await expect(page.getByLabel('Oldco Robotics: Software Intern')).toContainText('Follow up?')
  await expect(page.getByLabel('Quietcorp: Data Intern')).toContainText('Gone quiet')
  await expect(page.getByLabel('Testable Inc: Platform Intern')).toContainText('OA due soon')
  await expect(page.getByLabel('Freshstart: ML Intern')).not.toContainText(/Follow up|Gone quiet|OA due/)
  await expect(page.getByTestId('stats')).toContainText('Response rate')
})

test('dragging a card changes its status and writes an event', async ({ page, request }) => {
  const card = page.getByLabel('Freshstart: ML Intern')
  await expect(page.getByTestId('column-Applied')).toContainText('Freshstart')
  await drag(page, card, page.getByTestId('column-Interview'))
  await expect(page.getByTestId('column-Interview')).toContainText('Freshstart')
  await expect(page.getByRole('dialog')).toHaveCount(0) // a drag isn't a click
  const apps = (await (await request.get('/api/applications')).json()).applications
  const app = apps.find((a: { company: string }) => a.company === 'Freshstart')
  expect(app.status).toBe('Interview')
  expect(app.history.at(-1)).toMatchObject({ from_status: 'Applied', to_status: 'Interview' })
  // history is visible in the card's details
  await page.getByLabel('Freshstart: ML Intern').click()
  await expect(page.getByTestId('history')).toContainText('Applied → Interview')
})

test('add an application for a role from elsewhere, then edit it in the table', async ({ page, request }) => {
  await page.getByRole('button', { name: 'Add application' }).click()
  await page.getByLabel('Company').fill('Elsewhere LLC')
  await page.getByLabel('Role').fill('Research Intern')
  await page.getByLabel('Link').fill('https://elsewhere.example/jobs/1')
  await page.getByRole('button', { name: 'Add', exact: true }).click()
  await expect(page.getByTestId('column-Applied')).toContainText('Elsewhere LLC')

  await page.getByRole('tab', { name: 'Table' }).click()
  const next = page.getByLabel('Next step for Elsewhere LLC')
  await next.fill('Email the recruiter')
  await next.blur()
  await page.getByLabel('Status for Elsewhere LLC').selectOption('OA')
  await expect.poll(async () => {
    const apps = (await (await request.get('/api/applications')).json()).applications
    const a = apps.find((x: { company: string }) => x.company === 'Elsewhere LLC')
    return [a.status, a.next_step]
  }).toEqual(['OA', 'Email the recruiter'])
})
