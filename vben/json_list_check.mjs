import assert from 'node:assert/strict';
import { chromium } from 'playwright';

const base = 'http://127.0.0.1:5666';
const projectId = process.env.SPIDER_TEST_PROJECT ?? 'aa5b39eecb10430a99f420147a73a0e9';
const browser = await chromium.launch({ channel: 'msedge', headless: true });
const page = await browser.newPage({ viewport: { width: 1600, height: 1050 } });
const errors = [];
page.on('pageerror', (error) => errors.push(error.message));

async function login() {
  await page.goto(`${base}/auth/login`);
  await page.getByPlaceholder('admin', { exact: true }).fill('admin');
  await page.locator('input[type="password"]').fill('admin123');
  await page.getByRole('button', { name: 'login', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/auth/'));
}

try {
  await login();
  await page.goto(`${base}/spider/projects/${projectId}`);
  await page.getByRole('button', { name: '编辑 JSON 提取', exact: true }).click();
  await page.getByRole('button', { name: '识别上游结果', exact: true }).click();
  await page.locator('.record-summary').waitFor({ timeout: 60_000 });
  assert.match(await page.locator('.record-summary').innerText(), /13\s*条记录/);
  assert.deepEqual(await page.locator('.records-table th').allTextContents(), ['#', 'id', 'key', '_value']);
  assert.equal(await page.locator('.records-table tbody tr').count(), 10);
  await page.getByRole('button', { name: '下一页记录', exact: true }).click();
  assert.equal(await page.locator('.records-table tbody tr').count(), 3);
  await page.locator('.records-table tbody tr').last().click();
  const record = JSON.parse(await page.locator('.shape-preview pre').innerText());
  assert.equal(record.id, 13);
  assert.equal(record.key, 'WEBSITE_LOGO');
  assert.match(record._value, /^https:\/\//);
  await page.evaluate(() => document.documentElement.classList.add('dark'));
  await page.waitForTimeout(300);
  await page.screenshot({ path: 'C:/Users/Moxin/AppData/Local/Temp/opencode/json-settings-13-records.png', fullPage: true });

  const graph = {
    nodes: [
      { id: 'start', type: 'flow.start', name: '测试入口', position: { x: 100, y: 150 }, config: { vars: [{ key: 'response', value: {
        groups: { '101': { items: [{ id: 34, key: 'A', _value: 'first' }] }, '205': { items: [{ id: 16, key: 'B', _value: 'second' }] } },
        users: [{ uid: 'u1', name: 'Alice' }], orders: [{ order_id: 25, total: '12.50' }],
      } }] } },
      { id: 'json', type: 'extract.json', name: '列表适配', position: { x: 420, y: 150 }, config: { source: '{{input.vars.response}}' } },
    ], edges: [{ id: 'edge', source: 'start', target: 'json' }],
  };
  await page.route(`${base}/api/projects/${projectId}/workflow`, async (route) => {
    assert.equal(route.request().method(), 'GET', 'Do not save fixture into a user project');
    await route.fulfill({ json: { id: 'fixture', name: 'list-test', version: 1, graph } });
  });
  await page.goto(`${base}/spider/projects/${projectId}`);
  await page.getByRole('button', { name: '编辑 列表适配', exact: true }).click();
  await page.getByRole('button', { name: '识别上游结果', exact: true }).click();
  await page.locator('.list-discovery').waitFor();
  await page.getByRole('checkbox', { name: '选择列表 $.groups.*.items', exact: true }).check();
  assert.match(await page.locator('.record-summary').innerText(), /2\s*条记录/);
  await page.getByRole('button', { name: '按内容生成', exact: true }).click();
  await page.getByRole('button', { name: '＋ 映射动态来源 ID（$key）', exact: true }).click();
  assert.equal(JSON.parse(await page.locator('.shape-preview pre').innerText()).source_id, '101');
  await page.getByRole('textbox', { name: '列表标识 ID', exact: true }).fill('groups');
  await page.getByRole('checkbox', { name: '选择列表 $.users', exact: true }).check();
  await page.getByRole('textbox', { name: '列表标识 ID', exact: true }).fill('users');
  await page.getByRole('button', { name: '按内容生成', exact: true }).click();
  assert.equal(await page.locator('.shape-field-row').count(), 2, 'Each list has independent field mappings');
  await page.getByRole('checkbox', { name: '选择列表 $.orders', exact: true }).check();
  await page.getByRole('textbox', { name: '列表标识 ID', exact: true }).fill('orders');
  await page.getByRole('button', { name: '按内容生成', exact: true }).click();
  const resultPromise = page.waitForResponse((response) => response.url().endsWith('/api/system/debug/node') && response.request().postDataJSON()?.preview_input !== true);
  await page.getByRole('button', { name: '▷ 运行至此', exact: true }).click();
  const result = await (await resultPromise).json();
  assert.equal(result.ok, true, JSON.stringify(result));
  assert.deepEqual(result.result.output.lists.groups.items.map((item) => item.source_id), ['101', '205']);
  assert.deepEqual(result.result.output.lists.users.items, [{ uid: 'u1', name: 'Alice' }]);
  assert.deepEqual(result.result.output.lists.orders.items, [{ order_id: 25, total: '12.50' }]);
  assert.deepEqual(errors, []);
  console.log('PASS: actual settings project returns all 13 records, all id/key/_value fields, two-page record browser, individual values; automatic dynamic-ID grouping and independent multi-list IDs/field mappings. No saved workflow changed.');
} finally {
  await browser.close();
}
