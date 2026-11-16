import { expect, test } from '@playwright/test'

test('profile edits shrink the checklist; prep copies profile fields and is shown next to Apply', async ({ page }) => {
  await page.goto('/#profile')
  const checklist = page.getByTestId('checklist')
  await expect(checklist).toContainText('First name')
  const before = await checklist.locator('li').count()
  await page.locator('[id="contact.first_name"]').fill('Test')
  await page.locator('[id="contact.email"]').fill('test.person@example.com')
  await page.locator('[id="eligibility.authorized_to_work_us"]').selectOption('yes')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('button', { name: 'Saved' })).toBeVisible()
  await expect(checklist.locator('li')).toHaveCount(before - 3)

  // Prep for a role whose form needs an account: the standard checklist, filled from the profile
  await page.goto('/#roles')
  await page.getByLabel('Search roles').fill('Zzsynthetic Co 000')
  await page.getByTestId('role-row').first().getByRole('button', { name: 'Prep' }).click()
  const panel = page.getByRole('complementary', { name: 'Prep panel' })
  await panel.getByRole('button', { name: 'Generate prep' }).click()
  // Which resume goes with this role, why, and a switch for this role only.
  await expect(panel.getByTestId('prep-resume')).toContainText('Send:')
  await expect(panel.getByTestId('prep-resume')).toContainText('because')
  await expect(panel.getByLabel('Resume for this role')).toHaveValue('')
  const fieldsTable = panel.getByRole('region', { name: 'Form fields' })
  await expect(fieldsTable).toContainText('Test')
  await expect(fieldsTable).toContainText('test.person@example.com')
  await expect(fieldsTable.locator('tr', { hasText: 'legally authorized' })).toContainText('Yes')
  await expect(fieldsTable.locator('tr', { hasText: 'Phone' })).toContainText('[NEEDS YOUR INPUT')
  await panel.getByRole('button', { name: 'Close prep' }).click()

  // Apply opens the panel when prep exists
  await page.getByTestId('role-row').first().getByRole('button', { name: 'Apply' }).click()
  await expect(panel).toBeVisible()
})
