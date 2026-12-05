// Карточки персонажей (план, этап 5): экспорт JSON и импорт JSON/PNG.
// Импорт создаёт персонажа текущему пользователю и открывает его чат.
const { test, expect } = require('@playwright/test');
const { login } = require('../helpers');

test('экспорт карточки в JSON', async ({ page }) => {
  await login(page);
  // Кнопки экспорта есть и на странице редактирования, и на странице чата.
  await page.goto('/character/edit/1');
  const link = page.locator('a[href^="/character/export/1"]').first();
  await expect(link).toBeVisible();
  const downloadPromise = page.waitForEvent('download');
  await link.click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toContain('card.json');
});

test('импорт карточки JSON создаёт персонажа', async ({ page }) => {
  await login(page);
  const card = {
    spec: 'tavern-v2',
    name: 'Импортированный герой',
    description: 'Описание из карточки',
    personality: 'Дружелюбный',
    first_mes: 'Привет, {{user}}! Я {{char}}.',
  };
  await page.goto('/character/import');
  await page.setInputFiles('#card-file', {
    name: 'hero.card.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(card)),
  });
  await page.click('#card-import-btn');
  // Импорт сразу создаёт чат: редирект содержит chat_id.
  await page.waitForURL(/\/chat\/character\/\d+.*chat_id=\d+/);
  await expect(page.locator('.chat-layout')).toHaveAttribute('data-character-name', 'Импортированный герой');
  // Плейсхолдеры подставлены в приветствие при создании чата.
  await expect(page.locator('#chat-messages .message-bot').first()).toContainText('Привет, demo!');
});
