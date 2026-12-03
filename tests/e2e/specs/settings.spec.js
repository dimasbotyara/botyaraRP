// Настройки: переключение темы и акцента, светлая тема на скриншоте.
// Радиокнопки визуально скрыты (display:none) — кликаем по label.
const { test, expect } = require('@playwright/test');
const { login, expectScreenshot } = require('../helpers');

test('переключение на светлую тему', async ({ page }, testInfo) => {
  await login(page);
  await page.goto('/settings/');
  // Пользователь общий для проектов — сначала явно возвращаем тёмную
  await page.click('label.theme-option:has(input[value="dark"])');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await page.click('label.theme-option:has(input[value="light"])');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await expect(page.locator('input[name="theme"][value="light"]')).toBeChecked();
  await expectScreenshot(page, testInfo, 'settings-light.png', { fullPage: true });
  // Перезагрузка сохраняет выбор
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
});

test('смена акцентного цвета', async ({ page }) => {
  await login(page);
  await page.goto('/settings/');
  await page.click('label.color-option:has(input[value="blue"])');
  await expect(page.locator('input[name="accent_color"][value="blue"]')).toBeChecked();
  await page.reload();
  await expect(page.locator('input[name="accent_color"][value="blue"]')).toBeChecked();
});
