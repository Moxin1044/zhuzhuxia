import assert from 'node:assert/strict';
import { chromium } from 'playwright';

const base = 'http://127.0.0.1:5666';
const browser = await chromium.launch({ channel: 'msedge', headless: true });
const page = await browser.newPage({ viewport: { width: 1600, height: 1100 } });
const errors = [];
page.on('pageerror', (error) => errors.push(error.message));
let lastDebug;
page.on('request', (request) => {
  if (request.url().endsWith('/api/system/debug/node') && request.method() === 'POST' && !request.postDataJSON().preview_input) lastDebug = request.postDataJSON();
});

async function runSelectedNode() {
  const response = page.waitForResponse((item) => item.url().endsWith('/api/system/debug/node') && !item.request().postDataJSON()?.preview_input);
  await page.getByRole('button', { name: '▷ 运行至此', exact: true }).click();
  const result = await (await response).json();
  assert.equal(result.ok, true, JSON.stringify(result));
  return result.result.output;
}

try {
  const auth = await (await page.request.post(`${base}/api/auth/login`, { data: { username: 'admin', password: 'admin123' } })).json();
  const headers = { Authorization: `Bearer ${auth.access_token}` };
  const projects = await (await page.request.get(`${base}/api/projects`, { headers })).json();
  const project = projects[0];
  assert.ok(project);
  const ids = [34, 16, 18, 17, 36, 37, 38, 10, 20, 11, 21, 15, 13];
  const data = {
    results: ids.map((id, index) => ({ id, key: index === 11 ? 'WEBSITE_NAME' : `KEY_${id}`, _value: index === 0 ? 0 : index === 11 ? false : `value-${id}` })),
    nested: {},
    'a.b': { 'with space': { '*': 0, 'x.y': false } },
    many: Array.from({ length: 65 }, (_, index) => ({ id: 1000 + index, text: `row-${index}` })),
  };
  let current = data.nested;
  let deepPath = '$.nested';
  for (let index = 0; index < 12; index++) {
    current[`level${index}`] = {};
    current = current[`level${index}`];
    deepPath += `.level${index}`;
  }
  current.bottom = [{ code: 'zero', value: 0 }, { code: 'false', value: false }];
  deepPath += '.bottom';
  const graph = {
    nodes: [
      { id: 'start', type: 'flow.start', name: '测试入口', config: { vars: [{ key: 'response', value: data }] }, position: { x: 80, y: 150 } },
      { id: 'json', type: 'extract.json', name: '树形选择', config: { source: '{{input.vars.response}}' }, position: { x: 400, y: 150 } },
    ], edges: [{ id: 'edge', source: 'start', target: 'json' }],
  };
  await page.route(`${base}/api/projects/${project.id}/workflow`, async (route) => {
    assert.equal(route.request().method(), 'GET', 'Never overwrite a saved workflow');
    await route.fulfill({ json: { id: 'fixture', name: 'JSON tree test', version: 1, graph } });
  });
  await page.goto(`${base}/auth/login`);
  await page.getByPlaceholder('admin', { exact: true }).fill('admin');
  await page.locator('input[type="password"]').fill('admin123');
  await page.getByRole('button', { name: 'login', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/auth/'));
  await page.goto(`${base}/spider/projects/${project.id}`);
  await page.getByRole('button', { name: '编辑 树形选择', exact: true }).click();
  await page.getByRole('button', { name: '识别上游结果', exact: true }).click();
  await page.getByRole('tree', { name: '可勾选的完整 JSON 结果', exact: true }).waitFor();

  await page.getByRole('button', { name: '展开 $.results[11]', exact: true }).click();
  await page.getByRole('checkbox', { name: '提取 $.results[11]._value', exact: true }).check();
  assert.deepEqual(JSON.parse(await page.locator('.shape-preview pre').innerText()), { _value: false });
  await page.getByRole('checkbox', { name: '提取 $.results[11].key', exact: true }).check();
  assert.deepEqual((await runSelectedNode()).items, [{ _value: false, key: 'WEBSITE_NAME' }]);

  await page.getByRole('button', { name: '单选', exact: true }).click();
  await page.getByRole('button', { name: '展开 $.results[0]', exact: true }).click();
  await page.getByRole('checkbox', { name: '提取 $.results[0]._value', exact: true }).check();
  assert.deepEqual((await runSelectedNode()).items, [{ _value: 0 }]);
  const reordered = structuredClone(lastDebug);
  reordered.graph.nodes[0].config.vars[0].value.results.reverse();
  const reorderedResult = await (await page.request.post(`${base}/api/system/debug/node`, { headers, data: reordered })).json();
  assert.deepEqual(reorderedResult.result.output.items, [{ _value: 0 }], 'Exact leaf selection must remain bound to its business ID');

  await page.getByRole('checkbox', { name: '提取 $.results[0]._value', exact: true }).uncheck();
  assert.deepEqual((await runSelectedNode()).items, [], 'Clearing the last selection must not collect everything');
  await page.getByRole('button', { name: '恢复自动提取', exact: true }).click();
  let path = '$.nested';
  for (let index = 0; index < 12; index++) {
    path += `.level${index}`;
    await page.getByRole('button', { name: `展开 ${path}`, exact: true }).click();
  }
  await page.getByRole('checkbox', { name: `提取 ${deepPath}`, exact: true }).check();
  assert.deepEqual((await runSelectedNode()).items, [{ code: 'zero', value: 0 }, { code: 'false', value: false }]);
  await page.getByRole('button', { name: `展开 ${deepPath}`, exact: true }).click();
  await page.getByRole('button', { name: `展开 ${deepPath}[1]`, exact: true }).click();
  await page.getByRole('checkbox', { name: `提取 ${deepPath}[1].value`, exact: true }).check();
  assert.deepEqual((await runSelectedNode()).items, [{ value: false }]);

  await page.getByRole('button', { name: '恢复自动提取', exact: true }).click();
  await page.getByRole('button', { name: '展开 $["a.b"]["with space"]', exact: true }).click();
  await page.getByRole('checkbox', { name: '提取 $["a.b"]["with space"]["x.y"]', exact: true }).check();
  assert.deepEqual((await runSelectedNode()).items, [{ 'x.y': false }]);
  await page.getByRole('button', { name: '恢复自动提取', exact: true }).click();
  await page.getByRole('button', { name: '继续展开 $.many', exact: true }).click();
  await page.getByRole('checkbox', { name: '提取 $.many[64]', exact: true }).check();
  assert.deepEqual((await runSelectedNode()).items, [{ id: 1064, text: 'row-64' }]);

  await page.getByRole('button', { name: '恢复自动提取', exact: true }).click();
  await page.getByRole('button', { name: '多选', exact: true }).click();
  await page.getByRole('checkbox', { name: '抓取第 1 条记录', exact: true }).check();
  await page.getByRole('button', { name: '下一页记录', exact: true }).click();
  await page.getByRole('checkbox', { name: '抓取第 12 条记录', exact: true }).check();
  await page.getByRole('checkbox', { name: '提取字段 _value', exact: true }).check();
  assert.deepEqual((await runSelectedNode()).items, [{ _value: 0 }, { _value: false }]);
  await page.evaluate(() => document.documentElement.classList.add('dark'));
  await page.screenshot({ path: 'C:/Users/Moxin/AppData/Local/Temp/opencode/json-tree-selection.png', fullPage: true });
  await page.getByRole('checkbox', { name: '提取字段 _value', exact: true }).uncheck();
  assert.deepEqual((await runSelectedNode()).items, [], 'Deselecting all fields must not restore raw data');
  assert.deepEqual(errors, []);
  console.log('PASS: full lazy JSON tree, actual leaf values, single/multi selection, ID-stable execution after reorder, 12-level bottom arrays, quoted keys, load-more beyond 40 records, record/field checkbox execution, empty selection collects nothing.');
} finally {
  await browser.close();
}
