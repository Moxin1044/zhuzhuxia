// Run against the local API and frontend; canvas changes are never saved.
import assert from 'node:assert/strict';
import { chromium } from 'playwright';

const base = process.env.SPIDER_TEST_BASE ?? 'http://127.0.0.1:5666';
let browser;
try {
  browser = await chromium.launch({ channel: 'msedge', headless: true });
} catch {
  browser = await chromium.launch({ headless: true });
}
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
page.setDefaultTimeout(30_000);
const errors = [];
page.on('pageerror', (error) => errors.push(error.message));

try {
  const loginResponse = await page.request.post(`${base}/api/auth/login`, {
    data: { username: 'admin', password: 'admin123' },
  });
  assert.ok(loginResponse.ok(), 'Local API login must work');
  const { access_token: token } = await loginResponse.json();
  const projectsResponse = await page.request.get(`${base}/api/projects`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  const projects = await projectsResponse.json();
  let project;
  for (const candidate of projects) {
    const response = await page.request.get(`${base}/api/projects/${candidate.id}/workflow`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (response.ok() && (await response.json()).graph?.nodes?.length) {
      project = candidate;
      break;
    }
  }
  assert.ok(project, 'Need an existing workflow to verify gestures');

  await page.goto(`${base}/auth/login`);
  await page.getByPlaceholder('admin', { exact: true }).fill('admin');
  await page.locator('input[type="password"]').fill('admin123');
  await page.getByRole('button', { name: 'login', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/auth/'), { timeout: 60_000 });
  await page.goto(`${base}/spider/projects/${project.id}`);
  const node = page.locator('.node').first();
  await node.waitFor({ timeout: 60_000 });
  const position = () => node.evaluate((element) => [element.style.left, element.style.top]);
  const center = async () => {
    const box = await node.boundingBox();
    assert.ok(box);
    return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
  };
  const before = await position();

  // A normal click followed by a delayed hover reproduces the former stuck timer.
  await node.click();
  assert.equal(await page.locator('.inspector .node-name-field').count(), 1);
  await page.waitForTimeout(650);
  let point = await center();
  await page.mouse.move(point.x + 55, point.y + 30);
  assert.deepEqual(await position(), before, 'Click and later hover must not move a card');
  assert.equal(await node.evaluate((el) => el.classList.contains('pressing')), false);

  // A short press with pointer movement must not drag, including after timeout.
  point = await center();
  await page.mouse.move(point.x, point.y);
  await page.mouse.down();
  await page.waitForTimeout(80);
  await page.mouse.move(point.x + 50, point.y + 30);
  await page.waitForTimeout(600);
  await page.mouse.move(point.x + 80, point.y + 45);
  await page.mouse.up();
  assert.deepEqual(await position(), before, 'Movement before long-press cancels dragging');

  // Even a 300ms click remains editing, not a drag.
  point = await center();
  await page.mouse.move(point.x, point.y);
  await page.mouse.down();
  await page.waitForTimeout(300);
  await page.mouse.up();
  await page.waitForTimeout(600);
  await page.mouse.move(point.x + 70, point.y + 30);
  assert.deepEqual(await position(), before, 'Release on card must clear the timer');

  point = await center();
  await page.mouse.move(point.x, point.y);
  await page.mouse.down();
  await page.waitForTimeout(600);
  assert.equal(await node.evaluate((el) => el.classList.contains('pressing')), true);
  await page.mouse.move(point.x + 60, point.y + 40, { steps: 5 });
  await page.mouse.up();
  const moved = await position();
  assert.notDeepEqual(moved, before, 'A deliberate long-press must allow dragging');
  await page.mouse.move(point.x + 110, point.y + 80);
  assert.deepEqual(await position(), moved, 'Release must immediately stop dragging');

  await page.waitForTimeout(350);
  await page.getByRole('button', { name: '撤销', exact: true }).click();
  assert.deepEqual(await position(), before, 'Undo restores original coordinates');
  assert.deepEqual(errors, [], 'No browser runtime errors');
  console.log(`PASS: API + browser login, workflow page, click-to-edit, no hover drift, no short-press drag, 500ms long-press drag, release cleanup, undo. Project: ${project.name}`);
} finally {
  await browser.close();
}
