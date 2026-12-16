// 布局与布线质量检查：穿节点、交叉、端口分散
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const BASE = 'http://127.0.0.1:5666';
const OUT = 'C:/Users/10446/Documents/deepseek-harness/default-workspace/spider-platform/screenshots';
const errors = [];

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1680, height: 1000 } });
page.on('pageerror', (e) => errors.push(e.message));
page.on('console', (m) => m.type() === 'error' && errors.push(m.text().slice(0, 160)));

await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
await page.locator('input[placeholder="admin"]').first().fill('admin');
await page.locator('input[type="password"]').first().fill('admin123');
await page.locator('button:has-text("登录")').last().click();
await page.waitForTimeout(4200);
await page.goto(`${BASE}/spider/projects/552d4f1b063d433b9d54cc1100b4e52d`, { waitUntil: 'networkidle' });
await page.waitForTimeout(3600);
await page.screenshot({ path: `${OUT}/95a-layout-before.png`, fullPage: false });

await page.locator('.stage-actions button').filter({ hasText: '自动布局' }).first().click();
await page.waitForTimeout(2200);
await page.screenshot({ path: `${OUT}/95-layout-after.png`, fullPage: false });

const stats = await page.evaluate(() => {
  const nodes = [...document.querySelectorAll('.node')].map((el) => {
    const r = el.getBoundingClientRect();
    return { name: el.innerText.split('\n')[0], x: r.x, y: r.y, w: r.width, h: r.height };
  });
  const edges = [...document.querySelectorAll('.edge-line')].map((path) => {
    const len = path.getTotalLength();
    const m = path.getScreenCTM();
    const pts = [];
    for (let d = 0; d <= len; d += 6) {
      const p = path.getPointAtLength(d);
      pts.push({ x: p.x * m.a + p.y * m.c + m.e, y: p.x * m.b + p.y * m.d + m.f });
    }
    return { d: path.getAttribute('d'), pts };
  });
  let pierce = 0;
  const hitNames = new Set();
  for (const e of edges) {
    for (const p of e.pts) {
      for (const n of nodes) {
        if (p.x > n.x + 4 && p.x < n.x + n.w - 4 && p.y > n.y + 4 && p.y < n.y + n.h - 4) {
          pierce += 1;
          hitNames.add(n.name);
        }
      }
    }
  }
  // 端口分散：统计每条边起点（前两个点）与终点
  const starts = edges.map((e) => `${Math.round(e.pts[0].x)},${Math.round(e.pts[0].y)}`);
  const uniqueStarts = new Set(starts).size;
  return {
    nodes: nodes.length,
    edges: edges.length,
    pierceSamples: pierce,
    piercedNodes: [...hitNames].slice(0, 6),
    uniqueStarts,
    totalStarts: starts.length,
  };
});
console.log('stats =', JSON.stringify(stats));
console.log('page errors =', errors.length ? [...new Set(errors)].slice(0, 5).join('\n') : 'none');
await browser.close();
