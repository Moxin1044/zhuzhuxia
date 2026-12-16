// 验证导出中心删除与批量清理
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const BASE = 'http://127.0.0.1:5666';
const OUT = 'C:/Users/10446/Documents/deepseek-harness/default-workspace/spider-platform/screenshots';
const errors = [];

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
page.on('pageerror', (e) => errors.push(e.message));
page.on('console', (m) => m.type() === 'error' && errors.push(m.text().slice(0, 160)));

await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
await page.locator('input[placeholder="admin"]').first().fill('admin');
await page.locator('input[type="password"]').first().fill('admin123');
await page.locator('button:has-text("登录")').last().click();
await page.waitForTimeout(4200);

await page.goto(`${BASE}/data/exports`, { waitUntil: 'networkidle' });
await page.waitForTimeout(1800);
const count = async () => page.locator('tbody tr').count();
console.log('rows before =', await count());
await page.screenshot({ path: `${OUT}/91-exports-before.png`, fullPage: false });

// 删除第一行
const delBtn = page.locator('tbody tr').first().locator('button').filter({ hasText: '删' }).first();
if (await delBtn.count()) {
  await delBtn.click();
  await page.waitForTimeout(600);
  const ok = page.locator('.ant-popover-buttons button.ant-btn-primary, .ant-popconfirm-buttons button.ant-btn-primary').last();
  await ok.click({ timeout: 5000 }).catch(() => {});
  await page.waitForTimeout(1600);
}
console.log('rows after delete =', await count());

// 清理已完成
const cleanBtn = page.locator('button').filter({ hasText: '清理已完成' }).first();
if (await cleanBtn.count()) {
  await cleanBtn.click();
  await page.waitForTimeout(600);
  const ok = page.locator('.ant-popover-buttons button.ant-btn-primary, .ant-popconfirm-buttons button.ant-btn-primary').last();
  await ok.click({ timeout: 5000 }).catch(() => {});
  await page.waitForTimeout(1800);
}
console.log('rows after cleanup =', await count());
await page.screenshot({ path: `${OUT}/92-exports-clean.png`, fullPage: false });
console.log('errors =', errors.length ? [...new Set(errors)].slice(0, 6).join('\n') : 'none');
await browser.close();
