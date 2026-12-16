// 定位头部渲染成 "??" 或空 svg 的图标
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
await page.waitForTimeout(4500);

const findings = await page.evaluate(() => {
  const out = [];
  document.querySelectorAll('header *, .vben-layout-header *').forEach((el) => {
    if (el.children.length > 0) return;
    const text = (el.textContent || '').trim();
    if (text === '??' || text === '?' || text.includes('??')) {
      out.push({ tag: el.tagName, cls: el.className?.toString().slice(0, 80), html: el.outerHTML.slice(0, 200) });
    }
  });
  // 空 svg（iconify 加载失败）
  document.querySelectorAll('svg').forEach((svg) => {
    if (svg.childElementCount === 0) {
      const parent = svg.parentElement;
      out.push({
        tag: 'svg-empty',
        cls: parent?.className?.toString().slice(0, 80) || '',
        html: parent?.outerHTML.slice(0, 220) || '',
      });
    }
  });
  return out;
});
console.log(JSON.stringify(findings, null, 1).slice(0, 4000));
await browser.close();
