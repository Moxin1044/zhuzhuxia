// 精确时序测试：同一 tick 内的快速拖动 vs 长按后拖动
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
await page.goto(`${BASE}/spider/projects/552d4f1b063d433b9d54cc1100b4e52d`, { waitUntil: 'networkidle' });
await page.waitForTimeout(3200);

const node = page.locator('.node').first();
const pos = async () => node.evaluate((el) => `${el.style.left},${el.style.top}`);
const box = await node.boundingBox();
const cx = Math.round(box.x + box.width / 2);
const cy = Math.round(box.y + box.height / 2);
console.log('before =', await pos());

// 1) 同一 tick 内快速拖动（未长按）
await page.evaluate(
  ([x, y]) => {
    const el = document.querySelector('.node');
    const mk = (type, dx) =>
      new PointerEvent(type, { bubbles: true, cancelable: true, clientX: x + dx, clientY: y, pointerId: 1, button: 0, buttons: 1 });
    el.dispatchEvent(mk('pointerdown', 0));
    el.dispatchEvent(mk('pointermove', 80));
    el.dispatchEvent(mk('pointerup', 80));
  },
  [cx, cy],
);
await page.waitForTimeout(600);
console.log('after fast drag (same tick) =', await pos());

// 2) 长按 350ms 后拖动
await page.evaluate(
  ([x, y]) =>
    new Promise((resolve) => {
      const el = document.querySelector('.node');
      const mk = (type, dx) =>
        new PointerEvent(type, { bubbles: true, cancelable: true, clientX: x + dx, clientY: y, pointerId: 1, button: 0, buttons: 1 });
      el.dispatchEvent(mk('pointerdown', 0));
      setTimeout(() => {
        el.dispatchEvent(mk('pointermove', 90));
        setTimeout(() => {
          el.dispatchEvent(mk('pointerup', 90));
          resolve(true);
        }, 80);
      }, 350);
    }),
  [cx, cy],
);
await page.waitForTimeout(800);
console.log('after longpress drag =', await pos());
await page.screenshot({ path: 'C:/Users/10446/Documents/deepseek-harness/default-workspace/spider-platform/screenshots/97-longpress-result.png' });
await browser.close();
