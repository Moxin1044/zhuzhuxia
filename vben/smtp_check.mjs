// 检查平台设置中的 SMTP 卡片与测试发送
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const BASE = 'http://127.0.0.1:5666';
const OUT = 'C:/Users/10446/Documents/deepseek-harness/default-workspace/spider-platform/screenshots';
const errors = [];

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
page.on('pageerror', (e) => errors.push(e.message));
page.on('console', (m) => m.type() === 'error' && errors.push(m.text().slice(0, 160)));

await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
await page.locator('input[placeholder="admin"]').first().fill('admin');
await page.locator('input[type="password"]').first().fill('admin123');
await page.locator('button:has-text("登录")').last().click();
await page.waitForTimeout(4200);

await page.goto(`${BASE}/system/settings`, { waitUntil: 'networkidle' });
await page.waitForTimeout(2200);

const card = page.locator('.panel').filter({ hasText: '邮件通知（SMTP）' }).first();
console.log('smtp card =', await card.count());
await card.scrollIntoViewIfNeeded();
await page.waitForTimeout(800);
const cardText = await card.innerText();
console.log('card text =', cardText.replace(/\s+/g, ' ').slice(0, 220));
console.log('host input =', await card.locator('input').first().inputValue().catch(() => ''));
await page.screenshot({ path: `${OUT}/93-smtp-settings.png`, fullPage: false });

await card.locator('button').filter({ hasText: '发送测试邮件' }).first().click();
await page.waitForTimeout(2600);
console.log('toast =', await page.locator('.ant-message').innerText().catch(() => ''));
await page.screenshot({ path: `${OUT}/94-smtp-test.png`, fullPage: false });

console.log('errors =', errors.length ? [...new Set(errors)].slice(0, 6).join('\n') : 'none');
await browser.close();
