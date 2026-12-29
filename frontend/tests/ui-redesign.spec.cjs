/* eslint-disable @typescript-eslint/no-require-imports */
const { test, expect } = require('@playwright/test');

const baseURL = process.env.UI_TEST_BASE_URL || 'http://localhost:3000';
const target = new URL(baseURL);
if (!['localhost', '127.0.0.1'].includes(target.hostname)) throw new Error('UI tests require a local test server.');

test.beforeEach(async ({ page }) => {
  await page.route('**/*', async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (!['localhost', '127.0.0.1'].includes(url.hostname) || !['GET', 'HEAD'].includes(request.method())) return route.abort();
    return route.continue();
  });
});

for (const layout of [
  { name: 'desktop light', viewport: { width: 1440, height: 900 }, theme: 'light' },
  { name: 'desktop dark', viewport: { width: 1440, height: 900 }, theme: 'dark' },
  { name: 'mobile', viewport: { width: 390, height: 844 }, theme: 'light' },
]) {
  test(`${layout.name}: product tour and synthetic replay`, async ({ page }) => {
    await page.setViewportSize(layout.viewport);
    await page.addInitScript(theme => localStorage.setItem('theme', theme), layout.theme);
    await page.goto(baseURL, { waitUntil: 'load' });
    const tabs = page.getByRole('tablist', { name: 'Explore product features' });
    const review = tabs.getByRole('tab', { name: 'Review' });
    await review.focus();
    await page.keyboard.press('ArrowRight');
    await expect(tabs.getByRole('tab', { name: 'Knowledge' })).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByRole('tabpanel', { name: 'Knowledge' })).toBeVisible();
    const example = page.locator('#example');
    await example.getByRole('button', { name: 'Next' }).click();
    await example.getByRole('button', { name: 'Next' }).click();
    await example.getByRole('button', { name: 'Simulate approval' }).click();
    await expect(example.getByText('No message was sent.', { exact: false })).toBeVisible();
  });

  test(`${layout.name}: synthetic review safeguards`, async ({ page }) => {
    await page.setViewportSize(layout.viewport);
    await page.goto(`${baseURL}/design/review-preview?theme=${layout.theme}`, { waitUntil: 'load' });
    await expect(page.getByText('Design preview · synthetic data')).toBeVisible();
    if (layout.name === 'mobile') await page.getByRole('button', { name: /Order #1048/ }).click();
    await page.getByRole('button', { name: 'Review approval' }).first().click();
    const approval = page.getByRole('dialog');
    await expect(approval.getByText('Approve this issue?')).toBeVisible();
    await expect(approval.getByText('alex@example.invalid')).toBeVisible();
    await approval.getByRole('button', { name: 'Cancel' }).click();
    await page.getByRole('button', { name: 'Reject', exact: true }).first().click();
    const rejection = page.getByRole('dialog');
    await expect(rejection.getByRole('button', { name: 'Confirm reject' })).toBeDisabled();
    await rejection.getByRole('textbox', { name: 'Reason for rejection' }).fill('Needs more context');
    await expect(rejection.getByRole('button', { name: 'Confirm reject' })).toBeEnabled();
    await rejection.getByRole('button', { name: 'Cancel' }).click();
    if (layout.name === 'mobile') {
      await page.getByRole('button', { name: 'Back to queue' }).click();
      await expect(page.getByText('Waiting for review')).toBeVisible();
    }
  });
}
