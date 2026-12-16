// 验证头部 GitHub 菜单实际打开的地址
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');
const BASE = 'http://127.0.0.1:5666';

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ viewport: { width: 1500, height: 950 } });
const page = await context.newPage();

await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
await page.locator('input[placeholder="admin"]').first().fill('admin');
await page.locator('input[type="password"]').first().fill('admin123');
await page.locator('button:has-text("登录")').last().click();
await page.waitForTimeout(4200);

await page.locator('header button').last().click().catch(() => {});
await page.waitForTimeout(800);

const github = page.locator('[role="menuitem"]:has-text("GitHub")').first();
const count = await github.count();
console.log('github menu item =', count);
if (count) {
  const [popup] = await Promise.all([
    context.waitForEvent('page', { timeout: 6000 }).catch(() => null),
    github.click(),
  ]);
  console.log('opened url =', popup?.url() ?? '(no popup captured)');
  if (popup) await popup.close().catch(() => {});
}

const docItem = page.locator('[role="menuitem"]:has-text("文档")').count();
console.log('doc menu item =', await docItem);
await browser.close();
