// 验证工作流画布：折线路由、右键连线、中键平移、触控板平移、缩放、骨架折点
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const BASE = 'http://127.0.0.1:5666';
const OUT = 'C:/Users/10446/Documents/deepseek-harness/default-workspace/spider-platform/screenshots';
const errors = [];
const api = [];

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1680, height: 1050 } });
page.on('pageerror', (e) => errors.push(e.message));
page.on('console', (m) => m.type() === 'error' && errors.push(m.text().slice(0, 200)));
page.on('response', async (res) => {
  if (res.url().includes('/workflow')) api.push(`${res.request().method()} ${res.status()}`);
});

async function login() {
  await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
  const overlay = page.locator('vite-error-overlay');
  if (await overlay.count()) await overlay.first().evaluate((el) => el.remove());
  await page.locator('input[placeholder="admin"]').first().fill('admin');
  await page.locator('input[type="password"]').first().fill('admin123');
  await page.locator('button:has-text("登录")').last().click();
  await page.waitForTimeout(4200);
}

await login();
await page.goto(`${BASE}/spider/projects`, { waitUntil: 'networkidle' });
await page.waitForTimeout(1000);
await page.locator('button:has-text("进入编排")').first().click();
await page.waitForTimeout(3000);

const edgeInfo = async () =>
  page.evaluate(() =>
    [...document.querySelectorAll('.edge-line')].map((el) => ({
      d: el.getAttribute('d')?.slice(0, 80),
      hasCorner: (el.getAttribute('d') || '').includes('Q'),
    })),
  );
let edges = await edgeInfo();
console.log('edges =', edges.length, 'corner-rounded =', edges.filter((e) => e.hasCorner).length);
console.log('first path =', edges[0]?.d);
await page.screenshot({ path: `${OUT}/70-workflow-router.png`, fullPage: false });

// 右键空白 → 画布菜单
await page.mouse.click(1100, 700, { button: 'right' });
await page.waitForTimeout(400);
console.log('canvas context menu =', await page.locator('.context-menu').count());
await page.keyboard.press('Escape');
await page.waitForTimeout(300);

// 中键拖动平移
const before = await page.locator('.canvas-transform').evaluate((el) => el.style.transform);
await page.mouse.move(800, 500);
await page.mouse.down({ button: 'middle' });
await page.mouse.move(900, 560, { steps: 6 });
await page.mouse.up({ button: 'middle' });
await page.waitForTimeout(400);
const after = await page.locator('.canvas-transform').evaluate((el) => el.style.transform);
console.log('pan changed =', before !== after, '|', before, '=>', after);

// 触控板平移（wheel 无 ctrl）
const beforeWheel = await page.locator('.canvas-transform').evaluate((el) => el.style.transform);
await page.mouse.move(700, 500);
await page.mouse.wheel(-120, -80);
await page.waitForTimeout(400);
const afterWheel = await page.locator('.canvas-transform').evaluate((el) => el.style.transform);
console.log('trackpad pan changed =', beforeWheel !== afterWheel);

// Ctrl+滚轮缩放
const zoomBefore = await page.locator('.zoom-text').innerText();
await page.keyboard.down('Control');
await page.mouse.wheel(0, -140);
await page.keyboard.up('Control');
await page.waitForTimeout(400);
const zoomAfter = await page.locator('.zoom-text').innerText();
console.log('zoom =', zoomBefore, '=>', zoomAfter);

// 重置视图后再测右键连线，避免平移/缩放导致坐标偏移
await page.locator('.zoom-group button').filter({ hasText: '适' }).first().click();
await page.waitForTimeout(800);

// 右键拖动连线：从节点1拖到节点3
const boxes = [];
const nodeCount = await page.locator('.node').count();
for (let i = 0; i < Math.min(nodeCount, 6); i += 1) {
  boxes.push(await page.locator('.node').nth(i).boundingBox());
}
const beforeEdges = (await edgeInfo()).length;
if (boxes[0] && boxes[2]) {
  await page.mouse.move(boxes[0].x + boxes[0].width / 2, boxes[0].y + boxes[0].height / 2);
  await page.mouse.down({ button: 'right' });
  await page.mouse.move(boxes[2].x + boxes[2].width / 2, boxes[2].y + boxes[2].height / 2, { steps: 12 });
  await page.mouse.up({ button: 'right' });
  await page.waitForTimeout(900);
}
const afterEdges = (await edgeInfo()).length;
console.log('right-drag link =', beforeEdges, '=>', afterEdges);

// 右键单击节点 → 节点菜单
if (boxes[1]) {
  await page.mouse.click(boxes[1].x + boxes[1].width / 2, boxes[1].y + boxes[1].height / 2, { button: 'right' });
  await page.waitForTimeout(400);
  const menuTexts = await page.locator('.context-menu button').allInnerTexts().catch(() => []);
  console.log('node context menu =', menuTexts.join(' | '));
  await page.keyboard.press('Escape');
}

// 双击边添加骨架折点（用 path 中点换算屏幕坐标，避免点到空白）
const edgePoint = await page.evaluate(() => {
  const el = document.querySelector('.edge-line');
  if (!el) return null;
  const total = el.getTotalLength();
  const p = el.getPointAtLength(total / 2);
  const ctm = el.getScreenCTM();
  return { x: p.x * ctm.a + p.y * ctm.c + ctm.e, y: p.x * ctm.b + p.y * ctm.d + ctm.f };
});
if (edgePoint) {
  await page.mouse.dblclick(edgePoint.x, edgePoint.y);
  await page.waitForTimeout(700);
  console.log('waypoints after dblclick =', await page.locator('.waypoint').count());
  await page.screenshot({ path: `${OUT}/71-workflow-waypoints.png`, fullPage: false });
}

// 保存并重新加载，确认骨架持久化
await page.locator('.stage-actions button').filter({ hasText: '保' }).first().click();
await page.waitForTimeout(1800);
await page.reload({ waitUntil: 'networkidle' });
await page.waitForTimeout(3000);
const reloaded = await edgeInfo();
console.log('after reload edges =', reloaded.length, 'corners =', reloaded.filter((e) => e.hasCorner).length);
await page.screenshot({ path: `${OUT}/72-workflow-reloaded.png`, fullPage: false });

console.log('api =', [...new Set(api)].join(', '));
console.log('errors =', errors.length ? [...new Set(errors)].slice(0, 10).join('\n') : 'none');
await browser.close();
