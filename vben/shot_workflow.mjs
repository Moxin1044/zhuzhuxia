// 截取干净的工作流画布（自动布局 + 折线路由）
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const BASE = 'http://127.0.0.1:5666';
const OUT = 'C:/Users/10446/Documents/deepseek-harness/default-workspace/spider-platform/screenshots';

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1680, height: 1000 } });
await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
await page.locator('input[placeholder="admin"]').first().fill('admin');
await page.locator('input[type="password"]').first().fill('admin123');
await page.locator('button:has-text("登录")').last().click();
await page.waitForTimeout(4200);
await page.goto(`${BASE}/spider/projects`, { waitUntil: 'networkidle' });
await page.waitForTimeout(900);
await page.locator('button:has-text("进入编排")').first().click();
await page.waitForTimeout(3200);
await page.screenshot({ path: `${OUT}/73-workflow-clean.png`, fullPage: false });

const info = await page.evaluate(() =>
  [...document.querySelectorAll('.edge-line')].map((el) => ({
    hasCorner: (el.getAttribute('d') || '').includes('Q'),
    d: el.getAttribute('d'),
  })),
);
console.log('edges =', info.length, 'with corners =', info.filter((e) => e.hasCorner).length);
console.log('sample =', info[0]?.d?.slice(0, 140));
await browser.close();
