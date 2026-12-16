// 检查左侧菜单图标渲染情况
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

// 展开所有折叠菜单
const triggers = page.locator('.ant-menu-submenu-title, [class*="submenu"]');
const count = await triggers.count();
for (let i = 0; i < count; i += 1) {
  try {
    const t = triggers.nth(i);
    const text = (await t.innerText()).trim();
    if (text) await t.click({ timeout: 1500 });
    await page.waitForTimeout(250);
  } catch {}
}
await page.waitForTimeout(1200);

const items = await page.evaluate(() => {
  const out = [];
  document.querySelectorAll('a, .ant-menu-item, .ant-menu-submenu-title').forEach((el) => {
    const text = (el.textContent || '').trim();
    if (!text || text.length > 24) return;
    const svg = el.querySelector('svg');
    const img = el.querySelector('img');
    const iconify = el.querySelector('.iconify');
    out.push({
      text,
      hasSvg: !!svg,
      svgViewBox: svg?.getAttribute('viewBox') || '',
      svgPathCount: svg ? svg.querySelectorAll('path,circle,rect,line').length : 0,
      hasImg: !!img,
      iconifyClass: iconify?.className?.baseVal || iconify?.className || '',
      emptyIcon: el.querySelectorAll('[class*="icon"]').length === 0,
    });
  });
  return out;
});

console.log(items.map((i) => `${i.hasSvg && i.svgPathCount > 0 ? 'OK ' : 'MISS'} | ${i.text} | svg=${i.svgPathCount} | ${i.iconifyClass}`).join('\n'));
await page.screenshot({ path: 'C:/Users/10446/Documents/deepseek-harness/default-workspace/spider-platform/screenshots/20-menu.png', clip: { x: 0, y: 60, width: 340, height: 940 } });
await browser.close();
