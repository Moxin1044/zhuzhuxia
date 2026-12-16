// 端到端前端验证：登录 → 各页面，收集接口失败与页面错误
import { createRequire } from 'node:module';
import fs from 'node:fs';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const BASE = process.env.WEB_BASE || 'http://127.0.0.1:5666';
const OUT = process.env.SHOT_DIR || 'C:/Users/10446/Documents/deepseek-harness/default-workspace/spider-platform/screenshots';
fs.mkdirSync(OUT, { recursive: true });

const errors = [];
const consoleErrors = [];
const apiIssues = [];

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
const page = await context.newPage();

page.on('pageerror', (err) => errors.push(`pageerror: ${err.message}`));
page.on('console', (msg) => {
  if (msg.type() === 'error') consoleErrors.push(msg.text().slice(0, 400));
});
page.on('response', async (res) => {
  const url = res.url();
  if (!url.includes('/api/')) return;
  if (res.status() >= 400) {
    let body = '';
    try {
      body = (await res.text()).slice(0, 300);
    } catch {}
    apiIssues.push(`${res.status()} ${res.request().method()} ${url.replace(BASE, '')} :: ${body}`);
  }
});

async function shot(name, full = true) {
  await page.waitForTimeout(1000);
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: full });
  console.log('shot', name, page.url());
}

try {
  await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle', timeout: 60000 });
  await page.waitForTimeout(1200);

  // 移除 vite 错误浮层（会拦截点击），并记录其内容
  const overlay = page.locator('vite-error-overlay');
  if (await overlay.count()) {
    const text = await overlay.first().evaluate((el) => el.shadowRoot?.textContent || el.textContent || '');
    console.log('OVERLAY:', text.replace(/\s+/g, ' ').slice(0, 1200));
    await overlay.first().evaluate((el) => el.remove());
  }

  const userInput = page.locator('input[placeholder="admin"]').first();
  const passInput = page.locator('input[type="password"]').first();
  if (await userInput.count()) await userInput.fill('admin');
  else if ((await page.locator('input').count()) >= 2) await page.locator('input').nth(0).fill('admin');
  if (await passInput.count()) await passInput.fill('admin123');
  else if ((await page.locator('input').count()) >= 2) await page.locator('input').nth(1).fill('admin123');

  const loginBtn = page.locator('button:has-text("登录")').last();
  await loginBtn.click({ timeout: 15000 });
  await page.waitForTimeout(5000);

  const msg = await page.locator('.ant-message, .ant-notification').allInnerTexts().catch(() => []);
  console.log('messages:', JSON.stringify(msg).slice(0, 400));
  console.log('url after login:', page.url());
  await shot('02-after-login', false);

  for (const [path, name] of [
    ['/dashboard/overview', '03-overview'],
    ['/spider/projects', '04-projects'],
    ['/spider/monitor', '05-monitor'],
    ['/spider/runs', '06-runs'],
    ['/data/records', '07-records'],
    ['/schedule/schedules', '08-schedules'],
    ['/schedule/sessions', '09-sessions'],
    ['/system/settings', '10-settings'],
  ]) {
    await page.goto(BASE + path, { waitUntil: 'networkidle', timeout: 45000 }).catch((e) => errors.push(`nav ${path}: ${e.message}`));
    await shot(name);
  }

  // 进入第一个项目的可视化编排
  await page.goto(`${BASE}/spider/projects`, { waitUntil: 'networkidle' });
  await page.waitForTimeout(1200);
  const enterBtn = page.locator('button:has-text("进入编排")').first();
  if (await enterBtn.count()) {
    await enterBtn.click({ timeout: 8000 }).catch(() => {});
    await page.waitForTimeout(3500);
    await shot('11-workflow');
  }
} catch (e) {
  errors.push('fatal: ' + e.message);
  await shot('99-error');
}

console.log('\n=== api issues ===');
console.log(apiIssues.length ? [...new Set(apiIssues)].slice(0, 20).join('\n') : 'none');
console.log('\n=== page errors ===');
console.log(errors.length ? errors.join('\n') : 'none');
console.log('\n=== console errors ===');
console.log(consoleErrors.length ? [...new Set(consoleErrors)].slice(0, 20).join('\n') : 'none');

await browser.close();
