// 诊断主题切换入口：localStorage 结构 + 顶部工具栏按钮
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const BASE = 'http://127.0.0.1:5666';
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });

await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
const overlay = page.locator('vite-error-overlay');
if (await overlay.count()) await overlay.first().evaluate((el) => el.remove());
const user = page.locator('input[placeholder="admin"]').first();
if (await user.count()) await user.fill('admin');
const pass = page.locator('input[type="password"]').first();
if (await pass.count()) await pass.fill('admin123');
await page.locator('button:has-text("登录")').last().click();
await page.waitForTimeout(4500);

const storage = await page.evaluate(() => {
  const out = {};
  for (let i = 0; i < localStorage.length; i += 1) {
    const k = localStorage.key(i);
    out[k] = (localStorage.getItem(k) || '').slice(0, 220);
  }
  return out;
});
console.log('LOCALSTORAGE:', JSON.stringify(storage, null, 1).slice(0, 2500));

const buttons = await page.evaluate(() =>
  [...document.querySelectorAll('header button, header [role="button"], .vben-layout-header button')]
    .slice(0, 40)
    .map((el) => ({
      aria: el.getAttribute('aria-label') || '',
      title: el.getAttribute('title') || el.getAttribute('data-tip') || '',
      cls: (el.className || '').toString().slice(0, 60),
      html: el.innerHTML.slice(0, 90).replace(/\s+/g, ' '),
    })),
);
console.log('HEADER BUTTONS:', JSON.stringify(buttons, null, 1).slice(0, 3000));

console.log('html class =', await page.evaluate(() => document.documentElement.className));
await browser.close();
