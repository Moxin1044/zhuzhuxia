// 诊断中键 pointerdown 是否派发
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');
const BASE = 'http://127.0.0.1:5666';

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
await page.locator('input[placeholder="admin"]').first().fill('admin');
await page.locator('input[type="password"]').first().fill('admin123');
await page.locator('button:has-text("登录")').last().click();
await page.waitForTimeout(4200);
await page.goto(`${BASE}/spider/projects`, { waitUntil: 'networkidle' });
await page.waitForTimeout(1000);
await page.locator('button:has-text("进入编排")').first().click();
await page.waitForTimeout(3000);

await page.evaluate(() => {
  window.__events = [];
  for (const type of ['pointerdown', 'mousedown', 'pointermove', 'pointerup', 'mouseup']) {
    window.addEventListener(
      type,
      (e) => window.__events.push(`${type}:${e.button ?? ''}`),
      true,
    );
  }
});

await page.mouse.move(900, 600);
await page.mouse.down({ button: 'middle' });
await page.mouse.move(980, 660, { steps: 5 });
await page.mouse.up({ button: 'middle' });
await page.waitForTimeout(500);
console.log('events =', (await page.evaluate(() => window.__events)).join(' | '));

const headerText = await page.locator('.canvas-hint').innerText().catch(() => '');
console.log('hint =', headerText.replace(/\n/g, ' | '));
await browser.close();
