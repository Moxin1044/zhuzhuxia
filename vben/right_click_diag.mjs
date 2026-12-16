// 诊断右键节点交互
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
await page.waitForTimeout(900);
await page.locator('button:has-text("进入编排")').first().click();
await page.waitForTimeout(3000);

await page.evaluate(() => {
  window.__ev = [];
  ['pointerdown', 'pointerup', 'contextmenu'].forEach((type) => {
    window.addEventListener(
      type,
      (e) => {
        const t = e.target;
        window.__ev.push(`${type} b=${e.button} target=${t?.className?.toString?.().slice(0, 24)}`);
      },
      true,
    );
  });
});

const box = await page.locator('.node').nth(1).boundingBox();
console.log('node box =', box);
await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
await page.mouse.down({ button: 'right' });
await page.mouse.move(box.x + box.width / 2 + 3, box.y + box.height / 2 + 2);
await page.mouse.up({ button: 'right' });
await page.waitForTimeout(600);
console.log('events =', (await page.evaluate(() => window.__ev)).join(' | '));
console.log('menu =', (await page.locator('.context-menu button').allInnerTexts().catch(() => [])).join(' | '));

// 右键拖到另一个节点
await page.keyboard.press('Escape');
await page.waitForTimeout(300);
const box2 = await page.locator('.node').nth(3).boundingBox();
await page.evaluate(() => (window.__ev = []));
await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
await page.mouse.down({ button: 'right' });
await page.mouse.move(box2.x + box2.width / 2, box2.y + box2.height / 2, { steps: 12 });
await page.mouse.up({ button: 'right' });
await page.waitForTimeout(900);
console.log('drag events =', (await page.evaluate(() => window.__ev)).join(' | '));
console.log('edges now =', await page.locator('.edge-line').count());
await browser.close();
