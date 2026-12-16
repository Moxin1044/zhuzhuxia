// 诊断通知下拉的图标/头像加载
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const BASE = 'http://127.0.0.1:5666';
const OUT = 'C:/Users/10446/Documents/deepseek-harness/default-workspace/spider-platform/screenshots';

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
const page = await context.newPage();
const failed = [];
page.on('requestfailed', (r) => failed.push(`${r.url()} :: ${r.failure()?.errorText}`));
page.on('response', (r) => {
  if (r.status() >= 400 && !r.url().includes('/api/')) failed.push(`${r.status()} ${r.url()}`);
});

await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
await page.locator('input[placeholder="admin"]').first().fill('admin');
await page.locator('input[type="password"]').first().fill('admin123');
await page.locator('button:has-text("登录")').last().click();
await page.waitForTimeout(4500);

const headerButtons = await page.evaluate(() =>
  [...document.querySelectorAll('header button')].map((el, index) => ({
    index,
    aria: el.getAttribute('aria-label') || '',
    html: el.innerHTML.replace(/\s+/g, ' ').slice(0, 120),
  })),
);
console.log('header buttons =', JSON.stringify(headerButtons, null, 1).slice(0, 1800));

// 尝试点击通知按钮（含 bell / notification / 圆点）
const clicked = await page.evaluate(() => {
  const btns = [...document.querySelectorAll('header button')];
  const target = btns.find((b) => /bell|notif|消息|通知/i.test((b.getAttribute('aria-label') || '') + b.className)) ||
    btns.find((b) => b.querySelector('span.rounded-full'));
  if (target) {
    target.click();
    return target.getAttribute('aria-label') || target.className.slice(0, 60);
  }
  return null;
});
console.log('clicked =', clicked);
await page.waitForTimeout(1200);
await page.screenshot({ path: `${OUT}/90-notification-dropdown.png`, fullPage: false });

const info = await page.evaluate(() => {
  const panel = document.querySelector('[role="dialog"], .vben-notification, [class*="notification"]');
  const imgs = [...document.querySelectorAll('img')].map((img) => ({
    src: img.getAttribute('src'),
    w: img.naturalWidth,
    cls: (img.className || '').toString().slice(0, 50),
  }));
  const emptySvg = [...document.querySelectorAll('svg')].filter((s) => s.childElementCount === 0).length;
  return {
    panelText: panel?.innerText?.replace(/\s+/g, ' ').slice(0, 200) || '',
    imgs,
    emptySvg,
  };
});
console.log('panel text =', info.panelText);
console.log('imgs =', JSON.stringify(info.imgs, null, 1).slice(0, 1200));
console.log('empty svg =', info.emptySvg);
console.log('failed requests =', failed.length ? [...new Set(failed)].slice(0, 10).join('\n') : 'none');
await browser.close();
