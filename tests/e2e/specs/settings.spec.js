// Настройки: оверлей поверх экрана, размытие фона, закрытие по клику вне
// панели и Esc, переключение темы и языка (RU/EN).
const { test, expect } = require('@playwright/test');
const { login, expectScreenshot } = require('../helpers');

async function openSettings(page) {
  await page.locator('#settings-toggle').click();
  await expect(page.locator('#settings-overlay')).toHaveClass(/open/);
}

test('настройки открываются оверлеем и закрываются кликом вне панели', async ({ page }) => {
  await login(page);
  await page.goto('/');
  await expect(page.locator('#settings-overlay')).not.toHaveClass(/open/);
  await openSettings(page);

  // Фон под панелью размыт, панель — диалог над текущим экраном
  const backdrop = page.locator('.settings-backdrop');
  await expect(backdrop).toBeVisible();
  const filter = await backdrop.evaluate(el => getComputedStyle(el).backdropFilter
    || getComputedStyle(el).webkitBackdropFilter);
  expect(filter).toContain('blur');
  await expect(page.locator('#settings-panel')).toHaveAttribute('role', 'dialog');

  // Клик по затемнённому фону вне панели закрывает настройки
  await page.mouse.click(8, 8);
  await expect(page.locator('#settings-overlay')).not.toHaveClass(/open/);
});

test('размытие плавно меняется и учитывает настройку уменьшения движения', async ({ page }) => {
  await login(page);
  await page.goto('/');
  const backdrop = page.locator('.settings-backdrop');
  const transition = await backdrop.evaluate(el => getComputedStyle(el).transitionProperty);
  expect(transition).toContain('backdrop-filter');
  await openSettings(page);
  await expect.poll(async () => backdrop.evaluate(el => getComputedStyle(el).backdropFilter))
    .toContain('blur(7px)');
  await page.keyboard.press('Escape');
  await expect.poll(async () => backdrop.evaluate(el => getComputedStyle(el).backdropFilter))
    .toContain('blur(0px)');

  await page.emulateMedia({ reducedMotion: 'reduce' });
  await openSettings(page);
  expect(await backdrop.evaluate(el => getComputedStyle(el).transitionDuration)).toBe('0s');
  expect(await backdrop.evaluate(el => getComputedStyle(el).backdropFilter)).toContain('blur(7px)');
});

test('Esc закрывает настройки, кнопка ✕ тоже', async ({ page }) => {
  await login(page);
  await page.goto('/');
  await openSettings(page);
  await page.keyboard.press('Escape');
  await expect(page.locator('#settings-overlay')).not.toHaveClass(/open/);

  await openSettings(page);
  await page.locator('.settings-close-btn').click();
  await expect(page.locator('#settings-overlay')).not.toHaveClass(/open/);
});

test('прямой адрес /settings/ открывает оверлей над главной', async ({ page }) => {
  await login(page);
  await page.goto('/settings/');
  await expect(page).toHaveURL(/panel=settings/);
  await expect(page.locator('#settings-overlay')).toHaveClass(/open/);
  // Под оверлеем настоящая страница, а не пустой экран
  await expect(page.locator('.character-card').first()).toBeAttached();
});

test('переключение на светлую и дополнительные темы', async ({ page }, testInfo) => {
  await login(page);
  await page.goto('/?panel=settings');
  // Пользователь общий для проектов — сначала явно возвращаем тёмную
  await page.click('label.theme-option:has(input[name="theme"][value="dark"])');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await page.click('label.theme-option:has(input[name="theme"][value="light"])');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await expect(page.locator('input[name="theme"][value="light"]')).toBeChecked();
  await expectScreenshot(page, testInfo, 'settings-light.png', { fullPage: true });
  // Перезагрузка сохраняет выбор и открытую панель
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await expect(page.locator('input[name="theme"][value="light"]')).toBeChecked();
  // Проверяем переключение на новую тему (Gruvbox Dark) и обновление meta theme-color
  await page.click('label.theme-option:has(input[name="theme"][value="gruvbox-dark"])');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'gruvbox-dark');
  await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute('content', '#242424');
  await page.click('label.theme-option:has(input[name="theme"][value="dark"])');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
});

test('смена акцентного цвета', async ({ page }) => {
  await login(page);
  await page.goto('/?panel=settings');
  await page.click('label.color-option:has(input[value="blue"])');
  await expect(page.locator('input[name="accent_color"][value="blue"]')).toBeChecked();
  await page.reload();
  await expect(page.locator('input[name="accent_color"][value="blue"]')).toBeChecked();
});

test('переключение языка RU/EN в настройках и сохранение выбора', async ({ page }) => {
  await login(page);
  await page.goto('/?panel=settings');
  const panel = page.locator('#settings-panel');

  await page.click('label.theme-option:has(input[name="language"][value="en"])');
  await expect(panel).toContainText('Interface language');
  await expect(panel).toContainText('Accent color');
  await expect(page.locator('html')).toHaveAttribute('lang', 'en');
  // Язык сохраняется: панель остаётся открытой после перерисовки
  await expect(page.locator('#settings-overlay')).toHaveClass(/open/);
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('lang', 'en');

  await page.click('label.theme-option:has(input[name="language"][value="ru"])');
  await expect(panel).toContainText('Акцентный цвет');
  await expect(page.locator('html')).toHaveAttribute('lang', 'ru');
});

test('английский язык интерфейса после входа', async ({ page }) => {
  await login(page);
  await page.goto('/?panel=settings');
  await page.click('label.theme-option:has(input[name="language"][value="en"])');
  // Смена языка перезагружает страницу — дожидаемся её, иначе goto
  // конкурирует с навигацией из saveSetting (net::ERR_ABORTED).
  await expect(page.locator('html')).toHaveAttribute('lang', 'en');
  await page.goto('/');
  await expect(page.locator('h1')).toHaveText('Characters');
  await expect(page.locator('#character-search')).toHaveAttribute('placeholder', /Search characters/);
  await page.goto('/leaderboard/');
  await expect(page.locator('h1')).toContainText('Leaderboard');
  // Возвращаем русский, чтобы не влиять на другие спеки; дожидаемся
  // перезагрузки — настройка сохраняется на сервере до навигации.
  await page.goto('/?panel=settings');
  await page.click('label.theme-option:has(input[name="language"][value="ru"])');
  await expect(page.locator('html')).toHaveAttribute('lang', 'ru');
});

test('клавиатура остаётся в настройках, фокус возвращается к кнопке', async ({ page }) => {
  await login(page);
  const toggle = page.locator('#settings-toggle');
  await toggle.focus();
  await page.keyboard.press('Enter');
  const panel = page.locator('#settings-panel');
  await expect(panel).toBeFocused();
  await page.keyboard.press('Shift+Tab');
  expect(await panel.evaluate(el => el.contains(document.activeElement))).toBe(true);
  await page.keyboard.press('Tab');
  expect(await panel.evaluate(el => el.contains(document.activeElement))).toBe(true);
  const selectedTheme = panel.locator('input[name="theme"]:checked');
  await selectedTheme.focus();
  await expect(selectedTheme).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(toggle).toBeFocused();
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
});

test('прямое открытие настроек синхронизирует состояние кнопки', async ({ page }) => {
  await login(page);
  await page.goto('/?panel=settings');
  await expect(page.locator('#settings-toggle')).toHaveAttribute('aria-expanded', 'true');
  await page.keyboard.press('Escape');
  await expect(page.locator('#settings-toggle')).toBeFocused();
});
