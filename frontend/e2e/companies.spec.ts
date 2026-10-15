import { expect, test } from '@playwright/test'

test('companies are grouped, Watch persists, and roles link jumps to the Roles tab', async ({ page, request }) => {
  await page.goto('/#companies')
  const hiring = page.getByRole('region', { name: 'Hiring interns now' })
  await expect(hiring.getByTestId('company-row').first()).toBeVisible()
  const order = await page.locator('section[aria-label] > h2').allTextContents()
  expect(order[0]).toContain('Hiring interns now')

  const first = hiring.getByTestId('company-row').first()
  const name = (await first.locator('div.font-medium').first().textContent())!.replace(/Easy$/, '').trim()
  await first.getByRole('button', { name: 'Watch' }).click()
  await expect(first.getByRole('button', { name: 'Watching' })).toBeVisible()
  const cos = (await (await request.get('/api/companies')).json()).companies
  expect(cos.find((c: { name: string }) => c.name === name).watch).toBe(true)

  await first.getByRole('button', { name: /open Summer 2027 role/ }).click()
  await expect(page).toHaveURL(/#roles$/)
  await expect(page.getByLabel('Search roles')).toHaveValue(name)
  await expect(page.getByTestId('role-row').first()).toContainText(name)
})
