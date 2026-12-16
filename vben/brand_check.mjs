// 品牌与登录页检查：珠珠侠 / 无英文名 / logo 与插画
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const BASE = 'http://127.0.0.1:5666';
const OUT = 'C:/Users/10446/Documents/deepseek-harness/default-workspace/spider-platform/screenshots';
const errors = [];

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
const page = await context.newPage();
page.on('pageerror', (e) => errors.push(e.message));
page.on('console', (m) => m.type() === 'error' && errors.push(m.text().slice(0, 160)));

await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
await page.waitForTimeout(1500);
const title = await page.title();
const bodyText = await page.locator('body').innerText();
console.log('title =', title);
console.log('has 珠珠侠 =', bodyText.includes('珠珠侠'), '| has WebSpider =', bodyText.includes('WebSpider'));
console.log('login text =', bodyText.replace(/\s+/g, ' ').slice(0, 220));
await page.screenshot({ path: `${OUT}/80-login-dark.png`, fullPage: false });

// 浅色登录页
const lightBtn = page.locator('button[aria-label="light"]').first();
if (await lightBtn.count()) {
  await lightBtn.click();
  await page.waitForTimeout(1200);
}
await page.screenshot({ path: `${OUT}/81-login-light.png`, fullPage: false });

// 登录后检查主界面
await page.locator('input[placeholder="admin"]').first().fill('admin');
await page.locator('input[type="password"]').first().fill('admin123');
await page.locator('button:has-text("登录")').last().click();
await page.waitForTimeout(4500);
await page.goto(`${BASE}/dashboard/overview`, { waitUntil: 'networkidle' });
await page.waitForTimeout(1500);
const overviewText = await page.locator('body').innerText();
console.log('overview has 珠珠侠 =', overviewText.includes('珠珠侠'), '| WebSpider =', overviewText.includes('WebSpider'));
console.log('footer =', (await page.locator('.vben-layout-footer, footer').allInnerTexts().catch(() => [])).join(' | ').slice(0, 120));
await page.screenshot({ path: `${OUT}/82-brand-overview.png`, fullPage: false });

console.log('errors =', errors.length ? [...new Set(errors)].slice(0, 8).join('\n') : 'none');
await browser.close();
