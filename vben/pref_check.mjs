// 验证：账号级偏好（设置页卡片 → 保存 → 应用 → 刷新后保持）
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const BASE = 'http://127.0.0.1:5666';
const OUT = 'C:/Users/10446/Documents/deepseek-harness/default-workspace/spider-platform/screenshots';
const errors = [];
const api = [];

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1600, height: 1100 } });
page.on('pageerror', (e) => errors.push(e.message));
page.on('console', (m) => m.type() === 'error' && errors.push(m.text().slice(0, 200)));
page.on('response', async (res) => {
  if (res.url().includes('/users/me/preferences')) api.push(`${res.request().method()} ${res.status()} ${res.url()}`);
});

async function login() {
  await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
  const overlay = page.locator('vite-error-overlay');
  if (await overlay.count()) await overlay.first().evaluate((el) => el.remove());
  const u = page.locator('input[placeholder="admin"]').first();
  if (await u.count()) await u.fill('admin');
  const p = page.locator('input[type="password"]').first();
  if (await p.count()) await p.fill('admin123');
  await page.locator('button:has-text("登录")').last().click();
  await page.waitForTimeout(4500);
}

await login();
await page.goto(`${BASE}/system/settings`, { waitUntil: 'networkidle' });
await page.waitForTimeout(1500);

const card = page.locator('.prefs-panel');
console.log('prefs card count =', await card.count());
const account = page.locator('.account-panel');
console.log('account card count =', await account.count());
await page.screenshot({ path: `${OUT}/40-settings-prefs.png`, fullPage: true });

// 账号资料：改显示名并保存
if (await account.count()) {
  const nameInput = account.locator('input').nth(1);
  await nameInput.fill('平台管理员');
  await account.locator('button:has-text("保存资料")').click();
  await page.waitForTimeout(2200);
}

// 切浅色 + 每页 50 + 保存
await card.locator('.ant-segmented-item:has-text("浅色")').first().click().catch(() => {});
await card.locator('.ant-segmented-item:has-text("50")').first().click().catch(() => {});
await card.locator('button:has-text("保存到账号")').click();
await page.waitForTimeout(2500);
console.log('html class after save =', await page.evaluate(() => document.documentElement.className));
await page.screenshot({ path: `${OUT}/41-settings-saved-light.png`, fullPage: true });

// 刷新验证持久化
await page.reload({ waitUntil: 'networkidle' });
await page.waitForTimeout(4000);
console.log('html class after reload =', await page.evaluate(() => document.documentElement.className));
const savedState = await page.evaluate(async () => {
  const token = JSON.parse(localStorage.getItem(Object.keys(localStorage).find((k) => k.includes('access')) || '{}') || '{}');
  return token;
});
await page.goto(`${BASE}/data/records`, { waitUntil: 'networkidle' });
await page.waitForTimeout(1500);
await page.screenshot({ path: `${OUT}/42-records-pagesize.png`, fullPage: true });

console.log('preference api calls:', [...new Set(api)].join('\n') || 'none');
console.log('errors:', errors.length ? [...new Set(errors)].slice(0, 10).join('\n') : 'none');
await browser.close();
