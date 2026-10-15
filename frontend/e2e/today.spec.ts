import { expect, test } from '@playwright/test'

test('Today shows the headline, new roles Easy first, OA deadlines and follow-ups', async ({ page }) => {
  await page.goto('/#today')
  await expect(page.getByTestId('today-headline')).toHaveText(/\d+ new roles?, \d+ Easy apply/)
  const firstNew = page.getByTestId('today-new').locator('li').first()
  await expect(firstNew).toBeVisible()
  await expect(page.getByRole('region', { name: 'OA deadlines' })).toContainText('Testable Inc')
  const follow = page.getByRole('region', { name: 'Follow-ups due' })
  await expect(follow).toContainText('Oldco Robotics')
  await expect(follow).toContainText('Quietcorp')
  // Easy apply roles are listed before the others
  const chips = await page.getByTestId('today-new').locator('li > span:first-child').allTextContents()
  const firstOther = chips.findIndex((c) => c === 'Workday')
  const lastEasy = chips.map((c) => c === 'Lever').lastIndexOf(true)
  if (firstOther >= 0 && lastEasy >= 0) expect(lastEasy).toBeLessThan(firstOther)
})
