/**
 * 正交连线路由 + 分层布局。
 *
 * 路由思路参考成熟拓扑编辑器：
 * - 网格 A*（转弯惩罚 + 通道拥挤惩罚）
 * - 同侧端口均匀分配（fan ports），避免多条边从同一点出发
 * - 多轮尝试（不同边排序）取交叉/重叠/长度综合得分最优
 * - 手动路点（骨架折点）优先，不参与自动寻路
 */

export interface Point {
  x: number;
  y: number;
}

export interface Rect {
  h: number;
  w: number;
  x: number;
  y: number;
}

export interface RouteResult {
  points: Point[];
  path: string;
  mid: Point;
  manual: boolean;
  fallback?: boolean;
}

const GRID = 16;
const TURN_PENALTY = 2.8;
const OVERLAP_PENALTY = 3;
const PAD = 12;
const PORT_STUB = 24;

const EPS = 0.5;

function nearly(a: number, b: number, eps = EPS) {
  return Math.abs(a - b) < eps;
}

function samePoint(a: Point, b: Point) {
  return nearly(a.x, b.x) && nearly(a.y, b.y);
}

/** 把任意折线"正交化"：每段先水平后垂直；keepCollinear=true 时保留手动路点 */
export function orthogonalize(points: Point[], keepCollinear = false): Point[] {
  const out: Point[] = [points[0]!];
  for (let i = 1; i < points.length; i += 1) {
    const prev = out[out.length - 1]!;
    const next = points[i]!;
    if (samePoint(prev, next)) continue;
    if (!nearly(prev.x, next.x) && !nearly(prev.y, next.y)) {
      out.push({ x: next.x, y: prev.y });
    }
    out.push(next);
  }
  if (keepCollinear) return out;
  return out.filter((p, index) => {
    if (index === 0 || index === out.length - 1) return true;
    const prev = out[index - 1]!;
    const next = out[index + 1]!;
    return !(
      (nearly(prev.x, p.x) && nearly(p.x, next.x)) ||
      (nearly(prev.y, p.y) && nearly(p.y, next.y))
    );
  });
}

/** 生成圆角 SVG path */
export function roundedPath(points: Point[], radius = 12): string {
  const pts = points.filter((p, i) => i === 0 || !samePoint(p, points[i - 1]!));
  if (pts.length === 0) return '';
  if (pts.length === 1) return `M ${pts[0]!.x} ${pts[0]!.y}`;
  if (pts.length === 2) return `M ${pts[0]!.x} ${pts[0]!.y} L ${pts[1]!.x} ${pts[1]!.y}`;

  let d = `M ${pts[0]!.x} ${pts[0]!.y}`;
  for (let i = 1; i < pts.length - 1; i += 1) {
    const prev = pts[i - 1]!;
    const curr = pts[i]!;
    const next = pts[i + 1]!;
    const inLen = Math.abs(curr.x - prev.x) + Math.abs(curr.y - prev.y);
    const outLen = Math.abs(next.x - curr.x) + Math.abs(next.y - curr.y);
    if (inLen < 8 || outLen < 8) {
      d += ` L ${curr.x} ${curr.y}`;
      continue;
    }
    const r = Math.max(2, Math.min(radius, inLen / 2, outLen / 2));
    const inDir = { x: Math.sign(curr.x - prev.x), y: Math.sign(curr.y - prev.y) };
    const outDir = { x: Math.sign(next.x - curr.x), y: Math.sign(next.y - curr.y) };
    const start = { x: curr.x - inDir.x * r, y: curr.y - inDir.y * r };
    const end = { x: curr.x + outDir.x * r, y: curr.y + outDir.y * r };
    d += ` L ${start.x} ${start.y} Q ${curr.x} ${curr.y} ${end.x} ${end.y}`;
  }
  const last = pts[pts.length - 1]!;
  d += ` L ${last.x} ${last.y}`;
  return d;
}

function pathLength(points: Point[]) {
  let total = 0;
  for (let i = 0; i < points.length - 1; i += 1) {
    total += Math.abs(points[i]!.x - points[i + 1]!.x) + Math.abs(points[i]!.y - points[i + 1]!.y);
  }
  return total;
}

function pickMid(points: Point[]): Point {
  if (points.length === 0) return { x: 0, y: 0 };
  const total = pathLength(points);
  let walked = 0;
  for (let i = 0; i < points.length - 1; i += 1) {
    const a = points[i]!;
    const b = points[i + 1]!;
    const len = Math.abs(a.x - b.x) + Math.abs(a.y - b.y);
    if (walked + len >= total / 2) {
      const ratio = len === 0 ? 0 : (total / 2 - walked) / len;
      return { x: a.x + (b.x - a.x) * ratio, y: a.y + (b.y - a.y) * ratio };
    }
    walked += len;
  }
  return points[points.length - 1]!;
}

export function nodeRect(node: any, width = 180, height = 72): Rect {
  return {
    x: node.position?.x ?? 0,
    y: node.position?.y ?? 0,
    w: node.width ?? width,
    h: node.height ?? height,
  };
}

export function edgeAnchors(source: Rect, target: Rect): { start: Point; end: Point } {
  const sc = { x: source.x + source.w / 2, y: source.y + source.h / 2 };
  const tc = { x: target.x + target.w / 2, y: target.y + target.h / 2 };
  const dx = tc.x - sc.x;
  const dy = tc.y - sc.y;
  const horizontal = Math.abs(dx) >= Math.abs(dy);
  if (horizontal) {
    const right = dx >= 0;
    return {
      start: { x: right ? source.x + source.w : source.x, y: sc.y },
      end: { x: right ? target.x : target.x + target.w, y: tc.y },
    };
  }
  const down = dy >= 0;
  return {
    start: { x: sc.x, y: down ? source.y + source.h : source.y },
    end: { x: tc.x, y: down ? target.y : target.y + target.h },
  };
}

/* ----------------------------- 布局 ----------------------------- */

/** 分层布局：按拓扑深度分列，层内按父节点重心排序，减少交叉 */
export function layoutGraph(
  nodes: any[],
  edges: any[],
  options: { nodeWidth?: number; nodeHeight?: number; originX?: number; originY?: number } = {},
): void {
  const width = options.nodeWidth ?? 180;
  const height = options.nodeHeight ?? 72;
  const originX = options.originX ?? 80;
  const originY = options.originY ?? 90;
  if (nodes.length === 0) return;

  const ids = new Set(nodes.map((n) => n.id));
  const incoming = new Map<string, string[]>();
  const outgoing = new Map<string, string[]>();
  nodes.forEach((n) => {
    incoming.set(n.id, []);
    outgoing.set(n.id, []);
  });
  edges.forEach((e) => {
    if (!ids.has(e.source) || !ids.has(e.target)) return;
    outgoing.get(e.source)!.push(e.target);
    incoming.get(e.target)!.push(e.source);
  });

  // 最长路径分层（环用 BFS 深度兜底）
  const depth = new Map<string, number>();
  const roots = nodes.filter((n) => (incoming.get(n.id) ?? []).length === 0).map((n) => n.id);
  const queue: string[] = roots.length > 0 ? [...roots] : [nodes[0]!.id];
  queue.forEach((id) => depth.set(id, 0));
  let guard = 0;
  // 每个节点只取首次到达的深度：分页/重试这类回边会形成环，
  // 若按最长路径不断加深，深度会一路涨到 guard 上限，布局被拉成一条极长的线。
  const assigned = new Set<string>(roots.length > 0 ? roots : [nodes[0]!.id]);
  while (queue.length > 0 && guard < 10000) {
    guard += 1;
    const id = queue.shift()!;
    const current = depth.get(id) ?? 0;
    for (const next of outgoing.get(id) ?? []) {
      if (assigned.has(next)) continue;
      assigned.add(next);
      depth.set(next, current + 1);
      queue.push(next);
    }
  }
  nodes.forEach((n) => {
    if (!depth.has(n.id)) depth.set(n.id, 0);
  });

  // 分层
  const layers = new Map<number, string[]>();
  nodes.forEach((n) => {
    const d = depth.get(n.id) ?? 0;
    const list = layers.get(d) ?? [];
    list.push(n.id);
    layers.set(d, list);
  });

  const byId = new Map(nodes.map((n) => [n.id, n]));
  const sortedDepths = [...layers.keys()].sort((a, b) => a - b);
  const layerIndex = new Map<number, number>();
  sortedDepths.forEach((d, i) => layerIndex.set(d, i));

  // 层内顺序：重心（父节点平均层内序）升序，减少交叉
  const orderInLayer = new Map<string, number>();
  for (const d of sortedDepths) {
    const list = layers.get(d)!;
    const scored = list.map((id) => {
      const parents = (incoming.get(id) ?? []).filter((p) => orderInLayer.has(p));
      const score = parents.length
        ? parents.reduce((sum, p) => sum + (orderInLayer.get(p) ?? 0), 0) / parents.length
        : Number.MAX_SAFE_INTEGER;
      return { id, score };
    });
    scored.sort((a, b) => a.score - b.score);
    scored.forEach((item, index) => orderInLayer.set(item.id, index));
    layers.set(
      d,
      scored.map((item) => item.id),
    );
  }

  const columnGap = 84;
  const rowGap = 56;
  const columnStep = width + columnGap;
  const rowStep = height + rowGap;
  const maxRows = Math.max(...sortedDepths.map((d) => layers.get(d)!.length));
  // 一行放太多列会把画布撑成一条超长横线，缩放后节点和连线都糊在一起。
  // 超过 4 列就折行，保持单屏可读的缩放比例。
  const maxColsPerBand = 4;
  const bandStep = maxRows * rowStep + 90;

  for (const d of sortedDepths) {
    const list = layers.get(d)!;
    const col = layerIndex.get(d)!;
    const band = Math.floor(col / maxColsPerBand);
    const colInBand = col % maxColsPerBand;
    const totalHeight = list.length * rowStep;
    const offset = Math.max(0, ((maxRows * rowStep) - totalHeight) / 2);
    list.forEach((id, index) => {
      const node = byId.get(id);
      if (!node) return;
      node.position = {
        x: originX + colInBand * columnStep,
        y: Math.round(originY + band * bandStep + offset + index * rowStep),
      };
    });
  }
}

/* ----------------------------- 路由 ----------------------------- */

interface Port {
  point: Point;
  outer: Point;
}

function sideOf(s: Rect, t: Rect): ['left' | 'right' | 'top' | 'bottom', 'left' | 'right' | 'top' | 'bottom'] {
  const scx = s.x + s.w / 2;
  const scy = s.y + s.h / 2;
  const tcx = t.x + t.w / 2;
  const tcy = t.y + t.h / 2;
  const dx = tcx - scx;
  const dy = tcy - scy;
  if (Math.abs(dy) > Math.abs(dx)) {
    return dy >= 0 ? ['bottom', 'top'] : ['top', 'bottom'];
  }
  return dx >= 0 ? ['right', 'left'] : ['left', 'right'];
}

class MinHeap {
  private items: { f: number; g: number; key: number; x: number; y: number }[] = [];

  get size() {
    return this.items.length;
  }

  push(item: { f: number; g: number; key: number; x: number; y: number }) {
    this.items.push(item);
    let i = this.items.length - 1;
    while (i > 0) {
      const parent = (i - 1) >> 1;
      if (this.items[parent]!.f <= this.items[i]!.f) break;
      [this.items[parent], this.items[i]] = [this.items[i]!, this.items[parent]!];
      i = parent;
    }
  }

  pop() {
    if (this.items.length === 0) return undefined;
    const top = this.items[0]!;
    const last = this.items.pop()!;
    if (this.items.length > 0) {
      this.items[0] = last;
      let i = 0;
      for (;;) {
        const left = i * 2 + 1;
        const right = left + 1;
        let smallest = i;
        if (left < this.items.length && this.items[left]!.f < this.items[smallest]!.f) smallest = left;
        if (right < this.items.length && this.items[right]!.f < this.items[smallest]!.f) smallest = right;
        if (smallest === i) break;
        [this.items[smallest], this.items[i]] = [this.items[i]!, this.items[smallest]!];
        i = smallest;
      }
    }
    return top;
  }
}

interface RouteContext {
  blocked: Uint8Array;
  h: number;
  maxX: number;
  maxY: number;
  minX: number;
  minY: number;
  orientation: Uint8Array;
  usage: Map<number, number>;
  w: number;
}

function cellOf(ctx: RouteContext, x: number, y: number) {
  return (y - ctx.minY) * ctx.w + (x - ctx.minX);
}

function routeOne(
  ctx: RouteContext,
  start: Point,
  goal: Point,
): Point[] | null {
  const sx = Math.round(start.x / GRID);
  const sy = Math.round(start.y / GRID);
  const tx = Math.round(goal.x / GRID);
  const ty = Math.round(goal.y / GRID);
  if (
    sx < ctx.minX || sx > ctx.maxX || sy < ctx.minY || sy > ctx.maxY ||
    tx < ctx.minX || tx > ctx.maxX || ty < ctx.minY || ty > ctx.maxY
  ) {
    return null;
  }
  const startCell = cellOf(ctx, sx, sy);
  const goalCell = cellOf(ctx, tx, ty);
  if (ctx.blocked[startCell] || ctx.blocked[goalCell]) return null;

  const dirs = [
    [1, 0],
    [0, 1],
    [-1, 0],
    [0, -1],
  ] as const;
  const heap = new MinHeap();
  const best = new Map<number, number>();
  const parent = new Map<number, number>();
  const startKey = startCell * 4 + 0;
  heap.push({ x: sx, y: sy, key: startKey, g: 0, f: Math.abs(sx - tx) + Math.abs(sy - ty) });
  best.set(startKey, 0);

  let endKey: number | null = null;
  let guard = 0;
  while (heap.size > 0 && guard < 400000) {
    guard += 1;
    const current = heap.pop()!;
    if (current.g > (best.get(current.key) ?? Infinity)) continue;
    if (cellOf(ctx, current.x, current.y) === goalCell) {
      endKey = current.key;
      break;
    }
    for (let dir = 0; dir < 4; dir += 1) {
      const nx = current.x + dirs[dir]![0];
      const ny = current.y + dirs[dir]![1];
      if (nx < ctx.minX || nx > ctx.maxX || ny < ctx.minY || ny > ctx.maxY) continue;
      const cell = cellOf(ctx, nx, ny);
      if (ctx.blocked[cell]) continue;
      const prevCell = cellOf(ctx, current.x, current.y);
      const segment = Math.min(cell, prevCell) * 1_000_000 + Math.max(cell, prevCell);
      const turn = current.key % 4 !== dir ? TURN_PENALTY : 0;
      // 与已有线路垂直相交时加惩罚，尽量让走线不交叉
      const perpendicular = dir % 2 === 0 ? 2 : 1;
      const crossing = (ctx.orientation[cell]! & perpendicular) || (ctx.orientation[prevCell]! & perpendicular);
      const g =
        current.g +
        1 +
        turn +
        (ctx.usage.get(segment) ?? 0) * OVERLAP_PENALTY +
        (crossing ? 26 : 0);
      const key = cell * 4 + dir;
      if (g >= (best.get(key) ?? Infinity)) continue;
      best.set(key, g);
      parent.set(key, current.key);
      heap.push({ x: nx, y: ny, key, g, f: g + Math.abs(nx - tx) + Math.abs(ny - ty) });
    }
  }
  if (endKey === null) return null;

  const cells: Point[] = [];
  for (let key: number | undefined = endKey; key !== undefined; key = parent.get(key)) {
    const cell = Math.floor(key / 4);
    cells.push({
      x: (cell % ctx.w) + ctx.minX,
      y: Math.floor(cell / ctx.w) + ctx.minY,
    });
    if (!parent.has(key)) break;
  }
  cells.reverse();

  // 记录通道占用与方向（用于拥挤/交叉惩罚）
  for (let i = 1; i < cells.length; i += 1) {
    const a = cellOf(ctx, cells[i - 1]!.x, cells[i - 1]!.y);
    const b = cellOf(ctx, cells[i]!.x, cells[i]!.y);
    const segment = Math.min(a, b) * 1_000_000 + Math.max(a, b);
    ctx.usage.set(segment, (ctx.usage.get(segment) ?? 0) + 1);
    const bit = cells[i - 1]!.y === cells[i]!.y ? 1 : 2;
    ctx.orientation[a] = (ctx.orientation[a] ?? 0) | bit;
    ctx.orientation[b] = (ctx.orientation[b] ?? 0) | bit;
  }

  return cells.map((c) => ({ x: c.x * GRID, y: c.y * GRID }));
}

function quality(points: Point[]) {
  let bends = Math.max(0, points.length - 2);
  let length = pathLength(points);
  // 粗略惩罚：长直线优先于频繁折返
  return length + bends * 30;
}

function simplify(points: Point[]): Point[] {
  const out: Point[] = [];
  for (const p of points) {
    const last = out[out.length - 1];
    if (last && samePoint(last, p)) continue;
    if (out.length >= 2) {
      const prev = out[out.length - 2]!;
      if (
        (nearly(prev.x, last!.x) && nearly(last!.x, p.x)) ||
        (nearly(prev.y, last!.y) && nearly(last!.y, p.y))
      ) {
        out[out.length - 1] = p;
        continue;
      }
    }
    out.push(p);
  }
  return out;
}

export interface RouteGraphOptions {
  routing?: 'orthogonal' | 'straight' | 'curve';
  nodeWidth?: number;
  nodeHeight?: number;
  radius?: number;
}

/** 一次性为整张图布线：端口分配 + 网格 A* + 多轮取优 */
export function routeGraph(
  nodes: any[],
  edges: any[],
  options: RouteGraphOptions = {},
): Record<string, RouteResult> {
  const nodeWidth = options.nodeWidth ?? 180;
  const nodeHeight = options.nodeHeight ?? 72;
  const radius = options.radius ?? 12;
  const result: Record<string, RouteResult> = {};
  if (nodes.length === 0) return result;

  const rects = new Map<string, Rect>();
  nodes.forEach((n) => rects.set(n.id, nodeRect(n, nodeWidth, nodeHeight)));
  const valid = edges.filter((e) => rects.has(e.source) && rects.has(e.target));

  if (options.routing === 'straight' || options.routing === 'curve') {
    for (const edge of valid) {
      const { start, end } = edgeAnchors(rects.get(edge.source)!, rects.get(edge.target)!);
      const waypoints = Array.isArray(edge.waypoints)
        ? edge.waypoints.map((p: Point) => ({ x: Number(p.x), y: Number(p.y) }))
        : [];
      const points = [start, ...waypoints, end];
      const [sourceSide] = sideOf(rects.get(edge.source)!, rects.get(edge.target)!);
      const path = options.routing === 'curve' ? curvedPath(points, sourceSide === 'left' || sourceSide === 'right') : points.map((p, index) => `${index === 0 ? 'M' : 'L'} ${p.x} ${p.y}`).join(' ');
      result[edge.id] = { points, path, mid: polylineMid(points), manual: waypoints.length > 0 };
    }
    return result;
  }

  // 手动路点直接正交化
  const manualEdges = valid.filter((e) => Array.isArray(e.waypoints) && e.waypoints.length > 0);
  const autoEdges = valid.filter((e) => !(Array.isArray(e.waypoints) && e.waypoints.length > 0));

  for (const edge of manualEdges) {
    const s = rects.get(edge.source)!;
    const t = rects.get(edge.target)!;
    const { start, end } = edgeAnchors(s, t);
    const [sourceSide, targetSide] = sideOf(s, t);
    const outside = (point: Point, side: string): Point => ({
      x: point.x + (side === 'left' ? -PORT_STUB : side === 'right' ? PORT_STUB : 0),
      y: point.y + (side === 'top' ? -PORT_STUB : side === 'bottom' ? PORT_STUB : 0),
    });
    const points = orthogonalize([
      start,
      outside(start, sourceSide),
      ...edge.waypoints.map((p: any) => ({ x: Number(p.x), y: Number(p.y) })),
      outside(end, targetSide),
      end,
    ], true);
    result[edge.id] = { points, path: roundedPath(points, radius), mid: pickMid(points), manual: true };
  }

  if (autoEdges.length === 0) return result;

  // 先提供可见兜底；超大画布或局部寻路失败时不能让整组连线消失。
  for (const edge of autoEdges) {
    const { start, end } = edgeAnchors(rects.get(edge.source)!, rects.get(edge.target)!);
    const [ss, ts] = sideOf(rects.get(edge.source)!, rects.get(edge.target)!);
    const outside = (p: Point, side: string): Point => ({
      x: p.x + (side === 'left' ? -PORT_STUB : side === 'right' ? PORT_STUB : 0),
      y: p.y + (side === 'top' ? -PORT_STUB : side === 'bottom' ? PORT_STUB : 0),
    });
    const points = orthogonalize([start, outside(start, ss), outside(end, ts), end], true);
    result[edge.id] = { points, path: roundedPath(points, radius), mid: pickMid(points), manual: false, fallback: true };
  }

  const xs = nodes.map((n) => rects.get(n.id)!.x);
  const ys = nodes.map((n) => rects.get(n.id)!.y);
  const minPx = Math.min(...xs) - 320;
  const minPy = Math.min(...ys) - 320;
  const maxPx = Math.max(...xs.map((x, i) => x + rects.get(nodes[i]!.id)!.w)) + 320;
  const maxPy = Math.max(...ys.map((y, i) => y + rects.get(nodes[i]!.id)!.h)) + 320;
  const minX = Math.floor(minPx / GRID);
  const minY = Math.floor(minPy / GRID);
  const maxX = Math.ceil(maxPx / GRID);
  const maxY = Math.ceil(maxPy / GRID);
  const W = maxX - minX + 1;
  const H = maxY - minY + 1;
  if (W <= 0 || H <= 0 || W * H > 4_000_000) return result;

  // 回边（目标在源左侧）从底部端口接入，与其他连线一起避障。
  const isBack = (e: any) => {
    const s = rects.get(e.source)!;
    const t = rects.get(e.target)!;
    return t.x + t.w <= s.x + 1;
  };
  // 回边也参与网格避障；固定下方通道的首尾垂直段会穿过下方节点。
  const routedEdges = autoEdges;

  const blocked = new Uint8Array(W * H);
  for (const n of nodes) {
    const r = rects.get(n.id)!;
    for (let gy = Math.ceil((r.y - PAD) / GRID); gy <= Math.floor((r.y + r.h + PAD) / GRID); gy += 1) {
      for (let gx = Math.ceil((r.x - PAD) / GRID); gx <= Math.floor((r.x + r.w + PAD) / GRID); gx += 1) {
        if (gx < minX || gx > maxX || gy < minY || gy > maxY) continue;
        blocked[(gy - minY) * W + (gx - minX)] = 1;
      }
    }
  }

  // 端口需求统计
  const baseSides = new Map<string, ['left' | 'right' | 'top' | 'bottom', 'left' | 'right' | 'top' | 'bottom']>();
  const demand = new Map<string, number>();
  for (const e of routedEdges) {
    const s = rects.get(e.source)!;
    const t = rects.get(e.target)!;
    const [ss, ts] = isBack(e) ? ['bottom', 'bottom'] as const : sideOf(s, t);
    baseSides.set(e.id, [ss, ts]);
    demand.set(e.source + ss, (demand.get(e.source + ss) ?? 0) + 1);
    demand.set(e.target + ts, (demand.get(e.target + ts) ?? 0) + 1);
  }

  function buildPorts() {
    const index = new Map<string, number>();
    const ports = new Map<string, [Port, Port]>();
    for (const e of routedEdges) {
      const s = rects.get(e.source)!;
      const t = rects.get(e.target)!;
      const [ss, ts] = baseSides.get(e.id)!;
      const make = (rect: Rect, nodeId: string, side: string): Port => {
        const key = nodeId + side;
        const i = index.get(key) ?? 0;
        index.set(key, i + 1);
        const count = demand.get(key) ?? 1;
        const horizontal = side === 'left' || side === 'right';
        const length = horizontal ? rect.h : rect.w;
        const t0 = count <= 1 ? 0.5 : (i + 1) / (count + 1);
        const along = 10 + t0 * Math.max(0, length - 20);
        const point = horizontal
          ? { x: side === 'right' ? rect.x + rect.w : rect.x, y: rect.y + along }
          : { x: rect.x + along, y: side === 'bottom' ? rect.y + rect.h : rect.y };
        const outer = horizontal
          ? { x: point.x + (side === 'right' ? PORT_STUB : -PORT_STUB), y: point.y }
          : { x: point.x, y: point.y + (side === 'bottom' ? PORT_STUB : -PORT_STUB) };
        return { point, outer };
      };
      ports.set(e.id, [make(s, e.source, ss), make(t, e.target, ts)]);
    }
    return ports;
  }

  const snap = (p: Point): Point => ({
    x: Math.round(p.x / GRID) * GRID,
    y: Math.round(p.y / GRID) * GRID,
  });

  function stubTo(port: Port, target: Point): Point[] {
    // 先沿端口法线离开节点，再接入网格；反向使用时保证箭头垂直进入节点边界。
    // 不能直接从锚点向网格补齐坐标，否则会沿节点边缘走线，圆角后箭头朝向也会偏转。
    const horizontal = nearly(port.point.y, port.outer.y);
    const bend = horizontal
      ? { x: target.x, y: port.point.y }
      : { x: port.point.x, y: target.y };
    return [port.point, bend, target];
  }

  const orders: string[][] = [];
  const byLength = [...routedEdges].sort((a, b) => {
    const la = Math.abs(rects.get(a.source)!.x - rects.get(a.target)!.x) + Math.abs(rects.get(a.source)!.y - rects.get(a.target)!.y);
    const lb = Math.abs(rects.get(b.source)!.x - rects.get(b.target)!.x) + Math.abs(rects.get(b.source)!.y - rects.get(b.target)!.y);
    return la - lb;
  });
  orders.push(byLength.map((e) => e.id));
  orders.push([...byLength].reverse().map((e) => e.id));

  let bestScore = Number.POSITIVE_INFINITY;
  let bestCount = -1;
  let best: Record<string, Point[]> | null = null;

  for (const order of orders) {
    const ctx: RouteContext = {
      blocked,
      usage: new Map(),
      orientation: new Uint8Array(W * H),
      w: W,
      h: H,
      minX,
      minY,
      maxX,
      maxY,
    };
    const ports = buildPorts();
    const routed = new Map<string, Point[]>();
    for (const id of order) {
      const edge = routedEdges.find((e) => e.id === id);
      if (!edge) continue;
      const [p, q] = ports.get(edge.id)!;
      const startSnap = snap(p.outer);
      const goalSnap = snap(q.outer);
      const path = routeOne(ctx, startSnap, goalSnap);
      if (!path) {
        continue;
      }
      const startStub = stubTo(p, startSnap);
      const endStub = stubTo(q, goalSnap).reverse();
      const points = simplify([...startStub, ...path.slice(1), ...endStub.slice(1)]);
      routed.set(edge.id, points);
    }
    let total = 0;
    for (const points of routed.values()) total += quality(points);
    if (routed.size > bestCount || (routed.size === bestCount && total < bestScore)) {
      bestCount = routed.size;
      bestScore = total;
      best = Object.fromEntries(routed);
    }
  }

  if (!best) return result;
  for (const [id, points] of Object.entries(best)) {
    result[id] = { points, path: roundedPath(points, radius), mid: pickMid(points), manual: false };
  }
  return result;
}

/** 无折点时平滑连接，横平竖直保持直线；手动骨架作为曲线必经点。 */
export function curvedPath(points: Point[], horizontal?: boolean): string {
  if (!points.length) return '';
  let path = `M ${points[0]!.x} ${points[0]!.y}`;
  for (let i = 1; i < points.length; i += 1) {
    const a = points[i - 1]!, b = points[i]!;
    if (nearly(a.x, b.x) || nearly(a.y, b.y)) {
      path += ` L ${b.x} ${b.y}`;
    } else if ((i === 1 || i === points.length - 1) && horizontal !== undefined ? horizontal : Math.abs(b.x - a.x) >= Math.abs(b.y - a.y)) {
      const middle = (a.x + b.x) / 2;
      path += ` C ${middle} ${a.y} ${middle} ${b.y} ${b.x} ${b.y}`;
    } else {
      const middle = (a.y + b.y) / 2;
      path += ` C ${a.x} ${middle} ${b.x} ${middle} ${b.x} ${b.y}`;
    }
  }
  return path;
}

/** 最近线段对应的路点插入位置，避免总追加到末尾造成折返。 */
export function waypointInsertionIndex(points: Point[], point: Point): number {
  let nearest = 0;
  let distance = Infinity;
  for (let i = 0; i < points.length - 1; i += 1) {
    const a = points[i]!;
    const b = points[i + 1]!;
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const lengthSquared = dx * dx + dy * dy;
    const t = lengthSquared === 0 ? 0 : Math.max(0, Math.min(1, ((point.x - a.x) * dx + (point.y - a.y) * dy) / lengthSquared));
    const candidate = Math.hypot(point.x - a.x - t * dx, point.y - a.y - t * dy);
    if (candidate < distance) {
      distance = candidate;
      nearest = i;
    }
  }
  return nearest;
}

function polylineMid(points: Point[]): Point {
  const lengths = points.slice(1).map((p, index) => Math.hypot(p.x - points[index]!.x, p.y - points[index]!.y));
  let remaining = lengths.reduce((sum, length) => sum + length, 0) / 2;
  for (let i = 0; i < lengths.length; i += 1) {
    const length = lengths[i]!;
    if (remaining <= length) {
      const ratio = length === 0 ? 0 : remaining / length;
      return { x: points[i]!.x + (points[i + 1]!.x - points[i]!.x) * ratio, y: points[i]!.y + (points[i + 1]!.y - points[i]!.y) * ratio };
    }
    remaining -= length;
  }
  return points[points.length - 1]!;
}

/** 单条边的兼容入口（无避障，仅用于预览/兜底） */
export function routeEdge(options: {
  start: Point;
  end: Point;
  obstacles?: Rect[];
  padding?: number;
  waypoints?: Point[];
  radius?: number;
}): RouteResult {
  const { start, end, waypoints, radius = 12 } = options;
  if (waypoints && waypoints.length > 0) {
    const points = orthogonalize([start, ...waypoints, end], true);
    return { points, path: roundedPath(points, radius), mid: pickMid(points), manual: true };
  }
  const points = orthogonalize([start, end]);
  return { points, path: roundedPath(points, radius), mid: pickMid(points), manual: false };
}
