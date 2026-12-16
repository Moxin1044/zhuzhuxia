// 深色/浅色双主题截图 + 蜘蛛待机验证
import { createRequire } from 'node:module';
import fs from 'node:fs';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const BASE = 'http://127.0.0.1:5666';
const OUT = 'C:/Users/10446/Documents/deepseek-harness/default-workspace/spider-platform/screenshots';
fs.mkdirSync(OUT, { recursive: true });

const errors = [];
const apiIssues = [];

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
page.on('pageerror', (e) => errors.push(e.message));
page.on('console', (m) => {
  if (m.type() === 'error') errors.push(m.text().slice(0, 200));
});
page.on('response', async (res) => {
  if (res.url().includes('/api/') && res.status() >= 400) apiIssues.push(`${res.status()} ${res.url()}`);
});

async function shot(name, full = true) {
  await page.waitForTimeout(1100);
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: full });
  console.log('shot', name, await page.evaluate(() => document.documentElement.className));
}

async function goto(path) {
  await page.goto(BASE + path, { waitUntil: 'networkidle', timeout: 45000 }).catch((e) => errors.push(`nav ${path}: ${e.message}`));
  await page.waitForTimeout(800);
}

// 登录
await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
const overlay = page.locator('vite-error-overlay');
if (await overlay.count()) await overlay.first().evaluate((el) => el.remove());
const user = page.locator('input[placeholder="admin"]').first();
if (await user.count()) await user.fill('admin');
const pass = page.locator('input[type="password"]').first();
if (await pass.count()) await pass.fill('admin123');
await page.locator('button:has-text("登录")').last().click();
await page.waitForTimeout(4500);

// 深色截图
await goto('/dashboard/overview');
await shot('30-dark-overview');
await goto('/spider/monitor');
await shot('31-dark-monitor');

// 切换浅色
const lightBtn = page.locator('button[aria-label="light"]').first();
if (await lightBtn.count()) {
  await lightBtn.click();
  await page.waitForTimeout(2000);
} else {
  errors.push('light theme button not found');
}
await goto('/dashboard/overview');
await shot('32-light-overview');
await goto('/spider/monitor');
await shot('33-light-monitor');
await goto('/spider/projects');
await shot('34-light-projects');
await goto('/data/records');
await shot('35-light-records');
await goto('/system/notifications');
await shot('36-light-notifications');
await goto('/system/settings');
await shot('37-light-settings');

// 进入工作流画布
await goto('/spider/projects');
const enter = page.locator('button:has-text("进入编排")').first();
if (await enter.count()) {
  await enter.click();
  await page.waitForTimeout(3000);
  await shot('38-light-workflow');
}

// 切回深色截图工作流
const darkBtn = page.locator('button[aria-label="dark"]').first();
if (await darkBtn.count()) {
  await darkBtn.click();
  await page.waitForTimeout(1800);
  await shot('39-dark-workflow');
}

console.log('\napi issues:', apiIssues.length ? [...new Set(apiIssues)].join('\n') : 'none');
console.log('page/console errors:', errors.length ? [...new Set(errors)].slice(0, 20).join('\n') : 'none');
await browser.close();
