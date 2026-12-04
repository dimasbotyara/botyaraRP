// Авторизация: рендер, ошибка, успешный вход (аудит п. 44).
const { test, expect } = require('@playwright/test');
const { login, expectScreenshot, DEMO_PASSWORD } = require('../helpers');

test('страница входа рендерится', async ({ page }, testInfo) => {
  await page.goto('/auth/login');
  await expect(page.locator('#username')).toBeVisible();
  await expect(page.locator('#password')).toBeVisible();
  await expectScreenshot(page, testInfo, 'login.png', { fullPage: true });
});

test('неверный пароль показывает ошибку', async ({ page }) => {
  await page.goto('/auth/login');
  await page.fill('#username', 'demo');
  await page.fill('#password', 'wrong-password');
  await page.click('button[type="submit"]');
  await expect(page.locator('.flash-container')).toContainText(/Неверный|неверн/);
});

test('успешный вход ведёт на главную', async ({ page }) => {
  await login(page, 'demo', DEMO_PASSWORD);
  await expect(page).toHaveURL(/\/$|\?/);
  await expect(page.locator('.character-card').first()).toBeVisible();
});

test('выход через POST-форму в навбаре', async ({ page }) => {
  await login(page);
  await page.locator('.nav-logout-btn').click();
  await expect(page).toHaveURL(/\/auth\/login/);
  // После выхода главная требует вход
  await page.goto('/');
  await expect(page).toHaveURL(/\/auth\/login/);
});

test('ник сохраняется при смене языка и переключении вход/регистрация', async ({ page }) => {
  await page.goto('/auth/login');
  await page.fill('#username', 'my_test_nick');
  await page.click('.auth-language-link[hreflang="en"]');
  await expect(page.locator('html')).toHaveAttribute('lang', 'en');
  await expect(page.locator('#username')).toHaveValue('my_test_nick');
  await page.click('.auth-switch a');
  await expect(page).toHaveURL(/\/auth\/register/);
  await expect(page.locator('#username')).toHaveValue('my_test_nick');
  await page.click('.auth-language-link[hreflang="ru"]');
  await expect(page.locator('html')).toHaveAttribute('lang', 'ru');
  await expect(page.locator('#username')).toHaveValue('my_test_nick');
});
