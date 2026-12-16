// 验证个人中心与去文档后的头部
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const BASE = 'http://127.0.0.1:5666';
const OUT = 'C:/Users/10446/Documents/deepseek-harness/default-workspace/spider-platform/screenshots';
const errors = [];
const api = [];

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1600, height: 1100 } });
page.on('pageerror', (e) => errors.push(e.message));
page.on('console', (m) => m.type() === 'error' && errors.push(m.text().slice(0, 200)));
page.on('response', async (res) => {
  const u = res.url();
  if (u.includes('/api/users/me') || u.includes('/api/auth/api-tokens') || u.includes('/api/auth/change-password')) {
    api.push(`${res.request().method()} ${res.status()} ${u.split('/api')[1]}`);
  }
});

await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
const overlay = page.locator('vite-error-overlay');
if (await overlay.count()) await overlay.first().evaluate((el) => el.remove());
await page.locator('input[placeholder="admin"]').first().fill('admin');
await page.locator('input[type="password"]').first().fill('admin123');
await page.locator('button:has-text("登录")').last().click();
await page.waitForTimeout(4500);

// 个人中心
await page.goto(`${BASE}/account/profile`, { waitUntil: 'networkidle' });
await page.waitForTimeout(2200);
console.log('profile url =', page.url());
const heroText = await page.locator('.profile-page .hero').innerText().catch(() => '(no hero)');
console.log('hero text =', heroText.replace(/\n/g, ' | ').slice(0, 160));
await page.screenshot({ path: `${OUT}/60-profile-basic.png`, fullPage: true });

// 账号安全 + 创建 token
await page.locator('.ant-tabs-tab:has-text("账号安全")').click();
await page.waitForTimeout(800);
const newTokenBtn = page.locator('button:has-text("新建 Token")').first();
if (await newTokenBtn.count()) {
  await newTokenBtn.click();
  await page.waitForTimeout(800);
  console.log('modal count =', await page.locator('.ant-modal').count());
  console.log('modal buttons =', (await page.locator('.ant-modal button').allInnerTexts().catch(() => [])).join(' | '));
  await page.locator('.ant-modal input').first().fill('验证用 Token');
  const createBtn = page.locator('.ant-modal button').filter({ hasText: '创' }).first();
  await createBtn.click({ timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(1800);
  const hasToken = await page.locator('.token-created textarea').count();
  console.log('token created textarea =', hasToken);
  await page.screenshot({ path: `${OUT}/61-profile-token.png`, fullPage: true });
  await page.locator('.ant-modal button').filter({ hasText: '关' }).first().click().catch(() => {});
  await page.waitForTimeout(500);
}

// 修改密码（用错误的旧密码，验证错误提示不破坏账号）
await page.locator('.ant-tabs-tab:has-text("修改密码")').click();
await page.waitForTimeout(700);
const pwdInputs = page.locator('.profile-page input[type="password"]');
if (await pwdInputs.count()) {
  await pwdInputs.nth(0).fill('wrong-old-password');
  await pwdInputs.nth(1).fill('newpass123');
  await pwdInputs.nth(2).fill('newpass123');
  await page.locator('button:has-text("更新密码")').click();
  await page.waitForTimeout(1600);
  console.log('pwd error toast =', (await page.locator('.ant-message').innerText().catch(() => '')).slice(0, 80));
}

// 头部菜单：确认没有“文档”，GitHub 指向自己的仓库
await page.locator('header button').last().click().catch(() => {});
await page.waitForTimeout(900);
const menuTexts = await page.locator('.ant-dropdown-menu-item, [role="menuitem"]').allInnerTexts().catch(() => []);
console.log('user menu =', menuTexts.join(' | ').slice(0, 200));
const hrefs = await page.locator('.ant-dropdown a, [role="menuitem"] a').evaluateAll((els) => els.map((el) => el.getAttribute('href')));
console.log('menu hrefs =', hrefs.filter(Boolean).join(' | '));

// 通知按钮
await page.goto(`${BASE}/dashboard/overview`, { waitUntil: 'networkidle' });
await page.waitForTimeout(1500);
await page.screenshot({ path: `${OUT}/62-overview-header.png`, fullPage: false });

console.log('api calls:', [...new Set(api)].join('\n') || 'none');
console.log('errors:', errors.length ? [...new Set(errors)].slice(0, 10).join('\n') : 'none');
await browser.close();
