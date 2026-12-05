// Доступ к публичным и приватным аватарам через проверяющий права маршрут.
const { test, expect } = require('@playwright/test');
const { login } = require('../helpers');

const OWNER = 'avatar-owner';
const OWNER_PASSWORD = 'avatar-owner-password-123';
const READER = 'avatar-reader';
const READER_PASSWORD = 'avatar-reader-password-123';

function expectPng(response) {
  expect(response.status()).toBe(200);
  expect(response.headers()['content-type']).toContain('image/png');
}

test('публичный аватар работает без входа, legacy static URL закрыт', async ({ page }) => {
  await login(page);
  const publicAvatar = page.locator('.character-card img.character-avatar[alt="Алиса"]');
  await expect(publicAvatar).toBeVisible();
  const avatarUrl = await publicAvatar.getAttribute('src');
  expect(avatarUrl).toMatch(/^\/character\/avatar\/\d+$/);

  await page.context().clearCookies();
  expectPng(await page.request.get(avatarUrl));
  expect((await page.request.get('/static/uploads/public-e2e.png')).status()).toBe(404);
});

test('приватный аватар доступен владельцу, но не анониму и не другому аккаунту', async ({ page }) => {
  // Демо-администратор видит тестовую приватную карточку и помогает получить
  // адрес маршрута; проверяемые запросы затем идут анонимно и от обычных аккаунтов.
  await login(page);
  const privateAvatar = page.locator('.character-card img.character-avatar[alt="Приватный персонаж"]');
  await expect(privateAvatar).toBeVisible();
  const avatarUrl = await privateAvatar.getAttribute('src');
  expect(avatarUrl).toMatch(/^\/character\/avatar\/\d+$/);

  await page.context().clearCookies();
  expect((await page.request.get(avatarUrl)).status()).toBe(404);

  await login(page, READER, READER_PASSWORD);
  expect((await page.request.get(avatarUrl)).status()).toBe(404);

  await page.context().clearCookies();
  await login(page, OWNER, OWNER_PASSWORD);
  expectPng(await page.request.get(avatarUrl));
});
