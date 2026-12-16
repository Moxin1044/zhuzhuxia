// 诊断导出删除的确认弹层
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');
const BASE = 'http://127.0.0.1:5666';

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1500, height: 950 } });
await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
await page.locator('input[placeholder="admin"]').first().fill('admin');
await page.locator('input[type="password"]').first().fill('admin123');
await page.locator('button:has-text("登录")').last().click();
await page.waitForTimeout(4200);
await page.goto(`${BASE}/data/exports`, { waitUntil: 'networkidle' });
await page.waitForTimeout(1500);

console.log('rows', await page.locator('.ant-table-tbody tr').count());
console.log('all buttons', await page.locator('.ant-table-tbody button').allInnerTexts());
const del = page.locator('.ant-table-tbody button').filter({ hasText: '删' }).first();
await del.click({ timeout: 10000 });
await page.waitForTimeout(900);
const pop = page.locator('.ant-popover').last();
console.log('popover count', await page.locator('.ant-popover').count());
console.log('popover text', await pop.innerText().catch(() => '(none)'));
console.log('popover buttons', await pop.locator('button').allInnerTexts().catch(() => []));
const okBtn = pop.locator('button').filter({ hasText: '删' }).last();
await okBtn.click({ timeout: 5000 }).catch((e) => console.log('click err', e.message.slice(0, 80)));
await page.waitForTimeout(1800);
console.log('rows after', await page.locator('tbody tr').count());
console.log('message', await page.locator('.ant-message').innerText().catch(() => ''));
await browser.close();
