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

test('Ready to apply starts an apply session; the banner moves through it', async ({ page }) => {
  await page.goto('/#today')
  const ready = page.getByTestId('today-ready')
  await expect(ready.locator('li')).toHaveCount(3)
  await expect(page.getByTestId('autoprep-status')).toContainText('Prepared in the background after each sync')
  await page.getByTestId('start-session').click()
  const banner = page.getByTestId('session-banner')
  await expect(banner).toContainText('Apply session 1 of 3')
  await banner.getByRole('button', { name: 'Skip' }).click()
  await expect(banner).toContainText('Apply session 2 of 3')
  await expect(banner).toContainText('1 skipped')
  await banner.getByRole('button', { name: 'Stop' }).click()
  await expect(banner).toHaveCount(0)
})
