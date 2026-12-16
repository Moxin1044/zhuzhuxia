// 直接调用路由算法，检查每条边的路径与失败原因
import { routeGraph, layoutGraph } from './apps/web-antd/src/views/spider/workflow/edge-router.ts';

const BASE = 'http://127.0.0.1:8000/api';
const login = await fetch(`${BASE}/auth/login`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ username: 'admin', password: 'admin123' }),
}).then((r) => r.json());

const projects = await fetch(`${BASE}/projects`, {
  headers: { Authorization: `Bearer ${login.access_token}` },
}).then((r) => r.json());
const project = projects.find((p) => p.name.includes('图书')) ?? projects[0];
const wf = await fetch(`${BASE}/projects/${project.id}/workflow`, {
  headers: { Authorization: `Bearer ${login.access_token}` },
}).then((r) => r.json());

const nodes = wf.graph.nodes.map((n) => ({ ...n }));
const edges = wf.graph.edges.map((e) => ({ ...e }));
layoutGraph(nodes, edges, { nodeWidth: 180, nodeHeight: 72 });
console.log('layout:', nodes.map((n) => `${n.id}(${n.position.x},${n.position.y})`).join(' '));

const routes = routeGraph(nodes, edges, { nodeWidth: 180, nodeHeight: 72 });
for (const edge of edges) {
  const r = routes[edge.id];
  const label = `${edge.source} -> ${edge.target}${edge.sourceHandle ? `[${edge.sourceHandle}]` : ''}`;
  if (!r) {
    console.log('MISSING', label);
    continue;
  }
  const len = r.points.slice(1).reduce((s, p, i) => s + Math.abs(p.x - r.points[i].x) + Math.abs(p.y - r.points[i].y), 0);
  console.log(label, 'pts=' + r.points.length, 'len=' + len, JSON.stringify(r.points));
}
console.log('total edges', edges.length, 'routed', Object.keys(routes).length);
