import assert from 'node:assert/strict';
import { chromium } from 'playwright';

const browser = await chromium.launch({ channel: 'msedge', headless: true });
const page = await browser.newPage({ viewport: { width: 1600, height: 1050 } });
const errors = [];
page.on('pageerror', (error) => errors.push(error.message));
const base = 'http://127.0.0.1:5666';

try {
  await page.goto(`${base}/auth/login`);
  await page.getByPlaceholder('admin', { exact: true }).fill('admin');
  await page.locator('input[type="password"]').fill('admin123');
  await page.getByRole('button', { name: 'login', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/auth/'), { timeout: 60_000 });
  await page.goto(`${base}/spider/monitor`);
  await page.locator('.conn.on').waitFor({ timeout: 30_000 });
  const scene = page.locator('.spider-web-wrap');
  await scene.locator('.scene-node').first().waitFor();
  assert.equal(await scene.getAttribute('data-view'), '3d');
  assert.equal(await scene.locator('.scene-node').count(), 9);
  await page.evaluate(() => document.documentElement.classList.add('dark'));
  await page.waitForTimeout(700);
  await page.screenshot({ path: 'C:/Users/Moxin/AppData/Local/Temp/opencode/monitor-3d-dark.png', fullPage: true });

  await scene.locator('.scene-node').first().click();
  assert.equal(await scene.locator('.node-inspector').count(), 1);
  await scene.getByRole('button', { name: '关闭节点详情' }).click();
  await scene.locator('.orbit-button').click();
  const canvas = scene.locator('canvas');
  const box = await canvas.boundingBox();
  const before = await scene.locator('.scene-node').first().getAttribute('style');
  await page.mouse.move(box.x + 50, box.y + box.height * 0.62);
  await page.mouse.down();
  await page.mouse.move(box.x + 190, box.y + box.height * 0.67, { steps: 10 });
  await page.mouse.up();
  await page.waitForTimeout(400);
  assert.notEqual(await scene.locator('.scene-node').first().getAttribute('style'), before, 'Dragging must orbit 3D nodes');
  assert.equal(await scene.evaluate((el) => el.classList.contains('is-dragging')), false);
  await scene.getByRole('button', { name: '2D', exact: true }).click();
  assert.equal(await scene.getAttribute('data-view'), '2d');
  await scene.getByRole('button', { name: '放大拓扑', exact: true }).click();
  assert.equal(await scene.locator('.scene-zoom > span').innerText(), '110%');
  await scene.getByRole('button', { name: '重置拓扑视角', exact: true }).click();
  assert.equal(await scene.locator('.scene-zoom > span').innerText(), '100%');
  await scene.getByRole('button', { name: '3D', exact: true }).click();
  await page.getByRole('button', { name: '全屏大屏', exact: true }).click();
  await page.waitForFunction(() => document.fullscreenElement?.classList.contains('monitor'));
  await page.getByRole('button', { name: '退出全屏', exact: true }).click();
  await page.waitForFunction(() => !document.fullscreenElement);
  await page.evaluate(() => document.documentElement.classList.remove('dark'));
  await page.waitForTimeout(500);
  await page.screenshot({ path: 'C:/Users/Moxin/AppData/Local/Temp/opencode/monitor-3d-light.png', fullPage: true });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.evaluate(() => document.documentElement.classList.add('dark'));
  await page.waitForTimeout(600);
  await page.screenshot({ path: 'C:/Users/Moxin/AppData/Local/Temp/opencode/monitor-3d-1280.png', fullPage: true });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.waitForFunction(() => document.querySelector('.orbit-button')?.disabled);
  assert.equal(await scene.locator('.orbit-button').isDisabled(), true);
  await page.goto(`${base}/dashboard/overview`);
  await page.locator('.spider-web-wrap .scene-node').first().waitFor();
  assert.equal(await page.locator('.spider-web-wrap').getAttribute('data-view'), '3d');
  assert.deepEqual(errors, []);
  console.log('PASS: real monitor WebSocket, 3D scene, node details, orbit, 2D/3D, zoom/reset, fullscreen, light/dark, 1280 viewport, reduced motion and shared overview scene');
} finally {
  await browser.close();
}
