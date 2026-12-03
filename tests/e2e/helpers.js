// Общие помощники e2e (аудит п. 44).
const fs = require('fs');
const path = require('path');
const { expect } = require('@playwright/test');

const DEMO_USER = 'demo';
const DEMO_PASSWORD = 'demo-password-123';

async function login(page, username = DEMO_USER, password = DEMO_PASSWORD) {
  await page.goto('/auth/login');
  await page.fill('#username', username);
  await page.fill('#password', password);
  await Promise.all([
    page.waitForURL((url) => !url.pathname.startsWith('/auth/')),
    page.click('button[type="submit"]'),
  ]);
}

// Визуальная регрессия с бутстрапом базлайнов: пока эталон не закоммичен,
// скриншот сохраняется как артефакт и тест не падает. Эталоны создаются
// командой `npm run e2e:update` и коммитятся рядом со спеками.
async function expectScreenshot(page, testInfo, name, options = {}) {
  const baseline = testInfo.snapshotPath(name);
  if (!fs.existsSync(baseline)) {
    const shot = testInfo.outputPath(name);
    await fs.promises.mkdir(path.dirname(shot), { recursive: true });
    await page.screenshot({ path: shot, ...options, animations: 'disabled' });
    await testInfo.attach('baseline-missing-' + name, { path: shot, contentType: 'image/png' });
    testInfo.annotations.push({
      type: 'baseline-missing',
      description: `Эталон ${name} не найден — скриншот приложен к отчёту. Создайте эталоны: npm run e2e:update`,
    });
    return;
  }
  await expect(page).toHaveScreenshot(name, options);
}

module.exports = { login, expectScreenshot, DEMO_USER, DEMO_PASSWORD };
