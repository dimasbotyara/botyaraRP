// Настройки: переключение темы и акцента, светлая тема на скриншоте.
const { test, expect } = require('@playwright/test');
const { login, expectScreenshot } = require('../helpers');

test('переключение на светлую тему', async ({ page }, testInfo) => {
  await login(page);
  await page.goto('/settings/');
  // Пользователь общий для проектов — сначала явно возвращаем тёмную
  await page.check('input[name="theme"][value="dark"]');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await page.check('input[name="theme"][value="light"]');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await expectScreenshot(page, testInfo, 'settings-light.png', { fullPage: true });
  // Перезагрузка сохраняет выбор
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
});

test('смена акцентного цвета', async ({ page }) => {
  await login(page);
  await page.goto('/settings/');
  const accent = page.locator('input[name="accent_color"][value="blue"]');
  await accent.check();
  await page.reload();
  await expect(page.locator('input[name="accent_color"][value="blue"]')).toBeChecked();
});
