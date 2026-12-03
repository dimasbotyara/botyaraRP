/* Тесты безопасного markdown-рендерера (аудит п. 38).
 * Запуск: node tests/test_markdown.js
 */
const fs = require('fs');
const path = require('path');
const vm = require('vm');

// Минимальный DOM-шим: main.js при загрузке вешает обработчики и
// создаёт toast-контейнер; для тестов рендерера DOM не нужен.
const elementStub = () => ({
    setAttribute() {}, getAttribute() { return null; }, appendChild() {},
    addEventListener() {}, remove() {}, style: {},
    classList: { add() {}, toggle() {}, remove() {} },
});
global.document = {
    querySelector: () => null,
    querySelectorAll: () => [],
    getElementById: () => null,
    addEventListener() {},
    createElement: elementStub,
    body: { appendChild() {} },
    documentElement: { getAttribute: () => 'dark', setAttribute() {} },
};
global.window = { location: { origin: 'http://localhost' } };
global.navigator = {};
global.ICONS_URL = '/static/icons.svg';

const code = fs.readFileSync(path.join(__dirname, '..', 'static', 'js', 'main.js'), 'utf8');
vm.runInThisContext(code, { filename: 'main.js' });

let passed = 0;
let failed = 0;
function check(name, condition, details) {
    if (condition) { passed++; }
    else { failed++; console.error('FAIL: ' + name + (details ? '\n  ' + details : '')); }
}

// --- escapeHtml ---
check('escapeHtml экранирует теги',
    escapeHtml('<img src=x onerror=alert(1)>') === '&lt;img src=x onerror=alert(1)&gt;');
check('escapeHtml экранирует кавычки',
    escapeHtml('"\'').includes('&quot;') && escapeHtml('"\'').includes('&#39;'));

// --- XSS ---
const xss1 = renderMarkdown('<script>alert(1)</script>');
check('script-теги экранируются', !xss1.includes('<script>') && xss1.includes('&lt;script&gt;'), xss1);

const xss2 = renderMarkdown('<img src=x onerror=alert(1)>');
check('img/onerror экранируется', !xss2.includes('<img'), xss2);

const xss3 = renderMarkdown('[клик](javascript:alert(1))');
check('javascript: ссылки не создаются', !xss3.includes('<a') && !xss3.includes('href'), xss3);

const xss4 = renderMarkdown('[клик](data:text/html;base64,PHNjcmlwdD4=)');
check('data: ссылки не создаются', !xss4.includes('<a'), xss4);

const xss5 = renderMarkdown('[x](https://e.com/"onmouseover="alert(1))');
check('кавычки в href экранированы', !/href="[^"]*"[^>]*onmouseover/.test(xss5) || xss5.includes('&quot;'), xss5);

const xss6 = renderMarkdown('**<svg onload=alert(1)>**');
check('svg внутри выделения экранируется', !xss6.includes('<svg'), xss6);

const xss7 = renderMarkdown('`<script>x</script>`');
check('код экранирует содержимое', xss7.includes('&lt;script&gt;') && !xss7.includes('<script>'), xss7);

// --- Форматирование ---
check('жирный', renderMarkdown('**bold**') === '<strong>bold</strong>');
check('курсив', renderMarkdown('*it*') === '<em>it</em>');
check('жирный курсив', renderMarkdown('***bi***') === '<strong><em>bi</em></strong>');
check('зачёркнутый', renderMarkdown('~~del~~') === '<del>del</del>');
check('инлайн-код', renderMarkdown('`a+b`') === '<code class="md-code">a+b</code>');

const link = renderMarkdown('[сайт](https://example.com)');
check('https-ссылки разрешены', link.includes('href="https://example.com"') && link.includes('rel="noopener noreferrer"'), link);

const block = renderMarkdown('до\n```js\nlet a = 1 < 2;\n```\nпосле');
check('блок кода', block.includes('<pre class="md-code-block">') && block.includes('let a = 1 &lt; 2;'), block);

const list = renderMarkdown('- один\n- два');
check('маркированный список', list.includes('<ul class="md-list">') && list.includes('<li>один</li>'), list);

const olist = renderMarkdown('1. первый\n2. второй');
check('нумерованный список', olist.includes('<ol class="md-list">') && olist.includes('<li>первый</li>'), olist);

// --- Переносы строк (аудит п. 36): ровно один <br> на перенос ---
check('перенос строки → один <br>', renderMarkdown('a\nb') === 'a<br>b');
check('пустая строка → два <br>', renderMarkdown('a\n\nb') === 'a<br><br>b');
check('список не окружается <br>', !renderMarkdown('- a\n- b').includes('<br>'));

console.log(`markdown tests: ${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
