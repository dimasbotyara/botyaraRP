// E2E и визуальные регрессии (аудит п. 44).
// Приложение поднимается самим Playwright: tests/e2e/run_app.py сеет
// демо-данные во временную базу и запускает рядом фейковый LM Studio.
const { defineConfig, devices } = require('@playwright/test');

const PORT = process.env.E2E_PORT || '5111';

module.exports = defineConfig({
  testDir: './tests/e2e/specs',
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 30_000,
  expect: {
    toHaveScreenshot: {
      // Шрифты/антиалиасинг слегка пляшут между платформами
      maxDiffPixelRatio: 0.01,
      animations: 'disabled',
    },
  },
  reporter: process.env.CI ? [['github'], ['html', { open: 'never' }]] : [['list']],
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    // Детерминизм скриншотов
    locale: 'ru-RU',
    timezoneId: 'UTC',
    colorScheme: 'dark',
  },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 800 } } },
    { name: 'mobile', use: { ...devices['Pixel 7'] } },
  ],
  webServer: {
    command: `python tests/e2e/run_app.py --port ${PORT}`,
    url: `http://127.0.0.1:${PORT}/healthz`,
    timeout: 60_000,
    reuseExistingServer: !process.env.CI,
    env: { E2E_PORT: PORT },
  },
});
