// Главная: карточки, поиск, скриншоты (аудит п. 44).
const { test, expect } = require('@playwright/test');
const { login, expectScreenshot } = require('../helpers');

test.beforeEach(async ({ page }) => {
  await login(page);
});

test('карточка персонажа видна и ведёт в чат', async ({ page }, testInfo) => {
  const card = page.locator('.character-card', { hasText: 'Алиса' });
  await expect(card).toBeVisible();
  await expectScreenshot(page, testInfo, 'main.png', { fullPage: true });
  await card.locator('a.character-card-link').click();
  await expect(page).toHaveURL(/\/chat\/character\/\d+/);
});

test('поиск фильтрует персонажей', async ({ page }) => {
  await page.fill('#character-search', 'Несуществующий');
  await expect(page.locator('.character-card')).toHaveCount(0, { timeout: 5000 });
  await page.fill('#character-search', 'Алиса');
  await expect(page.locator('.character-card', { hasText: 'Алиса' })).toBeVisible({ timeout: 5000 });
});
