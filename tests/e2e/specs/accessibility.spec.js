// Автоматический аудит WCAG дополняет, но не заменяет ручную проверку.
const { test, expect } = require('@playwright/test');
const AxeBuilder = require('@axe-core/playwright').default;
const { login } = require('../helpers');

async function checkAccessibility(page) {
  const results = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
    .analyze();
  expect(results.violations.map(v => ({
    id: v.id, nodes: v.nodes.map(n => ({ target: n.target, summary: n.failureSummary })),
  }))).toEqual([]);
}

for (const [name, path, authenticated] of [
  ['registration', '/auth/register', false],
  ['login', '/auth/login', false],
  ['chat', '/chat/character/1', true],
  ['settings dialog', '/?panel=settings', true],
  ['admin', '/admin/', true],
]) {
  test(`axe: ${name}`, async ({ page }) => {
    if (authenticated) await login(page);
    await page.goto(path);
    // Аудит базовой темы не зависит от настроек, сохранённых другими тестами.
    await page.locator('html').evaluate(el => el.setAttribute('data-theme', 'dark'));
    await checkAccessibility(page);
  });
}

test('registration: server validation errors are announced by their fields', async ({ page }) => {
  await page.goto('/auth/register');
  await page.fill('#username', 'a');
  await page.fill('#password', '123');
  // Проверяем ответ сервера, а не только встроенную проверку браузера.
  await page.locator('form.auth-form').evaluate(form => form.submit());
  await expect(page.locator('#password')).toHaveAttribute('aria-invalid', 'true');
  await expect(page.locator('#password')).toHaveAttribute('aria-describedby', 'password-errors');
  await expect(page.locator('#password-errors')).not.toBeEmpty();
  await checkAccessibility(page);
});

test('keyboard focus is visible on the settings radio group', async ({ page }) => {
  await login(page);
  await page.goto('/?panel=settings');
  const radio = page.locator('input[name="theme"]:checked');
  await radio.focus();
  await expect(radio).toBeFocused();
  const outline = await radio.evaluate(el => getComputedStyle(el.nextElementSibling).outlineStyle);
  expect(outline).not.toBe('none');
});

test('registration remains usable at 200% zoom', async ({ page }) => {
  await page.goto('/auth/register');
  await page.evaluate(() => { document.body.style.zoom = '2'; });
  for (const selector of ['#username', '#password', 'button[type="submit"]']) {
    const control = page.locator(selector);
    await expect(control).toBeVisible();
    await control.focus();
    await expect(control).toBeFocused();
    const fits = await control.evaluate(el => {
      const rect = el.getBoundingClientRect();
      return rect.left >= 0 && rect.right <= document.documentElement.clientWidth + 1;
    });
    expect(fits, `${selector} должен помещаться по ширине`).toBe(true);
  }
});
