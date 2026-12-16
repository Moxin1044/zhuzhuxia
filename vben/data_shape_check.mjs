import assert from 'node:assert/strict';
import { chromium } from 'playwright';

const base = 'http://127.0.0.1:5666';
const browser = await chromium.launch({ channel: 'msedge', headless: true });
const page = await browser.newPage({ viewport: { width: 1600, height: 1050 } });
const errors = [];
page.on('pageerror', (error) => errors.push(error.message));
let saved;

try {
  const login = await page.request.post(`${base}/api/auth/login`, { data: { username: 'admin', password: 'admin123' } });
  const { access_token: token } = await login.json();
  const projects = await (await page.request.get(`${base}/api/projects`, { headers: { Authorization: `Bearer ${token}` } })).json();
  const project = projects[0];
  assert.ok(project);
  const graph = {
    nodes: [
      { id: 'start', type: 'flow.start', name: '测试入口', position: { x: 70, y: 170 }, config: { vars: [{ key: 'response', value: { data: { items: [{ title: 'Book', price: '12.50', active: false, rank: 0, unused: 'not needed' }] } } }] } },
      { id: 'json', type: 'extract.json', name: '识别JSON', position: { x: 380, y: 170 }, config: { source: '{{input.vars.response}}', path: '$.data.items' } },
      { id: 'store', type: 'data.store', name: '保存JSON', position: { x: 690, y: 170 }, config: { clear: true } },
    ], edges: [{ id: 'a', source: 'start', target: 'json' }, { id: 'b', source: 'json', target: 'store' }],
  };
  // Only this browser receives the fixture. Never alter a user's saved workflow or records.
  await page.route(`${base}/api/projects/${project.id}/workflow`, async (route) => {
    if (route.request().method() === 'PUT') saved = route.request().postDataJSON();
    await route.fulfill({ json: { id: 'preview', name: '数据格式验证', version: 1, graph: saved?.graph ?? graph } });
  });
  await page.goto(`${base}/auth/login`);
  await page.getByPlaceholder('admin', { exact: true }).fill('admin');
  await page.locator('input[type="password"]').fill('admin123');
  await page.getByRole('button', { name: 'login', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/auth/'));
  await page.goto(`${base}/spider/projects/${project.id}`);
  await page.getByRole('button', { name: '编辑 识别JSON', exact: true }).click();
  await page.getByRole('button', { name: '识别上游结果', exact: true }).click();
  await page.locator('.shape-preview').waitFor();
  assert.match(await page.locator('.shape-preview pre').innerText(), /Book/);
  await page.getByRole('button', { name: '按内容生成', exact: true }).click();
  assert.equal(await page.locator('.shape-field-row').count(), 5);
  await page.getByRole('button', { name: '删除格式字段 5', exact: true }).click();
  await page.getByRole('combobox', { name: '格式字段 2 类型', exact: true }).selectOption('number');
  assert.deepEqual(JSON.parse(await page.locator('.shape-preview pre').innerText()), { title: 'Book', price: 12.5, active: false, rank: 0 });
  const debugResponse = page.waitForResponse((response) => response.url().endsWith('/api/system/debug/node') && response.request().postDataJSON()?.preview_input !== true);
  await page.getByRole('button', { name: '▷ 运行至此', exact: true }).click();
  const result = await (await debugResponse).json();
  assert.equal(result.ok, true, JSON.stringify(result));
  assert.deepEqual(result.result.output.items, [{ title: 'Book', price: 12.5, active: false, rank: 0 }]);

  await page.getByRole('button', { name: '编辑 保存JSON', exact: true }).click();
  await page.getByRole('button', { name: '识别上游结果', exact: true }).click();
  await page.locator('.shape-preview').waitFor();
  await page.getByRole('combobox', { name: '保存方式', exact: true }).selectOption('fields');
  await page.getByRole('button', { name: '按内容生成', exact: true }).click();
  assert.equal(await page.locator('.shape-field-row').count(), 4);
  await page.getByRole('textbox', { name: '格式字段 1 名称', exact: true }).fill('product.title');
  assert.equal(JSON.parse(await page.locator('.shape-preview pre').innerText()).product.title, 'Book');
  await page.getByRole('combobox', { name: '保存方式', exact: true }).selectOption('template');
  const format = { product: { name: '{{record.title}}', active: '{{record.active}}' }, rank: '{{record.rank}}' };
  await page.getByRole('textbox', { name: '保存 JSON 模板', exact: true }).fill(JSON.stringify(format, null, 2));
  assert.deepEqual(JSON.parse(await page.locator('.shape-preview pre').innerText()), { product: { name: 'Book', active: false }, rank: 0 });
  await page.locator('.stage-actions button').first().click();
  assert.deepEqual(saved.graph.nodes.find((node) => node.id === 'store').config, { clear: true, format });
  await page.evaluate(() => document.documentElement.classList.add('dark'));
  await page.waitForTimeout(350);
  await page.screenshot({ path: 'C:/Users/Moxin/AppData/Local/Temp/opencode/data-format-editor.png', fullPage: true });
  assert.deepEqual(errors, []);
  console.log('PASS: real upstream preview and extraction API, content discovery, generated fields, type conversion, false/zero, nested storage mappings, JSON format template, exact save payload; no user workflow or stored records modified');
} finally {
  await browser.close();
}
