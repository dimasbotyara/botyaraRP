// Админка: доступ админа, страницы, скриншот.
const { test, expect } = require('@playwright/test');
const { login, expectScreenshot } = require('../helpers');

test('админ видит панель и разделы', async ({ page }, testInfo) => {
  await login(page);
  await page.goto('/admin/');
  await expect(page.locator('body')).not.toContainText('Нет прав');
  await expectScreenshot(page, testInfo, 'admin.png', { fullPage: true });

  await page.goto('/admin/users');
  await expect(page.locator('body')).toContainText('demo');

  await page.goto('/admin/logs');
  await expect(page.locator('.logs-list, .log-entry, table').first()).toBeVisible();
});
