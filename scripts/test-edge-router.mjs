// Node >=22.18: node scripts/test-edge-router.mjs
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { curvedPath, routeGraph, waypointInsertionIndex } from '../vben/apps/web-antd/src/views/spider/workflow/edge-router.ts';

for (const [name, position, horizontal] of [
  ['right, off grid', { x: 301, y: 75 }, true],
  ['right and above', { x: 301, y: -75 }, true],
  ['below, off grid', { x: 37, y: 301 }, false],
  ['above, off grid', { x: 37, y: -301 }, false],
]) {
  test(`endpoint normals: ${name}`, () => {
    const nodes = [
      { id: 'a', position: { x: 0, y: 0 } },
      { id: 'b', position },
    ];
    const route = routeGraph(nodes, [{ id: 'e', source: 'a', target: 'b' }], { nodeWidth: 208, nodeHeight: 88 }).e;
    assert.ok(route, 'route must exist');
    const points = route.points;
    for (let i = 1; i < points.length; i++) {
      assert.ok(points[i].x === points[i - 1].x || points[i].y === points[i - 1].y, 'segments must be orthogonal');
    }
    const first = points[0];
    const next = points[1];
    const last = points.at(-1);
    const previous = points.at(-2);
    if (horizontal) {
      assert.equal(first.y, next.y);
      assert.ok(next.x > first.x, 'leave source to the right');
      assert.equal(last.y, previous.y);
      assert.ok(last.x > previous.x, 'enter target from the left');
    } else {
      assert.equal(first.x, next.x);
      assert.equal(last.x, previous.x);
      assert.equal(Math.sign(next.y - first.y), Math.sign(position.y));
      assert.equal(Math.sign(last.y - previous.y), Math.sign(position.y));
    }
  });
}

test('manual waypoints preserve endpoint directions', () => {
  const nodes = [
    { id: 'a', position: { x: 0, y: 0 } },
    { id: 'b', position: { x: 301, y: 75 } },
  ];
  const route = routeGraph(nodes, [{ id: 'e', source: 'a', target: 'b', waypoints: [{ x: 250, y: 200 }] }], { nodeWidth: 208, nodeHeight: 88 }).e;
  assert.ok(route.manual);
  assert.equal(route.points[0].y, route.points[1].y);
  assert.ok(route.points[1].x > route.points[0].x);
  assert.equal(route.points.at(-1).y, route.points.at(-2).y);
  assert.ok(route.points.at(-1).x > route.points.at(-2).x);
});

test('pagination return edge approaches target from below', () => {
  const route = routeGraph([
    { id: 'a', position: { x: 600, y: 0 } },
    { id: 'b', position: { x: 0, y: 0 } },
  ], [{ id: 'e', source: 'a', target: 'b' }]).e;
  assert.ok(route);
  assert.equal(route.points.at(-1).x, route.points.at(-2).x);
  assert.ok(route.points.at(-1).y < route.points.at(-2).y);
});

test('one obstructed edge does not hide unrelated edges', () => {
  const routes = routeGraph([
    { id: 'a', position: { x: 0, y: 0 } },
    { id: 'b', position: { x: 320, y: 0 } },
    { id: 'cover', position: { x: 200, y: 0 } },
    { id: 'c', position: { x: 0, y: 300 } },
    { id: 'd', position: { x: 320, y: 300 } },
  ], [
    { id: 'blocked', source: 'a', target: 'b' },
    { id: 'good', source: 'c', target: 'd' },
  ], { nodeWidth: 208, nodeHeight: 88 });
  assert.ok(routes.blocked.fallback);
  assert.ok(routes.blocked.path);
  assert.ok(routes.good.path);
  assert.ok(!routes.good.fallback);
});

test('oversized canvas keeps visible fallback edges', () => {
  const routes = routeGraph([
    { id: 'a', position: { x: 0, y: 0 } },
    { id: 'b', position: { x: 1000000, y: 1000000 } },
  ], [{ id: 'e', source: 'a', target: 'b' }]);
  assert.ok(routes.e.fallback);
  assert.ok(routes.e.path);
});

test('pagination return edge avoids nodes below its source', () => {
  const obstacle = { x: 580, y: 160, w: 208, h: 88 };
  const route = routeGraph([
    { id: 'a', position: { x: 600, y: 0 } },
    { id: 'b', position: { x: 0, y: 0 } },
    { id: 'obstacle', position: { x: obstacle.x, y: obstacle.y } },
  ], [{ id: 'e', source: 'a', target: 'b' }], { nodeWidth: 208, nodeHeight: 88 }).e;
  assert.ok(!route.fallback);
  for (let i = 1; i < route.points.length; i++) {
    const a = route.points[i - 1];
    const b = route.points[i];
    const intersects = a.x === b.x
      ? a.x > obstacle.x && a.x < obstacle.x + obstacle.w && Math.max(a.y, b.y) > obstacle.y && Math.min(a.y, b.y) < obstacle.y + obstacle.h
      : a.y > obstacle.y && a.y < obstacle.y + obstacle.h && Math.max(a.x, b.x) > obstacle.x && Math.min(a.x, b.x) < obstacle.x + obstacle.w;
    assert.ok(!intersects, 'return edge must not pass through the obstacle');
  }
});

test('blocked return port remains visible and requests adjustment', () => {
  const route = routeGraph([
    { id: 'a', position: { x: 600, y: 0 } },
    { id: 'b', position: { x: 0, y: 0 } },
    { id: 'obstacle', position: { x: 580, y: 120 } },
  ], [{ id: 'e', source: 'a', target: 'b' }], { nodeWidth: 208, nodeHeight: 88 }).e;
  assert.ok(route.fallback);
  assert.ok(route.path);
});

test('straight mode has no generated bends, including return edges', () => {
  for (const x of [320, -320]) {
    const route = routeGraph([
      { id: 'a', position: { x: 0, y: 0 } },
      { id: 'b', position: { x, y: 80 } },
    ], [{ id: 'e', source: 'a', target: 'b' }], { routing: 'straight' }).e;
    assert.equal(route.points.length, 2);
    assert.equal((route.path.match(/L/g) ?? []).length, 1);
    assert.equal(route.manual, false);
    assert.equal(route.mid.x, (route.points[0].x + route.points[1].x) / 2);
    assert.equal(route.mid.y, (route.points[0].y + route.points[1].y) / 2);
  }
});

test('straight skeleton uses only saved waypoints and clears back to a line', () => {
  const nodes = [
    { id: 'a', position: { x: 0, y: 0 } },
    { id: 'b', position: { x: 320, y: 80 } },
  ];
  const edge = { id: 'e', source: 'a', target: 'b', waypoints: [{ x: 220, y: 160 }, { x: 280, y: 160 }] };
  const route = routeGraph(nodes, [edge], { routing: 'straight' }).e;
  assert.deepEqual(route.points.slice(1, -1), edge.waypoints);
  assert.equal(route.manual, true);
  edge.waypoints = [];
  assert.equal(routeGraph(nodes, [edge], { routing: 'straight' }).e.points.length, 2);
});

test('skeleton insertion follows the clicked segment rather than appending', () => {
  const points = [{ x: 0, y: 0 }, { x: 100, y: 100 }, { x: 200, y: 100 }, { x: 300, y: 0 }];
  assert.equal(waypointInsertionIndex(points, { x: 50, y: 50 }), 0);
  assert.equal(waypointInsertionIndex(points, { x: 150, y: 100 }), 1);
  assert.equal(waypointInsertionIndex(points, { x: 250, y: 50 }), 2);
  assert.equal(waypointInsertionIndex([{ x: 0, y: 0 }, { x: 0, y: 0 }], { x: 0, y: 0 }), 0);
});

test('curve mode keeps horizontal and vertical connections straight', () => {
  assert.equal(curvedPath([{ x: 0, y: 0 }, { x: 100, y: 0 }]), 'M 0 0 L 100 0');
  assert.equal(curvedPath([{ x: 0, y: 0 }, { x: 0, y: 100 }]), 'M 0 0 L 0 100');
  assert.match(curvedPath([{ x: 0, y: 0 }, { x: 100, y: 80 }]), / C /);
});

test('curve mode retains saved skeleton points without generated elbows', () => {
  const route = routeGraph([
    { id: 'a', position: { x: 0, y: 0 } },
    { id: 'b', position: { x: 400, y: 100 } },
  ], [{ id: 'e', source: 'a', target: 'b', waypoints: [{ x: 250, y: 200 }] }], { routing: 'curve' }).e;
  assert.equal(route.points.length, 3);
  assert.ok(route.path.includes('250 200'));
  assert.equal(route.manual, true);
  assert.match(route.path, / C /);
});
