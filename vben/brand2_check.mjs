// 品牌名验证：标题、侧边栏、登录页、旧缓存干扰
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

// 模拟旧缓存：旧命名空间里塞一个旧品牌名
await page.addInitScript(() => {
  try {
    localStorage.setItem(
      'webspider-console-5.8.0-dev-preferences',
      JSON.stringify({ app: { name: 'WebSpider 蛛网采集平台' } }),
    );
  } catch {}
});

await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
await page.waitForTimeout(1500);
console.log('title =', await page.title());
console.log('logo text =', (await page.locator('.flex.items-center p, .text-xl').allInnerTexts().catch(() => [])).join(' | ').slice(0, 80));
console.log('login has old name =', (await page.locator('body').innerText()).includes('WebSpider'));
const keys = await page.evaluate(() => Object.keys(localStorage).filter((k) => k.includes('preferences')));
console.log('preference keys =', keys.join(', '));

await page.screenshot({ path: `${OUT}/83-login-brand.png`, fullPage: false });

await page.locator('input[placeholder="admin"]').first().fill('admin');
await page.locator('input[type="password"]').first().fill('admin123');
await page.locator('button:has-text("登录")').last().click();
await page.waitForTimeout(4500);
await page.goto(`${BASE}/dashboard/overview`, { waitUntil: 'networkidle' });
await page.waitForTimeout(1600);
const body = await page.locator('body').innerText();
console.log('doc title =', await page.title());
console.log('sidebar brand =', (await page.locator('.vben-layout-header, aside').allInnerTexts().catch(() => [])).join(' ').slice(0, 60));
console.log('has 珠珠侠 =', body.includes('珠珠侠'), '| has old name =', body.includes('WebSpider'));
await page.screenshot({ path: `${OUT}/84-overview-brand.png`, fullPage: false });

console.log('errors =', errors.length ? [...new Set(errors)].slice(0, 6).join('\n') : 'none');
await browser.close();
