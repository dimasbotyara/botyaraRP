// Чат: история, markdown, отправка и стриминг с фейковым LM Studio.
const { test, expect } = require('@playwright/test');
const { login, expectScreenshot } = require('../helpers');

test.beforeEach(async ({ page }) => {
  await login(page);
  await page.goto('/chat/character/1');
});

test('история и markdown рендерятся', async ({ page }, testInfo) => {
  // База общая для проектов desktop/mobile и тестов ниже — точный счётчик
  // сообщений не фиксируем, проверяем сид-контент.
  await expect(page.locator('#chat-messages .message-bot').first())
    .toContainText('Привет! Рада тебя видеть.');
  await expect(page.locator('#chat-messages .message-user').first())
    .toContainText('Расскажи о себе.');
  // Markdown из сида: жирный и список
  await expect(page.locator('#chat-messages strong', { hasText: 'Алиса' }).first()).toBeVisible();
  await expect(page.locator('#chat-messages .md-list li').first()).toBeVisible();
  await expectScreenshot(page, testInfo, 'chat.png', {
    fullPage: true,
    mask: [page.locator('.message-time')],
  });
});

test('отправка сообщения и потоковый ответ', async ({ page }) => {
  await page.fill('#chat-input', 'Привет, расскажи что-нибудь');
  await page.click('#send-btn');

  // Сообщение пользователя появилось
  await expect(page.locator('#chat-messages .message-user').last()).toContainText('Привет, расскажи');

  // Кнопка превращается в «стоп» на время генерации
  await expect(page.locator('#send-btn')).toHaveClass(/stop-btn/, { timeout: 10_000 });

  // Ответ модели доехал целиком (маркер конца REPLY заглушки)
  await expect(page.locator('#chat-messages .message-bot').last())
    .toContainText('настоящим сервером LM Studio', { timeout: 20_000 });

  // Генерация завершилась: кнопка снова «отправить»
  await expect(page.locator('#send-btn')).not.toHaveClass(/stop-btn/, { timeout: 10_000 });
});

test('остановка генерации сохраняет частичный ответ', async ({ page }) => {
  await page.fill('#chat-input', 'Ещё вопрос');
  await page.click('#send-btn');
  const stopBtn = page.locator('#send-btn.stop-btn');
  await expect(stopBtn).toBeVisible({ timeout: 10_000 });
  // Ждём первые чанки и останавливаем
  await expect(page.locator('#chat-messages .message-bot').last())
    .toContainText('демо-персонаж', { timeout: 10_000 });
  await stopBtn.click();
  await expect(page.locator('#send-btn')).not.toHaveClass(/stop-btn/, { timeout: 10_000 });
  // Маркер отмены в тексте и бейдж «прервано» — сразу, без перезагрузки
  const lastBot = page.locator('#chat-messages .message-bot').last();
  await expect(lastBot).toContainText('Генерация отменена', { timeout: 5000 });
  await expect(lastBot.locator('.message-cancelled-badge')).toBeVisible({ timeout: 5000 });
});

test('регенерация создаёт вариант и свайпы переключают ответы', async ({ page }) => {
  // План, этап 5: старый ответ сохраняется, кнопка регенерации есть только
  // у последнего ответа, стрелки «◀ i/n ▶» листают варианты.
  await page.fill('#chat-input', 'Какой вариант лучше?');
  await page.click('#send-btn');
  // Дождаться старта: сразу после click POST ещё может не завершиться,
  // а отсутствие stop-btn тогда относится к предыдущему состоянию.
  await expect(page.locator('#send-btn')).toHaveClass(/stop-btn/, { timeout: 10_000 });
  await expect(page.locator('#send-btn')).not.toHaveClass(/stop-btn/, { timeout: 20_000 });

  const lastBot = page.locator('#chat-messages .message-bot').last();
  await expect(lastBot.locator('button[aria-label="Регенерировать ответ"]')).toBeVisible();
  // У более раннего ответа кнопки регенерации нет
  await expect(page.locator('#chat-messages .message-bot').first()
    .locator('button[aria-label="Регенерировать ответ"]')).toHaveCount(0);

  await lastBot.locator('button[aria-label="Регенерировать ответ"]').click();
  await expect(page.locator('#chat-messages .message-bot').last())
    .toContainText('настоящим сервером LM Studio', { timeout: 20_000 });

  const switcher = page.locator('.variant-switcher').last();
  await expect(switcher).toBeVisible({ timeout: 10_000 });
  await expect(switcher.locator('.variant-counter')).toHaveText('2/2');

  // Листаем на первый вариант — счётчик 1/2 (ждём ответа сервера)
  await switcher.locator('[data-direction="prev"]').click();
  await expect(switcher.locator('.variant-counter')).toHaveText('1/2', { timeout: 10_000 });
  await expect(switcher.locator('[data-direction="prev"]')).toBeDisabled();
  // И обратно на второй
  await switcher.locator('[data-direction="next"]').click();
  await expect(switcher.locator('.variant-counter')).toHaveText('2/2', { timeout: 10_000 });
  await expect(switcher.locator('[data-direction="next"]')).toBeDisabled();
});

test('индикатор контекста показывает занятые токены', async ({ page }) => {
  const meter = page.locator('#context-meter');
  await expect(meter).toBeVisible();
  const value = meter.locator('.context-meter-value');
  await expect(value).toContainText(/\d+ \/ \d+/);
  // Предыдущая генерация дошла до конца и заглушка LM Studio прислала
  // usage: показаны точные токены модели без знака оценки «≈».
  await expect(value).not.toContainText('≈');
  await expect.poll(async () => meter.getAttribute('data-level')).toMatch(/ok|warn|danger/);
});
