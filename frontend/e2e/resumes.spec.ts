import { expect, test } from '@playwright/test'

test('a resume per role type: pick bullets, preview the PDF, and use it for that role type', async ({ page }) => {
  await page.goto('/#profile')
  // A project with two bullets, added the usual way.
  const projects = page.getByRole('region', { name: 'Projects' })
  await projects.getByRole('button', { name: 'Add project' }).click()
  const item = projects.locator('div.rounded-lg').last()
  await item.getByLabel('Name', { exact: true }).fill('Zz Raft Store')
  await item.getByLabel('Bullets (one per line, exactly as on your resume)').fill('Built leader election in Go.\nWrote a chaos test harness.')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('button', { name: 'Saved' })).toBeVisible()

  const card = page.getByRole('region', { name: 'Resumes by role type' })
  await card.getByRole('tab', { name: /Software/ }).click()
  await expect(card.getByText('Zz Raft Store')).toBeVisible()
  await expect(card.getByTestId('resume-status')).toContainText('the default resume')

  // Leave one bullet off the Software resume only.
  await card.getByRole('checkbox', { name: 'Wrote a chaos test harness.' }).click()
  await expect(card.getByRole('checkbox', { name: 'Wrote a chaos test harness.' })).not.toBeChecked()
  await card.getByRole('tab', { name: /Quant/ }).click()
  await expect(card.getByRole('checkbox', { name: 'Wrote a chaos test harness.' })).toBeChecked()
  await card.getByRole('tab', { name: /Software/ }).click()

  await card.getByRole('button', { name: 'Build preview' }).click()
  await expect(card.getByTitle('Software resume preview')).toBeVisible({ timeout: 30_000 })
  await expect(card.getByTestId('resume-status')).toContainText('1 page')
  const pdf = await page.request.get('/api/resumes/software/pdf')
  expect((await pdf.body()).subarray(0, 4).toString()).toBe('%PDF')

  await card.getByRole('button', { name: 'Use for Software roles' }).click()
  await expect(card.getByTestId('resume-status')).toContainText('this built resume')
  await expect(card.getByRole('button', { name: 'In use' })).toBeDisabled()
  // The Documents section now points at the built file.
  await expect(page.getByRole('region', { name: 'Documents' })).toContainText('profile/resumes/generated/software.pdf')
})
