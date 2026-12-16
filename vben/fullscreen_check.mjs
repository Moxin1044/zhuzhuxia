// 验证全屏：监控大屏 / 总览蛛网 / 工作流画布
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const BASE = 'http://127.0.0.1:5666';
const OUT = 'C:/Users/10446/Documents/deepseek-harness/default-workspace/spider-platform/screenshots';
const errors = [];

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
page.on('pageerror', (e) => errors.push(e.message));
page.on('console', (m) => m.type() === 'error' && errors.push(m.text().slice(0, 200)));

async function login() {
  await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
  const overlay = page.locator('vite-error-overlay');
  if (await overlay.count()) await overlay.first().evaluate((el) => el.remove());
  await page.locator('input[placeholder="admin"]').first().fill('admin');
  await page.locator('input[type="password"]').first().fill('admin123');
  await page.locator('button:has-text("登录")').last().click();
  await page.waitForTimeout(4200);
}

async function fsState() {
  return page.evaluate(() => ({
    tag: document.fullscreenElement?.className?.toString().slice(0, 60) || null,
    label: document.fullscreenElement ? 'fullscreen' : 'normal',
  }));
}

await login();

// 1) 监控大屏
await page.goto(`${BASE}/spider/monitor`, { waitUntil: 'networkidle' });
await page.waitForTimeout(1200);
const btn = page.locator('button:has-text("全屏大屏")').first();
console.log('monitor fullscreen button =', await btn.count());
await btn.click();
await page.waitForTimeout(1200);
console.log('monitor state =', await fsState());
await page.screenshot({ path: `${OUT}/50-monitor-fullscreen.png` });
await page.keyboard.press('Escape');
await page.waitForTimeout(800);

// 2) 总览蛛网
await page.goto(`${BASE}/dashboard/overview`, { waitUntil: 'networkidle' });
await page.waitForTimeout(1600);
console.log('overview url =', page.url());
console.log('overview buttons =', (await page.locator('button').allInnerTexts()).slice(0, 24).join(' | '));
const webBtn = page.locator('button:has-text("全屏")').first();
console.log('overview fullscreen button =', await webBtn.count());
if (await webBtn.count()) {
  await webBtn.click();
  await page.waitForTimeout(1200);
  console.log('overview state =', await fsState());
  await page.screenshot({ path: `${OUT}/51-overview-fullscreen.png` });
  await page.keyboard.press('Escape');
  await page.waitForTimeout(700);
}

// 3) 工作流画布
await page.goto(`${BASE}/spider/projects`, { waitUntil: 'networkidle' });
await page.waitForTimeout(1000);
await page.locator('button:has-text("进入编排")').first().click();
await page.waitForTimeout(2600);
const stageBtn = page.locator('button:has-text("全屏编排")').first();
console.log('workflow fullscreen button =', await stageBtn.count());
if (await stageBtn.count()) {
  await stageBtn.click();
  await page.waitForTimeout(1200);
  console.log('workflow state =', await fsState());
  await page.screenshot({ path: `${OUT}/52-workflow-fullscreen.png` });
}

console.log('errors:', errors.length ? [...new Set(errors)].slice(0, 10).join('\n') : 'none');
await browser.close();
