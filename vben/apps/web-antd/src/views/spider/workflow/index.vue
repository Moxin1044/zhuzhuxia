<script setup lang="ts">
import type { Point, RouteResult } from './edge-router';
import type { NodeFieldSchema, NodeSpec } from './constants';
import type { ListCandidate } from './data-shape';

import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { useAccessStore } from '@vben/stores';

import {
  Button,
  Input,
  message,
  Modal,
  Select,
  Tag,
  Textarea,
} from 'ant-design-vue';

import { projectApi, runApi, systemApi, workflowApi } from '#/api/spider';
import { useSpiderFullscreen } from '#/composables/use-spider-fullscreen';

import { CATEGORY_ORDER, NODE_CATALOG, NODE_MAP } from './constants';
import { initialConfig, isConfigObject, parseConfig } from './config-fields';
import ConfigValueEditor from './config-value-editor.vue';
import DataShapeEditor from './data-shape-editor.vue';
import { curvedPath, layoutGraph, nodeRect, routeGraph, waypointInsertionIndex } from './edge-router';
import { beginNodeDrag } from './node-drag';
import type { AlignAction } from './selection-layout';
import { nodesInBox, selectionLayout } from './selection-layout';

defineOptions({ name: 'ProjectWorkflow' });

const route = useRoute();
const router = useRouter();
const accessStore = useAccessStore();
const projectId = route.params.id as string;
const stageRef = ref<HTMLElement>();
const viewportRef = ref<HTMLElement>();
const { isFullscreen, toggle: toggleStageFullscreen } = useSpiderFullscreen();

const NODE_W = 208;
const NODE_H = 88;

/* ------------------------------- 图数据 ------------------------------- */
const graph = reactive<{ edges: any[]; nodes: any[] }>({ edges: [], nodes: [] });
const project = ref<any>(null);
const workflow = ref<any>(null);
const catalog = ref([...NODE_CATALOG]);
const routes = ref<Record<string, RouteResult>>({});
const dirty = ref(false);
const saving = ref(false);
const paletteSearch = ref('');
const showGrid = ref(true);
const consoleOpen = ref(false);
const configMode = ref<'form' | 'json'>('form');
const fieldToAdd = ref<string>();
const originalConfigKeys = ref<string[]>([]);
const debugLoading = ref(false);
const referenceOpen = ref(false);
const referenceTarget = ref<string>();
const referenceSource = ref('input');
const referencePath = ref('url');
const shapeError = ref('');
const inputPreview = ref<unknown>();
const inputLoaded = ref(false);
const inputLoading = ref(false);
const inputSourceError = ref('');
const inputCandidates = ref<ListCandidate[]>([]);
const history = ref<string[]>([]);
const historyIndex = ref(-1);
let historyTimer: ReturnType<typeof setTimeout> | undefined;
let restoringHistory = false;

function graphSnapshot() {
  return JSON.stringify({
    nodes: graph.nodes.map(({ pressing: _pressing, ...node }) => node),
    edges: graph.edges.map((edge) => ({ ...edge, waypoints: edge.waypoints?.length ? edge.waypoints : undefined })),
  });
}

function recordHistory() {
  clearTimeout(historyTimer);
  const snapshot = graphSnapshot();
  if (snapshot === history.value[historyIndex.value]) return;
  history.value = [...history.value.slice(0, historyIndex.value + 1), snapshot].slice(-60);
  historyIndex.value = history.value.length - 1;
}

watch(graph, () => {
  if (restoringHistory || historyIndex.value < 0) return;
  clearTimeout(historyTimer);
  historyTimer = setTimeout(recordHistory, 250);
}, { deep: true, flush: 'sync' });

function travelHistory(direction: -1 | 1) {
  if (jsonError.value || shapeError.value) resetJson();
  recordHistory();
  const index = historyIndex.value + direction;
  const snapshot = history.value[index];
  if (!snapshot) return;
  restoringHistory = true;
  const restored = JSON.parse(snapshot);
  graph.nodes = restored.nodes;
  graph.edges = restored.edges;
  historyIndex.value = index;
  restoringHistory = false;
  const selected = graph.nodes.find((node) => node.id === selectedNodeId.value);
  selectedNodeId.value = '';
  if (selected) openConfig(selected, true);
  if (!graph.edges.some((edge) => edge.id === selectedEdgeId.value)) selectedEdgeId.value = '';
  dirty.value = true;
  computeRoutes();
}

/* ------------------------------- 选择与配置 ------------------------------- */
const selectedNodeId = ref('');
const selectedNodeIds = ref<string[]>([]);
const selectedNodes = computed(() => graph.nodes.filter(node => selectedNodeIds.value.includes(node.id)));
const selectionBox = ref<null | { start: Point; end: Point }>(null);
let cancelBoxSelection: (() => void) | undefined;
watch(() => graph.nodes.map(node => node.id), (ids) => {
  selectedNodeIds.value = selectedNodeIds.value.filter(id => ids.includes(id));
});
const alignmentActions: { value: AlignAction; label: string }[] = [
  { value: 'left', label: '左对齐' }, { value: 'center-x', label: '横向居中' }, { value: 'right', label: '右对齐' },
  { value: 'top', label: '顶对齐' }, { value: 'center-y', label: '纵向居中' }, { value: 'bottom', label: '底对齐' },
  { value: 'distribute-x', label: '横向等距分布' }, { value: 'distribute-y', label: '纵向等距分布' },
];

function alignSelection(action: AlignAction) {
  if (jsonError.value || shapeError.value) return;
  const positions = selectionLayout(selectedNodes.value, action, NODE_W, NODE_H);
  if (!positions.size) return;
  recordHistory();
  for (const node of selectedNodes.value) node.position = positions.get(node.id)!;
  dirty.value = true;
  computeRoutes();
  recordHistory();
}
const selectedEdgeId = ref('');
const formConfig = ref('{}');
const jsonError = ref('');
const debugResult = ref<any>(null);
const debugText = computed(() => debugResult.value ? JSON.stringify(debugResult.value, null, 2) : '');

async function copyDebugResult() {
  try {
    await navigator.clipboard.writeText(debugText.value);
    message.success('已复制完整 JSON 结果');
  } catch {
    message.error('复制失败，请检查浏览器剪贴板权限');
  }
}

/* ------------------------------- 视图 ------------------------------- */
const view = reactive({ scale: 1, x: 60, y: 40 });
const panning = ref(false);
const draggingNode = ref(false);
let panStart = { x: 0, y: 0, vx: 0, vy: 0 };

/* ------------------------------- 连线交互 ------------------------------- */
const linking = ref<null | { source: string; handle: string; start: Point; end: Point; button: number }>(null);
const dragWaypoint = ref<null | { edgeId: string; index: number }>(null);
/** 右键按下：移动超过阈值转为连线，未移动则弹出菜单 */
const rightDrag = ref<null | { node: any; x: number; y: number; moved: boolean }>(null);
/** 画布空白处右键（用于弹出画布菜单） */
const canvasRight = ref<null | { x: number; y: number }>(null);

/* ------------------------------- 右键菜单 ------------------------------- */
const contextMenu = reactive<{
  open: boolean;
  kind: 'canvas' | 'edge' | 'node';
  nodeId: string;
  edgeId: string;
  x: number;
  y: number;
}>({ open: false, kind: 'canvas', nodeId: '', edgeId: '', x: 0, y: 0 });

/* ------------------------------- 运行 ------------------------------- */
const running = ref(false);
const runId = ref('');
const runStatus = ref('');
const logs = ref<{ level: string; message: string; node: string; ts: string }[]>([]);
const nodeStatus = reactive<Record<string, string>>({});
let ws: null | WebSocket = null;

/* ------------------------------- 选择器探针 ------------------------------- */
const selectorOpen = ref(false);
const selectorForm = reactive({
  url: '',
  selector: '',
  kind: 'css',
  attr: 'text',
  result: null as any,
  loading: false,
  targetField: '',
});

const selectedNode = computed(() => graph.nodes.find((n) => n.id === selectedNodeId.value));
const selectedEdge = computed(() => graph.edges.find((e) => e.id === selectedEdgeId.value));
const nodeSpec = computed(() => (selectedNode.value ? specOf(selectedNode.value.type) : null));
const configSchema = computed<Record<string, NodeFieldSchema>>(() => nodeSpec.value?.configSchema ?? {});
const configEntries = computed(() => Object.entries(selectedNode.value?.config ?? {}));
const shapeKind = computed(() => selectedNode.value?.type === 'extract.json' ? 'extract' : selectedNode.value?.type === 'data.store' ? 'store' : undefined);
const visibleConfigEntries = computed(() => configEntries.value.filter(([key]) => !shapeKind.value || !['source', 'fields', 'path', 'format', 'lists', 'filter'].includes(key)));
const availableFields = computed(() => Object.entries(configSchema.value)
  .filter(([key]) => !Object.hasOwn(selectedNode.value?.config ?? {}, key))
  .map(([value, field]) => ({ value, label: `${field.title} · ${value}` })));
const selectorSupported = computed(() => ['extract.list', 'extract.fields'].includes(selectedNode.value?.type));
const incomingNodes = computed(() => {
  const ids = new Set(graph.edges.filter((edge) => edge.target === selectedNodeId.value).map((edge) => edge.source));
  return graph.nodes.filter((node) => ids.has(node.id));
});
const ancestorNodes = computed(() => {
  const visited = new Set([selectedNodeId.value]);
  const pending = [selectedNodeId.value];
  while (pending.length) {
    const target = pending.pop();
    for (const edge of graph.edges.filter((item) => item.target === target)) {
      if (visited.has(edge.source)) continue;
      visited.add(edge.source);
      pending.push(edge.source);
    }
  }
  return graph.nodes.filter((node) => node.id !== selectedNodeId.value && visited.has(node.id));
});
const referenceSources = computed(() => [
  ...(incomingNodes.value.length ? [{ value: 'input', label: '直接上游 · 沿当前连线取值' }] : []),
  ...ancestorNodes.value.map((node) => ({ value: `nodes.${node.id}.output`, label: `节点 · ${node.name || specOf(node.type).label}` })),
  { value: 'vars', label: '流程变量' }, { value: 'params', label: '运行参数' },
]);
const referenceTargets = computed(() => Object.keys({ ...configSchema.value, ...selectedNode.value?.config })
  .map((value) => ({ value, label: `${configSchema.value[value]?.title ?? value} · ${value}` })));
const referenceExpression = computed(() => `{{${referenceSource.value}${referencePath.value.trim() ? `.${referencePath.value.trim()}` : ''}}}`);
const referenceValid = computed(() => !!referenceTarget.value && /^[\p{L}\p{N}_.\[\]-]*$/u.test(referencePath.value.trim()));
const referenceSuggestions = computed(() => {
  if (referenceSource.value === 'vars') {
    const variableKeys = ancestorNodes.value.filter((node) => node.type === 'flow.start')
      .flatMap((node) => Array.isArray(node.config?.vars) ? node.config.vars.map((item: any) => item.key).filter(Boolean) : []);
    return [...new Set(['start_url', 'url', 'json', 'record', 'last_items', ...variableKeys])];
  }
  if (referenceSource.value === 'params') return [];
  const source = referenceSource.value === 'input' ? incomingNodes.value[0] : ancestorNodes.value.find((node) => referenceSource.value === `nodes.${node.id}.output`);
  const paths: Record<string, string[]> = {
    'flow.start': ['url', 'vars'],
    'http.request': ['url', 'json', 'body', 'headers', 'status'],
    'api.request': ['url', 'json', 'data', 'headers', 'status'],
    'extract.list': ['items', 'items[0]', 'count'],
    'extract.json': ['items', 'items[0]', 'value', 'count', ...(Array.isArray(source?.config?.lists) ? source.config.lists.map((rule: any) => `lists.${rule.id}.items`) : [])],
    'extract.fields': Array.isArray(source?.config?.fields) ? source.config.fields.map((field: any) => field.name).filter(Boolean) : [],
    'extract.links': ['links', 'links[0]', 'count'],
    'browser.goto': ['url', 'final_url', 'title'],
  };
  return paths[source?.type ?? ''] ?? [];
});
const inheritsUrl = computed(() => ['http.request', 'api.request', 'browser.goto'].includes(selectedNode.value?.type) && !selectedNode.value?.config?.url);

function applyDataReference() {
  const key = referenceTarget.value;
  const node = selectedNode.value;
  if (!node || !key || !referenceValid.value || !referenceTargets.value.some((item) => item.value === key)) return;
  node.config = { ...node.config, [key]: referenceExpression.value };
  formConfig.value = JSON.stringify(node.config, null, 2);
  dirty.value = true;
  referenceOpen.value = false;
  message.success('已插入上游数据引用，执行时自动取值');
}

function updateShapeConfig(value: Record<string, unknown>) {
  const node = selectedNode.value;
  if (!node) return;
  if (node.config?.source !== value.source) inputLoaded.value = false;
  node.config = value;
  formConfig.value = JSON.stringify(value, null, 2);
  dirty.value = true;
}

async function previewUpstreamInput() {
  const node = selectedNode.value;
  if (!node || inputLoading.value || jsonError.value) return;
  const id = node.id;
  inputLoading.value = true;
  try {
    const response = await systemApi.debugNode({ node, graph: JSON.parse(graphSnapshot()), project_id: projectId, preview_input: true, vars: {} });
    if (selectedNodeId.value !== id) return;
    if (!response.ok) throw new Error(response.error ?? '读取上游结果失败');
    inputPreview.value = response.source;
    inputSourceError.value = response.source_error ?? '';
    inputCandidates.value = response.list_candidates ?? [];
    inputLoaded.value = true;
  } catch (error: any) {
    message.error(error?.message ?? '读取上游结果失败');
  } finally {
    inputLoading.value = false;
  }
}

const categories = computed(() =>
  CATEGORY_ORDER.map((cat) => ({
    name: cat,
    items: catalog.value
      .filter((n) => n.category === cat && `${n.label} ${n.type} ${n.description}`.toLowerCase().includes(paletteSearch.value.trim().toLowerCase()))
      .map((n) => ({
        ...n,
        icon: NODE_MAP[n.type]?.icon ?? '⬢',
        color: NODE_MAP[n.type]?.color ?? n.color,
      })),
  })).filter((c) => c.items.length > 0),
);

const zoomPercent = computed(() => `${Math.round(view.scale * 100)}%`);
const viewportSize = reactive({ width: 900, height: 600 });
let resizeObserver: ResizeObserver | undefined;
const overviewBounds = computed(() => {
  const xs = graph.nodes.map((n) => n.position?.x ?? 0);
  const ys = graph.nodes.map((n) => n.position?.y ?? 0);
  const x = Math.min(0, ...xs) - 80;
  const y = Math.min(0, ...ys) - 80;
  const width = Math.max(600, ...xs.map((v) => v + NODE_W)) - x + 80;
  const height = Math.max(400, ...ys.map((v) => v + NODE_H)) - y + 80;
  return { x, y, width, height };
});
const overviewViewBox = computed(() => {
  const { x, y, width, height } = overviewBounds.value;
  return `${x} ${y} ${width} ${height}`;
});

function navigateOverview(event: MouseEvent) {
  const svg = event.currentTarget as SVGSVGElement;
  const matrix = svg.getScreenCTM();
  if (!matrix) return;
  const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse());
  view.x = viewportSize.width / 2 - point.x * view.scale;
  view.y = viewportSize.height / 2 - point.y * view.scale;
}

function nodePreview(node: any): string {
  const config = node.config ?? {};
  const text = config.url || config.selector || config.expression || config.message || config.path;
  return text ? String(text) : `${Object.keys(config).length} 个配置参数`;
}

const STATUS_TEXT = {
  error: '失败',
  idle: '空闲',
  pending: '等待',
  running: '运行中',
  success: '成功',
} as Record<string, string>;

function specOf(type: string): NodeSpec {
  return (
    catalog.value.find((item) => item.type === type) ?? NODE_MAP[type] ?? {
      type,
      category: '扩展',
      label: type,
      color: '#64748b',
      icon: '⬢',
      outputs: ['success'],
      description: '',
      configSchema: {},
    }
  );
}

function nodeStatusLabel(id: string) {
  const status = nodeStatus[id] ?? 'idle';
  return STATUS_TEXT[status] ?? status;
}

function getOverlayContainer() {
  return stageRef.value ?? document.body;
}

// SVG 的 stroke/fill 是 presentation attribute，浏览器不解析 var()，
// 返回 CSS 变量会让连线整个不画出来，这里直接给色值。
const HANDLE_COLORS = {
  error: '#f87171',
  pending: '#fbbf24',
  running: '#38bdf8',
};

function handleColor(handle: string) {
  if (['error', 'false', 'invalid', 'timeout'].includes(handle)) return HANDLE_COLORS.error;
  if (['has_next', 'loop', 'true'].includes(handle)) return HANDLE_COLORS.pending;
  return HANDLE_COLORS.running;
}

/* ------------------------------- 路由计算 ------------------------------- */
function computeRoutes() {
  routes.value = routeGraph(graph.nodes, graph.edges, {
    routing: 'curve',
    nodeWidth: NODE_W,
    nodeHeight: NODE_H,
    radius: 12,
  });
}

watch(
  () => graph.nodes.map((n) => `${n.id}:${n.position?.x},${n.position?.y}`).join('|'),
  () => {
    if (draggingNode.value) return;
    computeRoutes();
  },
  { immediate: true },
);
watch(
  () => graph.edges.map((e) => `${e.id}:${e.source}>${e.target}:${(e.waypoints ?? []).length}`).join('|'),
  () => computeRoutes(),
);
watch(
  () => graph.edges,
  () => {
    if (draggingNode.value) return;
    computeRoutes();
  },
  { deep: true },
);

/* ------------------------------- 坐标与视图 ------------------------------- */
function toCanvas(event: MouseEvent | PointerEvent): Point {
  const rect = viewportRef.value?.getBoundingClientRect();
  const left = rect?.left ?? 0;
  const top = rect?.top ?? 0;
  return {
    x: (event.clientX - left - view.x) / view.scale,
    y: (event.clientY - top - view.y) / view.scale,
  };
}

function zoomAt(clientX: number, clientY: number, nextScale: number) {
  const rect = viewportRef.value?.getBoundingClientRect();
  const left = rect?.left ?? 0;
  const top = rect?.top ?? 0;
  const scale = Math.min(2, Math.max(0.3, nextScale));
  const px = clientX - left;
  const py = clientY - top;
  view.x = px - ((px - view.x) * scale) / view.scale;
  view.y = py - ((py - view.y) * scale) / view.scale;
  view.scale = scale;
}

function resetView(fit = false) {
  if (fit && graph.nodes.length > 0) {
    const rect = viewportRef.value?.getBoundingClientRect();
    const minX = Math.min(...graph.nodes.map((n) => n.position?.x ?? 0));
    const minY = Math.min(...graph.nodes.map((n) => n.position?.y ?? 0));
    const maxX = Math.max(...graph.nodes.map((n) => (n.position?.x ?? 0) + NODE_W));
    const maxY = Math.max(...graph.nodes.map((n) => (n.position?.y ?? 0) + NODE_H));
    const width = rect?.width ?? 1200;
    const height = rect?.height ?? 700;
    const scale = Math.min(1.2, Math.max(0.35, Math.min(width / (maxX - minX + 160), height / (maxY - minY + 160))));
    view.scale = scale;
    view.x = (width - (maxX - minX) * scale) / 2 - minX * scale;
    view.y = (height - (maxY - minY) * scale) / 2 - minY * scale;
  } else {
    view.scale = 1;
    view.x = 60;
    view.y = 40;
  }
}

function onWheel(event: WheelEvent) {
  if (event.ctrlKey || event.metaKey) {
    event.preventDefault();
    const factor = event.deltaY > 0 ? 0.92 : 1.08;
    zoomAt(event.clientX, event.clientY, view.scale * factor);
    return;
  }
  // 触控板/滚轮：平移画布（支持上下左右）
  event.preventDefault();
  view.x -= event.deltaX;
  view.y -= event.deltaY;
}

/* ------------------------------- 平移与拖拽 ------------------------------- */
function onViewportPointerDown(event: PointerEvent) {
  if (linking.value || draggingNode.value || dragWaypoint.value) return;
  closeContextMenu();
  if (event.button === 0) {
    if (jsonError.value || shapeError.value) return;
    event.preventDefault();
    cancelBoxSelection?.();
    const base = event.ctrlKey || event.metaKey || event.shiftKey ? [...selectedNodeIds.value] : [];
    selectedNodeIds.value = base;
    selectedNodeId.value = '';
    selectedEdgeId.value = '';
    const start = toCanvas(event);
    selectionBox.value = { start, end: start };
    const move = (e: PointerEvent) => {
      if (e.pointerId !== event.pointerId) return;
      if (!(e.buttons & 1)) return finish(e);
      const end = toCanvas(e);
      selectionBox.value = { start, end };
      selectedNodeIds.value = [...new Set([...base, ...nodesInBox(graph.nodes, start, end, NODE_W, NODE_H)])];
    };
    const finish = (e?: PointerEvent) => {
      if (e && e.pointerId !== event.pointerId) return;
      window.removeEventListener('pointermove', move, true);
      window.removeEventListener('pointerup', finish, true);
      window.removeEventListener('pointercancel', finish, true);
      window.removeEventListener('blur', cancel);
      selectionBox.value = null;
      cancelBoxSelection = undefined;
    };
    const cancel = () => finish();
    cancelBoxSelection = cancel;
    window.addEventListener('pointermove', move, true);
    window.addEventListener('pointerup', finish, true);
    window.addEventListener('pointercancel', finish, true);
    window.addEventListener('blur', cancel);
  }
  if (event.button === 2) {
    canvasRight.value = { x: event.clientX, y: event.clientY };
  }
}

/** 中键（或 Alt+左键）平移：放在 window 捕获阶段，避免被节点/连线拦截 */
function onWindowPointerDownCapture(event: PointerEvent) {
  const middle = event.button === 1;
  const altLeft = event.button === 0 && event.altKey;
  if (!middle && !altLeft) return;
  const el = viewportRef.value;
  if (!el) return;
  const rect = el.getBoundingClientRect();
  if (
    event.clientX < rect.left ||
    event.clientX > rect.right ||
    event.clientY < rect.top ||
    event.clientY > rect.bottom
  ) {
    return;
  }
  event.preventDefault();
  event.stopPropagation();
  panning.value = true;
  panStart = { x: event.clientX, y: event.clientY, vx: view.x, vy: view.y };
}

function onViewportPointerMove(event: PointerEvent) {
  if (panning.value) {
    view.x = panStart.vx + (event.clientX - panStart.x);
    view.y = panStart.vy + (event.clientY - panStart.y);
    return;
  }
  if (linking.value) {
    linking.value.end = toCanvas(event);
    return;
  }
  if (dragWaypoint.value) {
    const point = toCanvas(event);
    const edge = graph.edges.find((e) => e.id === dragWaypoint.value!.edgeId);
    if (edge && Array.isArray(edge.waypoints)) {
      edge.waypoints[dragWaypoint.value!.index] = { x: Math.round(point.x), y: Math.round(point.y) };
      dirty.value = true;
      computeRoutes();
    }
  }
}

function onViewportPointerUp(event: PointerEvent) {
  if (panning.value) {
    panning.value = false;
    return;
  }
  if (dragWaypoint.value) {
    dragWaypoint.value = null;
    return;
  }
  const rd = rightDrag.value;
  if (rd) {
    if (!rd.moved && event.button === 2) {
      openContextMenu(event, 'canvas', null);
    }
    rightDrag.value = null;
    if (linking.value?.button === 2) linking.value = null;
    return;
  }
  const cr = canvasRight.value;
  if (cr) {
    if (event.button === 2 && Math.hypot(event.clientX - cr.x, event.clientY - cr.y) < 6) {
      openContextMenu(event, 'canvas', null);
    }
    canvasRight.value = null;
  }
  if (linking.value) {
    linking.value = null;
  }
}

/** 右键按下后移动超过阈值 → 进入连线模式 */
function onWindowPointerMove(event: PointerEvent) {
  if (panning.value) {
    view.x = panStart.vx + (event.clientX - panStart.x);
    view.y = panStart.vy + (event.clientY - panStart.y);
    return;
  }
  const rd = rightDrag.value;
  if (!rd || linking.value) return;
  if (Math.hypot(event.clientX - rd.x, event.clientY - rd.y) <= 6) return;
  rd.moved = true;
  const rect = nodeRect(rd.node, NODE_W, NODE_H);
  linking.value = {
    source: rd.node.id,
    handle: 'success',
    start: { x: rect.x + rect.w, y: rect.y + rect.h / 2 },
    end: toCanvas(event),
    button: 2,
  };
  selectedNodeId.value = rd.node.id;
}

function onWindowPointerUp() {
  if (panning.value) {
    panning.value = false;
  }
  // 拖出画布后松手：清理右键状态（画布内的松开由 viewport 处理）
  if (rightDrag.value) {
    const rd = rightDrag.value;
    rightDrag.value = null;
    if (rd.moved) linking.value = null;
  }
}

/* ------------------------------- 节点拖拽与连线 ------------------------------- */
let cancelNodeGesture: (() => void) | undefined;

function onNodePointerDown(event: PointerEvent, node: any) {
  const target = event.target as HTMLElement;
  if (target.dataset.handle === 'true') {
    event.preventDefault();
    event.stopPropagation();
    startLink(node, target.dataset.output ?? 'success', event, 0);
    return;
  }
  if (event.button === 2) {
    // 右键：先记录，移动超过阈值转为连线；单击则弹出菜单
    event.preventDefault();
    event.stopPropagation();
    if (!openConfig(node)) return;
    rightDrag.value = { node, x: event.clientX, y: event.clientY, moved: false };
    return;
  }
  if (event.button !== 0) return;
  if (event.ctrlKey || event.metaKey || event.shiftKey) {
    event.preventDefault();
    event.stopPropagation();
    if (jsonError.value || shapeError.value) return;
    const selected = selectedNodeIds.value.includes(node.id);
    if (!selected && !openConfig(node, true)) return;
    selectedNodeIds.value = selected
      ? selectedNodeIds.value.filter(id => id !== node.id)
      : [...selectedNodeIds.value, node.id];
    if (selected && selectedNodeId.value === node.id) selectedNodeId.value = '';
    selectedEdgeId.value = '';
    return;
  }
  cancelNodeGesture?.();
  event.preventDefault();
  event.stopPropagation();
  closeContextMenu();
  const preserveGroup = selectedNodeIds.value.includes(node.id);
  if (!openConfig(node, preserveGroup)) return;
  const group = selectedNodes.value.map(item => ({ node: item, x: item.position?.x ?? 0, y: item.position?.y ?? 0 }));
  const origin = { x: node.position?.x ?? 0, y: node.position?.y ?? 0 };

  cancelNodeGesture = beginNodeDrag(event, {
    position: { x: node.position?.x ?? 0, y: node.position?.y ?? 0 },
    toCanvas,
    onStart: () => {
      recordHistory();
      draggingNode.value = true;
      node.pressing = true;
    },
    onMove: (position) => {
      const dx = Math.max(position.x - origin.x, -Math.min(...group.map(item => item.x)));
      const dy = Math.max(position.y - origin.y, -Math.min(...group.map(item => item.y)));
      for (const item of group) item.node.position = { x: item.x + dx, y: item.y + dy };
      dirty.value = true;
    },
    onFinish: (moved) => {
      draggingNode.value = false;
      node.pressing = false;
      cancelNodeGesture = undefined;
      if (moved) { computeRoutes(); recordHistory(); }
    },
  });
}

function startLink(node: any, handle: string, event: PointerEvent, button: number) {
  if (!openConfig(node)) return;
  const rect = nodeRect(node, NODE_W, NODE_H);
  const point = toCanvas(event);
  linking.value = {
    source: node.id,
    handle,
    start: { x: rect.x + rect.w, y: rect.y + rect.h / 2 },
    end: point,
    button,
  };
  selectedNodeId.value = node.id;
}

function onNodePointerUp(event: PointerEvent, node: any) {
  if (panning.value) {
    panning.value = false;
    return;
  }
  const rd = rightDrag.value;
  if (rd) {
    if (!rd.moved) {
      if (event.button === 2) openContextMenu(event, 'node', node);
      rightDrag.value = null;
      if (linking.value?.button === 2) linking.value = null;
      return;
    }
    // 已拖动：继续走连线创建逻辑
    rightDrag.value = null;
  }
  if (!linking.value) return;
  if (linking.value.source === node.id) return;
  const from = linking.value;
  const exists = graph.edges.some(
    (e) => e.source === from.source && e.target === node.id && (e.sourceHandle ?? 'success') === from.handle,
  );
  if (!exists) {
    graph.edges.push({
      id: `e_${Date.now().toString(36)}`,
      source: from.source,
      target: node.id,
      sourceHandle: from.handle,
    });
    dirty.value = true;
    computeRoutes();
    message.success(`已连接 ${from.handle}`);
  }
  linking.value = null;
  event.stopPropagation();
}

function onEdgePointerUp(event: PointerEvent, edge: any) {
  if (event.button === 2) {
    event.preventDefault();
    event.stopPropagation();
    openContextMenu(event, 'edge', edge);
  }
}

/* ------------------------------- 右键菜单 ------------------------------- */
function openContextMenu(event: MouseEvent, kind: 'canvas' | 'edge' | 'node', payload: any) {
  event.preventDefault();
  event.stopPropagation();
  const rect = viewportRef.value?.getBoundingClientRect();
  contextMenu.open = true;
  contextMenu.kind = kind;
  contextMenu.x = event.clientX - (rect?.left ?? 0);
  contextMenu.y = event.clientY - (rect?.top ?? 0);
  if (kind === 'node') contextMenu.nodeId = payload?.id ?? '';
  if (kind === 'edge') contextMenu.edgeId = payload?.id ?? '';
}

function closeContextMenu() {
  contextMenu.open = false;
}

function menuAction(action: string) {
  const nodeId = contextMenu.nodeId;
  const edgeId = contextMenu.edgeId;
  closeContextMenu();
  if (action === 'edit' && nodeId) {
    const node = graph.nodes.find((n) => n.id === nodeId);
    if (node) openConfig(node);
  } else if (action === 'duplicate' && nodeId) {
    const node = graph.nodes.find((n) => n.id === nodeId);
    if (node) {
      graph.nodes.push({
        ...JSON.parse(JSON.stringify(node)),
        id: `n_${Date.now().toString(36)}`,
        position: { x: (node.position?.x ?? 0) + 40, y: (node.position?.y ?? 0) + 60 },
      });
      dirty.value = true;
      computeRoutes();
    }
  } else if (action === 'link' && nodeId) {
    const node = graph.nodes.find((n) => n.id === nodeId);
    if (node) {
      const rect = nodeRect(node, NODE_W, NODE_H);
      linking.value = {
        source: node.id,
        handle: 'success',
        start: { x: rect.x + rect.w, y: rect.y + rect.h / 2 },
        end: { x: rect.x + rect.w + 30, y: rect.y + rect.h / 2 },
        button: 0,
      };
      message.info('移动到目标节点后松开完成连线');
    }
  } else if (action === 'delete-node' && nodeId) {
    graph.nodes = graph.nodes.filter((n) => n.id !== nodeId);
    graph.edges = graph.edges.filter((e) => e.source !== nodeId && e.target !== nodeId);
    selectedNodeId.value = '';
    jsonError.value = '';
    dirty.value = true;
    computeRoutes();
  } else if (action === 'delete-edge' && edgeId) {
    graph.edges = graph.edges.filter((e) => e.id !== edgeId);
    selectedEdgeId.value = '';
    dirty.value = true;
    computeRoutes();
  } else if (action === 'clear-waypoints' && edgeId) {
    const edge = graph.edges.find((e) => e.id === edgeId);
    if (edge) {
      delete edge.waypoints;
      dirty.value = true;
      computeRoutes();
    }
  } else if (action === 'reset-view') {
    resetView(true);
  }
}

/* ------------------------------- 骨架编辑 ------------------------------- */
function onEdgeClick(event: MouseEvent, edge: any) {
  event.stopPropagation();
  if (jsonError.value || shapeError.value) {
    message.warning('请先修正当前节点的 JSON 配置');
    return;
  }
  selectedEdgeId.value = edge.id;
  selectedNodeIds.value = [];
  selectedNodeId.value = '';
}

function onEdgeDblClick(event: MouseEvent, edge: any) {
  event.stopPropagation();
  if (jsonError.value || shapeError.value) return;
  const point = toCanvas(event);
  const edgeWaypoints = Array.isArray(edge.waypoints) ? [...edge.waypoints] : [];
  // 与已有点过近时垂直偏移，保证双击后能看到可拖动的折点
  const tooClose = edgeWaypoints.some((p: any) => Math.hypot(p.x - point.x, p.y - point.y) < 14);
  const index = waypointInsertionIndex(routes.value[edge.id]?.points ?? [], point);
  edgeWaypoints.splice(index, 0, {
    x: Math.round(point.x),
    y: Math.round(point.y + (tooClose ? 24 : 0)),
  });
  edge.waypoints = edgeWaypoints;
  selectedEdgeId.value = edge.id;
  selectedNodeId.value = '';
  dirty.value = true;
  computeRoutes();
  message.info('已添加骨架折点：拖动调整，双击折点删除');
}

function onWaypointDown(event: PointerEvent, edge: any, index: number) {
  event.stopPropagation();
  event.preventDefault();
  dragWaypoint.value = { edgeId: edge.id, index };
}

function removeWaypoint(edge: any, index: number) {
  if (!Array.isArray(edge.waypoints)) return;
  edge.waypoints.splice(index, 1);
  if (edge.waypoints.length === 0) delete edge.waypoints;
  dirty.value = true;
  computeRoutes();
}

function edgeHandles(edge: any): Point[] {
  // 手柄索引必须与持久化路点一致，不能拿自动生成的拐点索引去改写路点。
  return Array.isArray(edge.waypoints) ? edge.waypoints : [];
}

const linkingPath = computed(() => {
  if (!linking.value) return '';
  return curvedPath([linking.value.start, linking.value.end]);
});

/* ------------------------------- 节点库与配置 ------------------------------- */
function addNode(spec: any) {
  if (jsonError.value) {
    message.warning('请先修正当前节点的 JSON 配置');
    return;
  }
  const index = graph.nodes.length;
  graph.nodes.push({
    id: `n_${Date.now().toString(36)}`,
    type: spec.type,
    name: spec.label,
    config: initialConfig(spec.configSchema),
    position: { x: 160 + (index % 4) * 240, y: 120 + Math.floor(index / 4) * 150 },
  });
  dirty.value = true;
  computeRoutes();
  openConfig(graph.nodes[graph.nodes.length - 1]);
}

function openConfig(node: any, preserveSelection = false) {
  if (selectedNodeId.value === node.id) {
    if (!preserveSelection) selectedNodeIds.value = [node.id];
    return true;
  }
  if (jsonError.value || shapeError.value) {
    message.warning('请先修正当前节点的 JSON 配置');
    return false;
  }
  selectedNodeId.value = node.id;
  if (!preserveSelection) selectedNodeIds.value = [node.id];
  selectedEdgeId.value = '';
  formConfig.value = JSON.stringify(node.config ?? {}, null, 2);
  jsonError.value = '';
  debugResult.value = null;
  configMode.value = 'form';
  fieldToAdd.value = undefined;
  originalConfigKeys.value = Object.keys(node.config ?? {});
  shapeError.value = '';
  inputLoaded.value = false;
  inputPreview.value = undefined;
  inputSourceError.value = '';
  inputCandidates.value = [];
  referenceOpen.value = false;
  referenceTarget.value = configSchema.value.url ? 'url' : undefined;
  referenceSource.value = incomingNodes.value.length ? 'input' : 'vars';
  referencePath.value = 'url';
  return true;
}

function updateJson(text: string) {
  formConfig.value = text;
  try {
    const cfg = parseConfig(text, [...Object.keys(configSchema.value), ...originalConfigKeys.value]);
    const node = selectedNode.value;
    if (node) {
      node.config = cfg;
      dirty.value = true;
    }
    jsonError.value = '';
  } catch (error: any) {
    jsonError.value = String(error?.message ?? error);
  }
}

function updateConfigField(key: string, value: unknown) {
  const node = selectedNode.value;
  if (!node || !Object.hasOwn(node.config ?? {}, key)) return;
  node.config = { ...node.config, [key]: value };
  formConfig.value = JSON.stringify(node.config, null, 2);
  dirty.value = true;
}

function removeConfigField(key: string) {
  const node = selectedNode.value;
  if (!node) return;
  node.config = Object.fromEntries(Object.entries(node.config ?? {}).filter(([name]) => name !== key));
  formConfig.value = JSON.stringify(node.config, null, 2);
  dirty.value = true;
}

function addConfigField() {
  const key = fieldToAdd.value;
  const field = key ? configSchema.value[key] : undefined;
  const node = selectedNode.value;
  if (!key || !field || !node || Object.hasOwn(node.config ?? {}, key)) return;
  const defaults = { array: [], boolean: false, number: 0, object: {}, string: '' };
  node.config = { ...node.config, [key]: field.default === undefined ? defaults[field.type] : JSON.parse(JSON.stringify(field.default)) };
  formConfig.value = JSON.stringify(node.config, null, 2);
  fieldToAdd.value = undefined;
  dirty.value = true;
}

function switchConfigMode(mode: 'form' | 'json') {
  if (shapeError.value) {
    message.warning('请先修正保存格式的 JSON 模板');
    return;
  }
  if (jsonError.value && mode === 'form') {
    message.warning('请先修正 JSON，或点击还原');
    return;
  }
  formConfig.value = JSON.stringify(selectedNode.value?.config ?? {}, null, 2);
  configMode.value = mode;
}

function resetJson() {
  formConfig.value = JSON.stringify(selectedNode.value?.config ?? {}, null, 2);
  jsonError.value = '';
  shapeError.value = '';
}

function clearSelection() {
  if (jsonError.value || shapeError.value) {
    message.warning('请先修正 JSON，或点击还原');
    return;
  }
  selectedNodeId.value = '';
  selectedNodeIds.value = [];
  selectedEdgeId.value = '';
}

function removeSelected() {
  shapeError.value = '';
  if (selectedNodeIds.value.length || selectedNodeId.value) {
    recordHistory();
    const ids = new Set(selectedNodeIds.value.length ? selectedNodeIds.value : [selectedNodeId.value]);
    graph.nodes = graph.nodes.filter((n) => !ids.has(n.id));
    graph.edges = graph.edges.filter((e) => !ids.has(e.source) && !ids.has(e.target));
    selectedNodeIds.value = [];
    selectedNodeId.value = '';
    jsonError.value = '';
    dirty.value = true;
    computeRoutes();
  } else if (selectedEdgeId.value) {
    graph.edges = graph.edges.filter((e) => e.id !== selectedEdgeId.value);
    selectedEdgeId.value = '';
    dirty.value = true;
    computeRoutes();
  }
}

function exportWorkflow() {
  const stamp = new Date().toISOString().slice(0, 10);
  const payload = {
    name: workflow.value?.name ?? `${project.value?.name ?? '工作流'} 工作流`,
    project: project.value?.name ?? '',
    version: workflow.value?.version ?? 1,
    exported_at: new Date().toISOString(),
    graph: {
      nodes: graph.nodes.map((n: any) => ({ ...n, config: { ...n.config } })),
      edges: graph.edges.map((e: any) => ({ ...e })),
    },
  };
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `${(project.value?.name || 'workflow').replace(/[\\/:*?"<>|]/g, '_')}-${stamp}.json`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function importWorkflow() {
  const input = document.createElement('input');
  input.type = 'file';
  input.accept = 'application/json,.json';
  input.onchange = async () => {
    const file = input.files?.[0];
    if (!file) return;
    try {
      const raw = JSON.parse(await file.text());
      const payload = raw?.graph ?? raw;
      const nodes = Array.isArray(payload?.nodes) ? payload.nodes : [];
      const edges = Array.isArray(payload?.edges) ? payload.edges : [];
      if (nodes.length === 0) throw new Error('文件里没有 nodes');
      const bad = nodes.find((n: any) => !n?.id || !n?.type);
      if (bad) throw new Error('节点缺少 id 或 type');

      if (!window.confirm(`将用「${file.name}」替换当前画布（${nodes.length} 个节点、${edges.length} 条连线），确定？`)) return;
      graph.nodes = nodes.map((n: any) => ({ ...n, config: isConfigObject(n.config) ? n.config : {} }));
      graph.edges = edges.map((e: any) => ({ ...e }));
      selectedNodeId.value = '';
      selectedEdgeId.value = '';
      dirty.value = true;
      nextTick(() => {
        computeRoutes();
        resetView(true);
      });
    } catch (err: any) {
      window.alert(`导入失败：${err?.message ?? err}`);
    }
  };
  input.click();
}

function autoLayout() {
  layoutGraph(graph.nodes, graph.edges, {
    nodeWidth: NODE_W,
    nodeHeight: NODE_H,
    originX: 80,
    originY: 100,
  });
  dirty.value = true;
  computeRoutes();
  nextTick(() => resetView(true));
}

/* ------------------------------- 保存与运行 ------------------------------- */
async function load() {
  try {
    project.value = await projectApi.get(projectId);
    const wf = await workflowApi.get(projectId);
    workflow.value = wf;
    graph.nodes = (wf.graph?.nodes ?? []).map((n: any) => ({ ...n, config: isConfigObject(n.config) ? n.config : {} }));
    graph.edges = (wf.graph?.edges ?? []).map((e: any) => {
      const edge = { ...e };
      if (Array.isArray(edge.waypoints)) {
        const cleaned = edge.waypoints.filter((p: any, i: number) => {
          const prev = i === 0 ? null : edge.waypoints[i - 1];
          return !prev || Math.hypot(p.x - prev.x, p.y - prev.y) >= 8;
        });
        if (cleaned.length > 0) edge.waypoints = cleaned;
        else delete edge.waypoints;
      }
      return edge;
    });
    computeRoutes();
    nextTick(() => resetView(true));
    recordHistory();
    try {
      const remote = await workflowApi.nodeCatalog();
      if (Array.isArray(remote) && remote.length > 0) {
        catalog.value = remote.map((r: any) => ({
          ...r,
          label: r.label ?? r.type,
          category: r.category ?? '扩展',
          color: r.color ?? '#6366f1',
          icon: NODE_MAP[r.type]?.icon ?? '⬢',
          outputs: r.outputs ?? ['success'],
          configSchema: { ...NODE_MAP[r.type]?.configSchema, ...r.configSchema },
        }));
      }
    } catch {
      /* 使用内置目录 */
    }
  } catch (error: any) {
    message.error(error?.message ?? '加载工作流失败');
  }
}

async function save(showMessage = true) {
  if (jsonError.value || shapeError.value) {
    message.error('当前节点 JSON 配置无效，请修正后保存');
    return false;
  }
  if (saving.value) return false;
  saving.value = true;
  try {
    const snapshot = graphSnapshot();
    workflow.value = await workflowApi.save(projectId, {
      name: workflow.value?.name ?? 'workflow',
      graph: JSON.parse(snapshot),
    });
    dirty.value = graphSnapshot() !== snapshot;
    if (showMessage) message.success(`已保存 v${workflow.value.version}`);
    return true;
  } catch (error: any) {
    const detail = error?.response?.data?.detail;
    message.error(detail?.errors?.join('；') ?? error?.message ?? '保存失败');
    return false;
  } finally {
    saving.value = false;
  }
}

function connectRunWs(id: string) {
  const token = accessStore.accessToken ?? '';
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  ws?.close();
  ws = new WebSocket(`${proto}://${location.host}/ws/runs/${id}?token=${token}`);
  ws.onmessage = (event) => {
    const data = JSON.parse(event.data);
    if (data.type === 'events') {
      (data.items ?? []).forEach((item: any) => {
        logs.value.push({
          level: item.level,
          message: item.message,
          node: item.nodeId,
          ts: item.createdAt ?? '',
        });
      });
      if (logs.value.length > 400) logs.value = logs.value.slice(-400);
    }
    if (data.type === 'heartbeat' || data.type === 'finished') {
      runStatus.value = data.status ?? runStatus.value;
      Object.entries(data.nodeStatus ?? {}).forEach(([k, v]) => (nodeStatus[k] = String(v)));
    }
    if (data.type === 'finished') {
      runStatus.value = data.status;
    }
  };
}

const runParamsOpen = ref(false);
const runParamsText = ref('');

function openRunParams() {
  runParamsText.value = '';
  runParamsOpen.value = true;
}

async function submitRunParams() {
  let params: any = undefined;
  const text = runParamsText.value.trim();
  if (text) {
    try {
      params = JSON.parse(text);
    } catch {
      message.error('参数不是合法 JSON');
      return;
    }
  }
  runParamsOpen.value = false;
  await runNow(params);
}

async function runNow(params?: any) {
  if (jsonError.value || shapeError.value) {
    message.error('当前节点 JSON 配置无效，请修正后运行');
    return;
  }
  if (running.value || saving.value) return;
  running.value = true;
  try {
    if (dirty.value || !workflow.value?.id) {
      const ok = await save(false);
      if (!ok) return;
    }
    const run = await runApi.create(projectId, { priority: 3, params });
    logs.value = [];
    Object.keys(nodeStatus).forEach((k) => delete nodeStatus[k]);
    runId.value = run.id;
    runStatus.value = run.status;
    connectRunWs(run.id);
    message.success('任务已提交，Worker 将按优先级调度');
  } catch (error: any) {
    const detail = error?.response?.data?.detail;
    message.error(detail?.errors?.join('；') ?? detail?.message ?? (typeof detail === 'string' ? detail : error?.message) ?? '提交失败');
  } finally {
    running.value = false;
  }
}

async function cancelRun() {
  if (!runId.value) return;
  await runApi.cancel(runId.value);
  message.warning('已请求取消，Worker 将在当前节点后停止并清理浏览器上下文');
}

async function debugNode(node: any) {
  if (!node || jsonError.value || shapeError.value || debugLoading.value) return;
  debugLoading.value = true;
  try {
    const res = await systemApi.debugNode({ node, graph: JSON.parse(graphSnapshot()), project_id: projectId, vars: {} });
    debugResult.value = res;
    if (!res.ok) message.error(res.error ?? '试运行失败');
  } catch (error: any) {
    message.error(error?.message ?? '试运行失败');
  } finally {
    debugLoading.value = false;
  }
}

async function probe() {
  selectorForm.loading = true;
  try {
    selectorForm.result = await systemApi.probe({
      url: selectorForm.url,
      selector: selectorForm.selector,
      kind: selectorForm.kind as any,
      attr: selectorForm.attr,
      all_matches: true,
    });
    if (!selectorForm.result.matchCount) message.warning('没有匹配到元素，换个选择器试试');
  } catch (error: any) {
    message.error(error?.response?.data?.detail ?? '探测失败');
  } finally {
    selectorForm.loading = false;
  }
}

function applySelectorToField() {
  const node = selectedNode.value;
  if (!node || !selectorSupported.value || jsonError.value) return;
  const fields = node.config.fields ?? [];
  fields.push({
    name: selectorForm.targetField || `field_${fields.length + 1}`,
    selector: selectorForm.selector,
    kind: selectorForm.kind,
    attr: selectorForm.attr,
  });
  node.config.fields = fields;
  formConfig.value = JSON.stringify(node.config, null, 2);
  dirty.value = true;
  selectorOpen.value = false;
  message.success('已写入字段配置');
}

/* ------------------------------- 键盘 ------------------------------- */
function onKey(e: KeyboardEvent) {
  const target = e.target as HTMLElement;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
    e.preventDefault();
    save();
    return;
  }
  if (target?.closest?.('input, textarea, select, [contenteditable="true"], .ant-select, .ant-modal')) return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'a') {
    if (jsonError.value || shapeError.value) return;
    e.preventDefault();
    selectedNodeIds.value = graph.nodes.map(node => node.id);
    selectedNodeId.value = '';
    selectedEdgeId.value = '';
  }
  if (e.key === 'Delete' || e.key === 'Backspace') {
    removeSelected();
  }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') {
    e.preventDefault();
    travelHistory(e.shiftKey ? 1 : -1);
  }
  if (e.key === 'Escape') {
    cancelBoxSelection?.();
    clearSelection();
    cancelNodeGesture?.();
    linking.value = null;
    closeContextMenu();
  }
}

onMounted(() => {
  load();
  resizeObserver = new ResizeObserver(([entry]) => {
    if (!entry) return;
    viewportSize.width = entry.contentRect.width;
    viewportSize.height = entry.contentRect.height;
  });
  if (viewportRef.value) resizeObserver.observe(viewportRef.value);
  window.addEventListener('keydown', onKey);
  window.addEventListener('pointerdown', onWindowPointerDownCapture, true);
  window.addEventListener('pointermove', onWindowPointerMove);
  window.addEventListener('pointerup', onWindowPointerUp);
});

onBeforeUnmount(() => {
  cancelBoxSelection?.();
  cancelNodeGesture?.();
  clearTimeout(historyTimer);
  resizeObserver?.disconnect();
  ws?.close();
  window.removeEventListener('keydown', onKey);
  window.removeEventListener('pointerdown', onWindowPointerDownCapture, true);
  window.removeEventListener('pointermove', onWindowPointerMove);
  window.removeEventListener('pointerup', onWindowPointerUp);
});
</script>

<template>
  <div ref="stageRef" class="wf spider-page">
    <aside class="palette">
      <div class="palette-head">
        <div class="palette-title"><span class="panel-symbol">◈</span> 工作流组件 <span class="panel-count">{{ catalog.length }}</span></div>
        <p class="panel-subtitle">组合节点，构建你的采集流程</p>
        <Input v-model:value="paletteSearch" size="small" placeholder="搜索名称、功能或类型" allow-clear />
      </div>
      <div class="palette-body">
        <div v-for="cat in categories" :key="cat.name" class="palette-cat">
          <div class="cat-title">{{ cat.name }}<span>{{ cat.items.length }}</span></div>
          <button
            v-for="item in cat.items"
            :key="item.type"
            class="palette-item"
            type="button"
            :style="{ borderLeftColor: item.color }"
            @click="addNode(item)"
          >
            <span class="palette-icon" :style="{ color: item.color }">{{ item.icon }}</span>
            <div class="palette-copy">
              <div class="palette-label">{{ item.label }}</div>
               <div class="palette-desc">{{ item.description }}</div>
            </div>
            <span class="palette-add">＋</span>
          </button>
        </div>
        <div v-if="categories.length === 0" class="palette-empty">没有匹配的节点</div>
      </div>
      <div class="palette-footer"><span class="live-indicator"></span> 点击组件添加到画布</div>
    </aside>

    <main class="stage">
      <header class="stage-head">
        <div class="stage-title">
          <button class="back" @click="router.push('/spider/projects')">←</button>
          <div>
            <div class="pname">{{ project?.name ?? '加载中' }}</div>
            <div class="pmeta">
              <span class="version-badge">工作流 / v{{ workflow?.version ?? 1 }}</span>
              <span>{{ graph.nodes.length }} 节点</span>
              <span>{{ graph.edges.length }} 连线</span>
              <span class="save-indicator" :class="{ unsaved: dirty }">{{ dirty ? '有未保存更改' : '已同步' }}</span>
              <Tag v-if="runStatus" :color="runStatus === 'failed' ? 'red' : runStatus === 'completed' ? 'green' : 'blue'">
                {{ runStatus }}
              </Tag>
            </div>
          </div>
        </div>
        <div class="stage-actions">
          <Button size="small" :loading="saving" @click="save()">保存</Button>
          <Button size="small" type="primary" :loading="running" @click="openRunParams">▶ 运行</Button>
          <Button v-if="runStatus === 'running'" size="small" danger @click="cancelRun">取消</Button>
          <Button size="small" @click="toggleStageFullscreen(stageRef)">
            {{ isFullscreen ? '退出全屏' : '全屏编排' }}
          </Button>
        </div>
      </header>

      <div class="canvas-toolbar">
        <span v-if="Object.values(routes).some((route) => route.fallback)" role="status" title="虚线未能完成自动避障，请移动节点或添加折点">部分连线需调整（虚线）</span>
        <div class="toolbar-group"><button aria-label="撤销" title="撤销 Ctrl+Z" :disabled="historyIndex <= 0" @click="travelHistory(-1)">↶</button><button aria-label="重做" title="重做 Ctrl+Shift+Z" :disabled="historyIndex >= history.length - 1" @click="travelHistory(1)">↷</button><i></i><button @click="autoLayout">▥ 自动布局</button><button @click="computeRoutes">⌁ 整理连线</button><button @click="exportWorkflow">⤓ 导出</button><button @click="importWorkflow">⤒ 导入</button><i></i><button :class="{ active: showGrid }" :aria-pressed="showGrid" @click="showGrid = !showGrid">⊞ 网格</button></div>
        <div class="toolbar-group"><span class="selection-summary">{{ selectedNodeIds.length > 1 ? `已选择 ${selectedNodeIds.length} 个节点` : selectedNode ? `已选择 · ${selectedNode.name || nodeSpec?.label}` : selectedEdge ? '已选择 · 连线' : '自由编排' }}</span><button :class="{ active: consoleOpen }" :aria-expanded="consoleOpen" @click="consoleOpen = !consoleOpen">运行日志 {{ logs.length ? `· ${logs.length}` : '' }}</button></div>
        <div class="toolbar-group alignment-toolbar" aria-label="节点对齐与分布">
          <span>对齐 / 分布</span>
          <button v-for="action in alignmentActions" :key="action.value"
            :disabled="selectedNodes.length < (action.value.startsWith('distribute') ? 3 : 2) || !!jsonError || !!shapeError"
            :title="action.value.startsWith('distribute') ? '至少选择三个节点，均分节点间距' : '至少选择两个节点，以选区边界对齐'"
            @click="alignSelection(action.value)">{{ action.label }}</button>
          <button :disabled="!selectedNodeIds.length" @click="clearSelection">取消选择</button>
        </div>
      </div>

      <div
        ref="viewportRef"
        class="stage-canvas"
        :class="{ 'no-grid': !showGrid, 'is-panning': panning }"
        @wheel.prevent="onWheel"
        @pointerdown="onViewportPointerDown"
        @pointermove="onViewportPointerMove"
        @pointerup="onViewportPointerUp"
        @pointerleave="onViewportPointerUp"
        @contextmenu.prevent
      >
        <div class="canvas-transform" :style="{ transform: `translate(${view.x}px, ${view.y}px) scale(${view.scale})` }">
          <svg class="edges" width="2400" height="1600">
            <defs>
              <marker v-for="edge in graph.edges" :id="`arrow-${projectId}-${edge.id}`" :key="edge.id" markerUnits="userSpaceOnUse" markerHeight="10" markerWidth="10" viewBox="0 0 9 9" orient="auto" refX="9" refY="4.5">
                <path d="M0,0 L9,4.5 L0,9 z" :fill="handleColor(edge.sourceHandle ?? 'success')"></path>
              </marker>
              <filter id="glow" x="-30%" y="-30%" width="160%" height="160%">
                <feGaussianBlur stdDeviation="2.4" result="blur" />
                <feMerge>
                  <feMergeNode in="blur" />
                  <feMergeNode in="SourceGraphic" />
                </feMerge>
              </filter>
            </defs>

            <g v-for="edge in graph.edges" :key="edge.id">
              <path
                :d="routes[edge.id]?.path ?? ''"
                fill="none"
                :stroke="handleColor(edge.sourceHandle ?? 'success')"
                :style="{ color: handleColor(edge.sourceHandle ?? 'success') }"
                :stroke-width="selectedEdgeId === edge.id ? 3 : 2"
                :stroke-dasharray="runStatus === 'running' || routes[edge.id]?.fallback ? '7 5' : undefined"
                class="edge-line"
                :class="{ selected: selectedEdgeId === edge.id, flowing: runStatus === 'running' }"
                :marker-end="`url(#arrow-${projectId}-${edge.id})`"
                @pointerdown.stop="onEdgeClick($event, edge)"
                @click.stop="onEdgeClick($event, edge)"
                @pointerup.stop="onEdgePointerUp($event, edge)"
                @dblclick.stop="onEdgeDblClick($event, edge)"
                @contextmenu.prevent.stop
              />
              <text
                v-if="edge.sourceHandle && edge.sourceHandle !== 'success'"
                :x="routes[edge.id]?.mid.x ?? 0"
                :y="(routes[edge.id]?.mid.y ?? 0) - 8"
                class="edge-label"
                :fill="handleColor(edge.sourceHandle)"
              >
                {{ edge.sourceHandle }}
              </text>

              <template v-if="selectedEdgeId === edge.id">
                <circle
                  v-for="(point, index) in edgeHandles(edge)"
                  :key="`wp-${edge.id}-${index}`"
                  :cx="point.x"
                  :cy="point.y"
                  r="6"
                  class="waypoint"
                  @pointerdown.stop="onWaypointDown($event, edge, index)"
                  @dblclick.stop="removeWaypoint(edge, index)"
                />
              </template>
            </g>

            <path
              v-if="linking"
              :d="linkingPath"
              class="linking-preview"
              fill="none"
              stroke-width="2"
              stroke-dasharray="6 5"
            />
          </svg>

          <div
            v-for="node in graph.nodes"
            :key="node.id"
            class="node"
            :class="[nodeStatus[node.id] ?? '', { selected: selectedNodeIds.includes(node.id), pressing: node.pressing }]"
            :style="{
              left: `${node.position?.x ?? 0}px`,
              top: `${node.position?.y ?? 0}px`,
               width: `${NODE_W}px`,
               height: `${NODE_H}px`,
               '--node-accent': specOf(node.type).color,
             }"
             role="button"
             tabindex="0"
             :aria-label="`编辑 ${node.name || specOf(node.type).label}`"
              :aria-pressed="selectedNodeIds.includes(node.id)"
              title="单击编辑 · 左键拖动 · Ctrl/⌘/Shift 点选多选"
             @keydown.enter.stop="openConfig(node)"
             @keydown.space.prevent.stop="openConfig(node)"
            @pointerdown="onNodePointerDown($event, node)"
            @pointerup.stop="onNodePointerUp($event, node)"
            @dblclick.stop="openConfig(node)"
            @contextmenu.prevent.stop
          >
            <div class="node-head">
              <span class="node-icon" :style="{ background: `${specOf(node.type).color}22`, color: specOf(node.type).color }">
                {{ specOf(node.type).icon }}
              </span>
              <span class="node-name">{{ node.name || specOf(node.type).label }}</span>
              <span v-if="nodeStatus[node.id]" class="node-dot" :class="nodeStatus[node.id]"></span>
            </div>
             <div class="node-type">{{ node.type }} <span>{{ nodeStatus[node.id] ? nodeStatusLabel(node.id) : specOf(node.type).category }}</span></div>
             <div class="node-preview" :title="nodePreview(node)">{{ nodePreview(node) }}</div>
            <div class="node-out">
              <span
                v-for="out in specOf(node.type).outputs"
                :key="out"
                class="handle"
                :data-handle="true"
                :data-output="out"
                :style="{ background: handleColor(out) }"
                :title="`按住拖出 ${out} 分支`"
              ></span>
            </div>
          </div>
        </div>

        <div v-if="selectionBox" class="selection-box" :style="{ left: `${view.x + Math.min(selectionBox.start.x, selectionBox.end.x) * view.scale}px`, top: `${view.y + Math.min(selectionBox.start.y, selectionBox.end.y) * view.scale}px`, width: `${Math.abs(selectionBox.end.x - selectionBox.start.x) * view.scale}px`, height: `${Math.abs(selectionBox.end.y - selectionBox.start.y) * view.scale}px` }"></div>
        <div v-if="!graph.nodes.length" class="canvas-empty"><div class="empty-glyph">⌘</div><h3>从一个节点开始</h3><p>点击左侧组件创建工作流，连接节点定义执行路径</p><span>选择卡片后，在右侧直接编辑参数</span></div>
        <div class="canvas-caption"><span class="live-indicator"></span> {{ project?.name ?? '工作流' }}<span>编排工作区</span></div>
        <div class="canvas-zoom" @pointerdown.stop>
          <button aria-label="缩小" @click="zoomAt((viewportRef?.getBoundingClientRect().left ?? 0) + viewportSize.width / 2, (viewportRef?.getBoundingClientRect().top ?? 0) + viewportSize.height / 2, view.scale - 0.1)">−</button>
          <span>{{ zoomPercent }}</span>
          <button aria-label="放大" @click="zoomAt((viewportRef?.getBoundingClientRect().left ?? 0) + viewportSize.width / 2, (viewportRef?.getBoundingClientRect().top ?? 0) + viewportSize.height / 2, view.scale + 0.1)">＋</button><i></i>
          <button @click="resetView(true)">适应</button><button @click="resetView()">1:1</button>
        </div>
        <div v-if="graph.nodes.length" class="minimap" @pointerdown.stop>
          <div class="minimap-title">全局导航 <span>点击定位</span></div>
          <svg :viewBox="overviewViewBox" aria-label="工作流缩略导航" @click.stop="navigateOverview">
            <rect v-for="node in graph.nodes" :key="node.id" :x="node.position?.x ?? 0" :y="node.position?.y ?? 0" :width="NODE_W" :height="NODE_H" rx="10" :fill="specOf(node.type).color" :opacity="selectedNodeId === node.id ? 1 : 0.45" />
            <rect :x="-view.x / view.scale" :y="-view.y / view.scale" :width="viewportSize.width / view.scale" :height="viewportSize.height / view.scale" class="minimap-viewport" />
          </svg>
        </div>

        <div
          v-if="contextMenu.open"
          class="context-menu"
          :style="{ left: `${contextMenu.x}px`, top: `${contextMenu.y}px` }"
          @pointerdown.stop
        >
          <template v-if="contextMenu.kind === 'node'">
            <button @click="menuAction('edit')">编辑节点配置</button>
            <button @click="menuAction('link')">从这里连线</button>
            <button @click="menuAction('duplicate')">复制节点</button>
            <button class="danger" @click="menuAction('delete-node')">删除节点</button>
          </template>
          <template v-else-if="contextMenu.kind === 'edge'">
            <button @click="menuAction('clear-waypoints')">清除骨架折点</button>
            <button class="danger" @click="menuAction('delete-edge')">删除连线</button>
          </template>
          <template v-else>
            <button @click="menuAction('reset-view')">适应画布</button>
          </template>
        </div>
      </div>

      <footer v-if="consoleOpen" class="console">
        <div class="console-head">
          <span>运行日志</span>
          <span class="console-run">{{ runId ? `run ${runId.slice(0, 8)}` : '尚未运行' }}</span>
        </div>
        <div class="console-body">
          <div v-for="(log, index) in logs.slice(-60)" :key="index" class="log-line" :class="log.level">
            <span class="log-ts">{{ log.ts?.slice(11, 19) }}</span>
            <span class="log-node">{{ log.node }}</span>
            <span class="log-msg">{{ log.message }}</span>
          </div>
          <div v-if="logs.length === 0" class="log-empty">点击「运行」后，节点执行日志会实时出现在这里</div>
        </div>
      </footer>
      <div class="workspace-status"><span><b></b> {{ linking ? '请选择目标节点' : jsonError ? '配置待修正' : '就绪' }}</span><span>空白处框选 · Ctrl/⌘ 点选多选 · 拖动选区节点整组移动 · 中键平移</span></div>
    </main>

    <aside class="inspector">
      <div class="inspector-heading"><span>属性面板</span><button v-if="selectedNode || selectedEdge" aria-label="清除选择" @click="clearSelection">×</button><span v-else class="panel-count">配置</span></div>
      <template v-if="selectedNode">
        <div class="inspector-identity"><span class="inspector-icon" :style="{ color: nodeSpec?.color, background: `${nodeSpec?.color}16` }">{{ nodeSpec?.icon }}</span><div><strong>{{ nodeSpec?.label }}</strong><code>{{ selectedNode.type }}</code></div><span class="identity-status">{{ nodeStatus[selectedNode.id] ? nodeStatusLabel(selectedNode.id) : '待运行' }}</span></div>
        <p class="inspector-description">{{ nodeSpec?.description }}</p>
        <div class="inspector-scroll">
          <div class="field node-name-field"><label for="node-display-name">节点名称</label><Input id="node-display-name" v-model:value="selectedNode.name" @input="dirty = true" /></div>
          <div class="upstream-panel">
            <div class="upstream-heading"><span>⌁ 上游数据</span><button :disabled="!!jsonError || !referenceTargets.length" :aria-expanded="referenceOpen" @click="referenceOpen = !referenceOpen">{{ referenceOpen ? '收起' : '引用数据' }}</button></div>
            <p>{{ incomingNodes.length ? incomingNodes.map(node => node.name || specOf(node.type).label).join(' / ') : '当前是入口节点，可引用流程变量或运行参数' }}</p>
            <div v-if="inheritsUrl" class="inherit-url">URL 未填写，将沿用已连接上游提供的地址</div>
            <div v-if="referenceOpen" class="reference-form">
              <label>写入当前参数</label><Select v-model:value="referenceTarget" :options="referenceTargets" :get-popup-container="getOverlayContainer" placeholder="选择要复用数据的参数" aria-label="引用目标参数" />
              <label>数据来源</label><Select v-model:value="referenceSource" :options="referenceSources" :get-popup-container="getOverlayContainer" aria-label="上游数据来源" />
              <label>字段路径 <small>留空引用整个输出</small></label><Input v-model:value="referencePath" aria-label="上游字段路径" placeholder="例如 url / json.data.token / items[0].link" />
              <div v-if="referenceSuggestions.length" class="reference-suggestions"><button v-for="path in referenceSuggestions" :key="path" @click="referencePath = path">{{ path }}</button></div>
              <code>{{ referenceExpression }}</code><small>完整引用保留对象、数组、数字类型；手动配置优先。</small>
              <Button size="small" type="primary" :disabled="!referenceValid" @click="applyDataReference">插入引用</Button>
            </div>
          </div>
          <div class="config-section-head"><span>执行参数 <b>{{ configEntries.length }}</b></span><div class="config-tabs"><button :class="{ active: configMode === 'form' }" @click="switchConfigMode('form')">表单</button><button :class="{ active: configMode === 'json' }" @click="switchConfigMode('json')">JSON</button></div></div>
          <template v-if="configMode === 'form'">
            <DataShapeEditor v-if="shapeKind" :key="selectedNode.id" :kind="shapeKind" :config="selectedNode.config" :preview="inputPreview" :loaded="inputLoaded" :loading="inputLoading" :source-error="inputSourceError" :candidates="inputCandidates" @update="updateShapeConfig" @preview="previewUpstreamInput" @error="shapeError = $event" />
            <div v-for="[key, value] in visibleConfigEntries" :key="`${selectedNode.id}:${key}`" class="config-field">
              <div class="config-field-heading"><label>{{ configSchema[key]?.title ?? key }}</label><button :aria-label="`移除参数 ${key}`" title="移除此参数" @click="removeConfigField(key)">×</button></div>
              <code class="field-key">{{ key }}</code>
              <ConfigValueEditor :model-value="value" :schema="configSchema[key]" :path="key" @update:model-value="updateConfigField(key, $event)" />
            </div>
            <div v-if="!configEntries.length && !shapeKind" class="config-empty"><span>{ }</span><p>当前没有配置参数</p><small>{{ availableFields.length ? '按需添加此节点支持的参数' : '该节点无需额外配置' }}</small></div>
            <div v-if="availableFields.length" class="add-config-field"><Select v-model:value="fieldToAdd" :options="availableFields" :get-popup-container="getOverlayContainer" placeholder="添加节点参数…" show-search option-filter-prop="label" allow-clear /><Button :disabled="!fieldToAdd" @click="addConfigField">＋</Button></div>
          </template>
          <div v-else class="json-editor">
            <div class="json-editor-head"><span>config.json</span><button @click="resetJson">还原 / 格式化</button></div>
            <Input.TextArea :value="formConfig" :rows="18" class="mono" spellcheck="false" aria-label="节点配置 JSON" @update:value="updateJson" />
            <div v-if="jsonError" role="alert" class="json-error">{{ jsonError }}</div>
            <div v-else class="json-valid">✓ JSON 有效，修改已应用</div>
          </div>
          <div v-if="debugResult" class="debug-result"><div class="debug-title">试运行结果 <button @click="copyDebugResult">复制完整 JSON</button><button @click="debugResult = null">×</button></div><div v-if="debugResult.upstream_nodes?.length" class="debug-input-note">已执行 {{ debugResult.upstream_nodes.length }} 个上游节点<code v-if="debugResult.input?.url">继承地址：{{ debugResult.input.url }}</code></div><pre>{{ debugText.slice(0, 16000) }}</pre><div v-if="debugText.length > 16000" class="debug-truncated">此处仅预览前 16000 字符，点击「复制完整 JSON」获取全部内容。</div></div>
        </div>
        <div class="inspector-footer"><div class="inspector-note">仅保存已配置的参数 · 修改即时应用</div><div class="inspector-buttons"><Button type="primary" :loading="debugLoading" :disabled="!!jsonError" title="执行上游依赖后试运行当前节点，停在此处" @click="debugNode(selectedNode)">▷ 运行至此</Button><Button v-if="selectorSupported" @click="selectorOpen = true">选择器探针</Button><button class="delete-selection" title="删除节点" @click="removeSelected">删除</button></div></div>
      </template>
      <template v-else-if="selectedEdge">
        <div class="inspector-scroll edge-inspector"><div class="inspector-eyebrow">连接路径</div><h3>连线属性</h3><div class="edge-endpoint"><span>来源节点</span><strong>{{ graph.nodes.find(n => n.id === selectedEdge.source)?.name ?? selectedEdge.source }}</strong></div><div class="edge-endpoint"><span>目标节点</span><strong>{{ graph.nodes.find(n => n.id === selectedEdge.target)?.name ?? selectedEdge.target }}</strong></div><div class="edge-endpoint"><span>输出分支</span><code>{{ selectedEdge.sourceHandle ?? 'success' }}</code></div><p>双击连线添加折点，拖动折点调整路径。</p><Button block @click="selectedEdge.waypoints = undefined; dirty = true; computeRoutes()">重置连线路径</Button></div>
        <div class="inspector-footer"><Button danger block @click="removeSelected">删除连线</Button></div>
      </template>
      <div v-else class="inspector-empty"><div class="inspector-empty-icon">⌖</div><h3>选择一个节点</h3><p>点击画布中的卡片，在这里编辑节点参数。</p><div class="inspector-tips"><span><b>01</b> 从左侧添加流程组件</span><span><b>02</b> 拖动端点连接执行路径</span><span><b>03</b> 编辑参数，保存并运行</span></div><div class="inspector-summary"><span><strong>{{ graph.nodes.length }}</strong>节点</span><span><strong>{{ graph.edges.length }}</strong>连线</span><span><strong>{{ workflow?.version ?? 1 }}</strong>版本</span></div></div>
    </aside>

    <Modal v-model:open="selectorOpen" title="可视化元素选择器" :footer="null" :width="760" :get-container="getOverlayContainer">
      <div class="selector-form">
        <Input v-model:value="selectorForm.url" placeholder="页面 URL，例如 https://books.toscrape.com/" />
        <div class="selector-row">
          <Input v-model:value="selectorForm.selector" placeholder="CSS / XPath 选择器" />
          <Select
            v-model:value="selectorForm.kind"
            style="width: 110px"
            :options="[
              { value: 'css', label: 'CSS' },
              { value: 'xpath', label: 'XPath' },
            ]"
          />
          <Select
            v-model:value="selectorForm.attr"
            style="width: 110px"
            :options="[
              { value: 'text', label: '文本' },
              { value: 'href', label: '链接' },
              { value: 'src', label: '图片' },
              { value: 'html', label: 'HTML' },
            ]"
          />
          <Button type="primary" :loading="selectorForm.loading" @click="probe">探测</Button>
        </div>
        <div class="selector-row">
          <Input v-model:value="selectorForm.targetField" placeholder="写入字段名，例如 title" />
          <Button :disabled="!selectorForm.result || !selectorSupported" @click="applySelectorToField">写入当前节点字段</Button>
        </div>
        <div v-if="selectorForm.result" class="selector-result">
          <div class="sr-line">
            匹配 <b>{{ selectorForm.result.matchCount }}</b> 个元素 · 页面长度 {{ selectorForm.result.html_length }}
            <Tag v-if="selectorForm.result.detectedPage?.isSpa" color="purple">SPA，建议浏览器引擎</Tag>
          </div>
          <div class="sr-samples">
            <div v-for="(m, i) in selectorForm.result.matches?.slice(0, 20)" :key="i" class="sr-sample">
              {{ Number(i) + 1 }}. {{ String(m).slice(0, 160) }}
            </div>
          </div>
          <div class="sr-page">
            分页识别：{{
              (selectorForm.result.pagination ?? []).map((p: any) => `${p.mode}(${p.confidence})`).join(' / ') || '未识别'
            }}
          </div>
        </div>
      </div>
    </Modal>
  </div>

  <Modal
    v-model:open="runParamsOpen"
    title="运行参数"
    ok-text="运行"
    cancel-text="取消"
    @ok="submitRunParams"
  >
    <p style="color: #888; font-size: 12px; margin-bottom: 8px">
      传给工作流的 params（JSON，可留空）
    </p>
    <Textarea v-model:value="runParamsText" :rows="6" placeholder='{"urls": "https://example.com/d/12345"}' />
  </Modal>
</template>

<style scoped>
.wf {
  display: flex;
  height: calc(100vh - 120px);
  overflow: hidden;
  background: var(--sp-bg);
  border: 1px solid var(--sp-border);
  border-radius: 12px;
}

.palette {
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
  width: 218px;
  background: var(--sp-surface);
  border-right: 1px solid var(--sp-border);
}

.palette-head {
  padding: 18px 14px 14px;
  border-bottom: 1px solid var(--sp-border);
}

.palette-title {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-bottom: 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--sp-text);
}

.palette-body {
  flex: 1;
  padding: 10px;
  overflow-y: auto;
}

.cat-title {
  display: flex;
  justify-content: space-between;
  margin: 16px 4px 9px;
  font-size: 11px;
  color: var(--sp-muted);
  letter-spacing: 0.1em;
}

.palette-item {
  display: flex;
  gap: 8px;
  width: 100%;
  padding: 10px 8px;
  margin-bottom: 7px;
  text-align: left;
  cursor: pointer;
  background: var(--sp-surface);
  border: 1px solid var(--sp-border);
  border-left: 2px solid var(--sp-accent);
  border-radius: 8px;
  transition: background .15s, box-shadow .15s, transform .15s;
}

.palette-item:hover {
  background: var(--sp-accent-soft);
  box-shadow: 0 3px 10px var(--sp-accent-soft);
  transform: translateX(2px);
}

.palette-icon {
  font-size: 16px;
}

.palette-label {
  font-size: 12px;
  color: var(--sp-text);
}

.palette-desc {
  display: -webkit-box;
  overflow: hidden;
  font-size: 10px;
  color: var(--sp-muted);
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}

.stage {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
  background: var(--sp-canvas-bg);
}

.wf:fullscreen {
  width: 100vw;
  height: 100vh;
  border: 0;
  border-radius: 0;
  background: var(--sp-canvas-bg);
}

.wf:fullscreen .stage-canvas {
  height: auto;
  flex: 1;
}

.stage-head {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  justify-content: space-between;
  min-height: 78px;
  padding: 13px 18px;
  background: var(--sp-surface);
  border-bottom: 1px solid var(--sp-border);
}

.stage-title {
  display: flex;
  gap: 12px;
  align-items: center;
}

.back {
  width: 28px;
  height: 28px;
  color: var(--sp-text-2);
  cursor: pointer;
  background: var(--sp-surface-3);
  border: none;
  border-radius: 8px;
}

.pname {
  font-size: 15px;
  font-weight: 600;
  color: var(--sp-text);
}

.pmeta {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-top: 4px;
  font-size: 11px;
  color: var(--sp-muted);
}

.stage-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.zoom-group {
  display: flex;
  gap: 4px;
  align-items: center;
  padding: 2px 6px;
  background: var(--sp-surface);
  border: 1px solid var(--sp-border);
  border-radius: 8px;
}

.zoom-text {
  min-width: 44px;
  font-size: 11px;
  color: var(--sp-muted);
  text-align: center;
}

.stage-canvas {
  position: relative;
  flex: 1;
  overflow: hidden;
  cursor: grab;
  background-color: var(--sp-canvas-bg);
  background-image: radial-gradient(circle, var(--sp-canvas-grid) 1px, transparent 1px);
  background-size: 20px 20px;
  touch-action: none;
}

.canvas-transform {
  position: absolute;
  top: 0;
  left: 0;
  width: 2400px;
  height: 1600px;
  transform-origin: 0 0;
}

.edges {
  position: absolute;
  top: 0;
  left: 0;
  overflow: visible;
  color: var(--sp-muted-2);
  pointer-events: none;
}

.edge-line {
  color: var(--sp-muted-2);
  pointer-events: stroke;
  cursor: pointer;
  transition: stroke-width 0.15s ease;
}

.edge-line:hover {
  filter: url(#glow);
}

.edge-line.selected {
  filter: url(#glow);
}

.edge-line.flowing {
  animation: edge-flow 1.1s linear infinite;
}

@keyframes edge-flow {
  to {
    stroke-dashoffset: -24;
  }
}

.edge-label {
  font-size: 10px;
  font-weight: 600;
  pointer-events: none;
  paint-order: stroke;
  stroke: var(--sp-canvas-bg);
  stroke-width: 3px;
  stroke-linejoin: round;
}

.waypoint {
  cursor: grab;
  fill: var(--sp-surface);
  stroke: var(--sp-accent);
  stroke-width: 2;
  pointer-events: all;
}

.waypoint:hover {
  fill: var(--sp-accent);
}

.linking-preview {
  stroke: var(--sp-accent-2);
  pointer-events: none;
}

.node.pressing {
  cursor: grabbing;
  box-shadow: 0 0 0 2px var(--sp-accent-2), var(--sp-shadow-strong);
  transform: scale(0.985);
}

.node {
  position: absolute;
  min-height: 66px;
  box-sizing: border-box;
  padding: 11px 13px;
  cursor: grab;
  background: var(--sp-node-bg);
  border: 1px solid var(--sp-border);
  border-left: 3px solid var(--node-accent);
  border-radius: 10px;
  box-shadow: 0 3px 12px #0f172a08, 0 1px 3px #0f172a06;
  transition: box-shadow .15s, border-color .15s;
  user-select: none;
}

.node.selected {
  border-color: var(--node-accent);
  box-shadow: 0 0 0 3px var(--sp-accent-soft), var(--sp-shadow);
}

.node.running {
  animation: node-pulse 1.4s ease-in-out infinite;
}

.node.success {
  border-color: var(--sp-status-success) !important;
}

.node.error {
  border-color: var(--sp-status-error) !important;
}

@keyframes node-pulse {
  0%,
  100% {
    box-shadow: 0 0 0 0 var(--sp-accent-soft);
  }

  50% {
    box-shadow: 0 0 0 8px transparent;
  }
}

.node-head {
  display: flex;
  gap: 6px;
  align-items: center;
}

.node-icon {
  display: grid;
  width: 26px;
  height: 26px;
  font-size: 14px;
  place-items: center;
  border-radius: 6px;
}

.node-name {
  flex: 1;
  overflow: hidden;
  font-size: 12px;
  font-weight: 600;
  color: var(--sp-text);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.node-type {
  display: flex;
  justify-content: space-between;
  gap: 4px;
  margin-top: 5px;
  font-family: ui-monospace, monospace;
  font-size: 10px;
  color: var(--sp-muted-2);
}

.node-out {
  position: absolute;
  top: 50%;
  right: -7px;
  flex-direction: column;
  display: flex;
  gap: 3px;
  transform: translateY(-50%);
}

.handle {
  width: 11px;
  height: 11px;
  cursor: crosshair;
  border: 2px solid var(--sp-bg);
  border-radius: 50%;
}

.node-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.node-dot.running {
  background: var(--sp-status-running);
}

.node-dot.success {
  background: var(--sp-status-success);
}

.node-dot.error {
  background: var(--sp-status-error);
}

.canvas-hint {
  position: absolute;
  bottom: 12px;
  left: 14px;
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  padding: 6px 10px;
  font-size: 10px;
  color: var(--sp-muted);
  pointer-events: none;
  background: var(--sp-surface);
  border: 1px solid var(--sp-border);
  border-radius: 999px;
  opacity: 0.86;
}

.context-menu {
  position: absolute;
  z-index: 20;
  display: flex;
  flex-direction: column;
  min-width: 168px;
  padding: 6px;
  background: var(--sp-surface);
  border: 1px solid var(--sp-border);
  border-radius: 10px;
  box-shadow: var(--sp-shadow-strong);
}

.context-menu button {
  padding: 7px 10px;
  font-size: 12px;
  color: var(--sp-text);
  text-align: left;
  cursor: pointer;
  background: transparent;
  border: none;
  border-radius: 6px;
}

.context-menu button:hover {
  background: var(--sp-accent-soft);
}

.context-menu button.danger {
  color: var(--sp-status-error);
}

.console {
  flex-shrink: 0;
  height: 150px;
  background: var(--sp-console-bg);
  border-top: 1px solid var(--sp-console-border);
}

.console-head {
  display: flex;
  justify-content: space-between;
  padding: 6px 14px;
  font-size: 11px;
  color: var(--sp-muted);
  background: var(--sp-surface-2);
}

.console-body {
  height: 118px;
  padding: 6px 14px;
  overflow-y: auto;
  font-family: ui-monospace, monospace;
  font-size: 11px;
}

.log-line {
  display: flex;
  gap: 10px;
  padding: 1px 0;
  color: var(--sp-code-text);
}

.log-line.error {
  color: var(--sp-status-error);
}

.log-line.warn {
  color: var(--sp-status-pending);
}

.log-ts {
  color: var(--sp-muted-2);
}

.log-node {
  min-width: 90px;
  color: var(--sp-accent);
}

.log-empty {
  padding: 20px;
  color: var(--sp-muted-2);
  text-align: center;
}

.drawer-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.field label {
  display: block;
  margin-bottom: 6px;
  font-size: 12px;
  color: var(--sp-muted);
}

.mono :deep(textarea) {
  font-family: ui-monospace, monospace;
  font-size: 12px;
}

.json-error {
  margin-top: 6px;
  font-size: 11px;
  color: var(--sp-status-error);
}

.drawer-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.debug-result pre {
  max-height: 260px;
  padding: 10px;
  overflow: auto;
  font-size: 11px;
  color: var(--sp-code-text);
  background: var(--sp-code-bg);
  border-radius: 8px;
}

.debug-title {
  margin-bottom: 6px;
  font-size: 12px;
  color: var(--sp-text);
}

.selector-form {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.selector-row {
  display: flex;
  gap: 8px;
}

.selector-result {
  padding: 10px;
  background: var(--sp-surface-2);
  border: 1px dashed var(--sp-border);
  border-radius: 10px;
}

.sr-line {
  font-size: 12px;
}

.sr-samples {
  max-height: 220px;
  margin: 8px 0;
  overflow-y: auto;
}

.sr-sample {
  padding: 3px 0;
  font-family: ui-monospace, monospace;
  font-size: 11px;
  color: var(--sp-muted);
  border-bottom: 1px dashed var(--sp-border);
}

.sr-page {
  font-size: 11px;
  color: var(--sp-accent-2);
}

.panel-symbol { color: var(--sp-accent); font-size: 18px; }
.panel-count { margin-left: auto; padding: 2px 6px; border-radius: 4px; background: var(--sp-surface-2); color: var(--sp-muted); font-size: 10px; font-weight: 500; }
.panel-subtitle { margin: 0 0 13px; font-size: 10px; color: var(--sp-muted); }
.palette-copy { flex: 1; min-width: 0; }
.palette-add { align-self: center; color: var(--sp-muted-2); opacity: 0; }
.palette-item:hover .palette-add { opacity: 1; }
.palette-icon { display: grid; flex-shrink: 0; width: 25px; height: 28px; place-items: center; }
.palette-label { font-weight: 550; }
.palette-desc { margin-top: 3px; line-height: 1.6; -webkit-line-clamp: 1; }
.cat-title span { font: 10px ui-monospace, monospace; opacity: .7; }
.palette-footer { display: flex; align-items: center; gap: 7px; padding: 13px; border-top: 1px solid var(--sp-border); color: var(--sp-muted); font-size: 10px; }
.live-indicator { display: inline-block; width: 6px; height: 6px; flex-shrink: 0; border-radius: 50%; background: var(--sp-status-success); box-shadow: 0 0 0 3px color-mix(in srgb, var(--sp-status-success) 10%, transparent); }
.palette-empty { padding: 35px 8px; text-align: center; color: var(--sp-muted); font-size: 12px; }
.version-badge { color: var(--sp-accent); }
.save-indicator { color: var(--sp-status-success); font-size: 10px; }
.save-indicator.unsaved { color: var(--sp-status-pending); }
.pmeta { flex-wrap: wrap; gap: 8px; }
.canvas-toolbar { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; padding: 9px 14px; background: var(--sp-surface); border-bottom: 1px solid var(--sp-border); }
.alignment-toolbar { flex: 1 0 100%; flex-wrap: wrap; }
.selection-box { position: absolute; z-index: 8; pointer-events: none; border: 1px solid var(--sp-accent); background: color-mix(in srgb, var(--sp-accent) 12%, transparent); }
.toolbar-group { display: flex; align-items: center; gap: 6px; }
.toolbar-label { padding-right: 5px; font-size: 10px; color: var(--sp-muted); }
.toolbar-group button { padding: 5px 8px; font-size: 11px; border: 1px solid transparent; border-radius: 5px; color: var(--sp-text-2); background: transparent; cursor: pointer; }
.toolbar-group button:hover, .toolbar-group button.active { background: var(--sp-accent-soft); color: var(--sp-accent); }
.toolbar-group button:disabled { opacity: .3; cursor: default; background: transparent; color: var(--sp-muted); }
.toolbar-group i, .canvas-zoom i { width: 1px; height: 16px; background: var(--sp-border); margin: 0 4px; }
.selection-summary { color: var(--sp-muted); font-size: 10px; max-width: 160px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.stage-canvas.no-grid { background-image: none; }
.stage-canvas.is-panning { cursor: grabbing; }
.canvas-caption { position: absolute; top: 17px; left: 20px; display: flex; align-items: center; gap: 8px; pointer-events: none; font-size: 11px; font-weight: 600; color: var(--sp-text-2); }
.canvas-caption > span:last-child { margin-left: 5px; padding-left: 12px; border-left: 1px solid var(--sp-border); font-size: 10px; font-weight: 400; color: var(--sp-muted); }
.canvas-zoom { position: absolute; bottom: 18px; left: 18px; display: flex; align-items: center; gap: 3px; padding: 5px; background: var(--sp-surface); border: 1px solid var(--sp-border); border-radius: 8px; box-shadow: 0 3px 12px #0f172a08; cursor: default; }
.canvas-zoom button { border: 0; border-radius: 4px; padding: 5px 9px; background: transparent; color: var(--sp-text-2); font-size: 11px; cursor: pointer; }
.canvas-zoom button:hover { background: var(--sp-accent-soft); color: var(--sp-accent); }
.canvas-zoom > span { min-width: 39px; text-align: center; font-size: 10px; font-variant-numeric: tabular-nums; color: var(--sp-text); }
.minimap { position: absolute; right: 16px; bottom: 18px; width: 154px; border: 1px solid var(--sp-border); background: var(--sp-surface); border-radius: 8px; box-shadow: 0 3px 12px #0f172a08; overflow: hidden; }
.minimap-title { display: flex; justify-content: space-between; padding: 7px 9px; border-bottom: 1px solid var(--sp-border); color: var(--sp-text-2); font-size: 9px; }
.minimap-title span { color: var(--sp-muted); }
.minimap svg { display: block; width: 100%; height: 88px; cursor: crosshair; }
.minimap-viewport { fill: var(--sp-accent-soft); stroke: var(--sp-accent); stroke-width: 2px; vector-effect: non-scaling-stroke; }
.node:hover { border-color: var(--node-accent); box-shadow: 0 5px 18px #0f172a12; }
.node:focus-visible { outline: 2px solid var(--sp-accent); outline-offset: 4px; }
.node-type > span { color: var(--sp-muted); font-family: inherit; font-size: 9px; }
.node-preview { margin-top: 5px; overflow: hidden; color: var(--sp-muted); font-size: 9px; text-overflow: ellipsis; white-space: nowrap; }
.handle { transition: transform .15s; }
.handle:hover { transform: scale(1.35); }
.workspace-status { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 8px 15px; color: var(--sp-muted); background: var(--sp-surface); border-top: 1px solid var(--sp-border); font-size: 9px; }
.workspace-status > span:first-child { display: flex; align-items: center; gap: 7px; color: var(--sp-text-2); }
.workspace-status b { width: 5px; height: 5px; border-radius: 50%; background: var(--sp-status-success); }
.canvas-empty { position: absolute; left: 50%; top: 45%; transform: translate(-50%, -50%); text-align: center; width: 80%; pointer-events: none; }
.empty-glyph { display: grid; width: 60px; height: 60px; margin: 0 auto 20px; place-items: center; border: 1px solid var(--sp-border); border-radius: 16px; background: var(--sp-surface); color: var(--sp-accent); font-size: 32px; box-shadow: var(--sp-shadow); }
.canvas-empty h3 { color: var(--sp-text); font-size: 17px; font-weight: 600; margin-bottom: 10px; }
.canvas-empty p { color: var(--sp-muted); font-size: 12px; line-height: 1.8; }
.canvas-empty > span { color: var(--sp-muted-2); font-size: 10px; }
.inspector { width: 340px; flex-shrink: 0; display: flex; flex-direction: column; min-height: 0; background: var(--sp-surface); border-left: 1px solid var(--sp-border); }
.inspector-heading { height: 52px; flex-shrink: 0; display: flex; align-items: center; justify-content: space-between; padding: 0 18px; border-bottom: 1px solid var(--sp-border); color: var(--sp-text); font-size: 12px; font-weight: 600; }
.inspector-heading button { border: 0; background: transparent; color: var(--sp-muted); font-size: 21px; cursor: pointer; }
.inspector-identity { display: flex; gap: 10px; align-items: center; padding: 19px 18px 0; }
.inspector-icon { display: grid; width: 38px; height: 38px; flex-shrink: 0; place-items: center; font-size: 20px; border-radius: 10px; }
.inspector-identity > div { flex: 1; min-width: 0; }
.inspector-identity strong { display: block; font-size: 13px; color: var(--sp-text); font-weight: 600; }
.inspector-identity code { display: block; margin-top: 3px; font-size: 10px; color: var(--sp-muted); overflow-wrap: anywhere; }
.identity-status { padding: 3px 6px; background: var(--sp-surface-2); border: 1px solid var(--sp-border); border-radius: 5px; font-size: 9px; color: var(--sp-muted); }
.inspector-description { margin: 11px 18px 0; padding-bottom: 17px; color: var(--sp-muted); font-size: 11px; line-height: 1.8; border-bottom: 1px solid var(--sp-border); }
.inspector-scroll { flex: 1; overflow-y: auto; min-height: 0; padding: 17px 18px; scrollbar-width: thin; }
.node-name-field label { color: var(--sp-text-2); font-size: 11px; }
.upstream-panel { margin-top: 15px; padding: 11px; border: 1px solid var(--sp-scene-border); border-radius: 8px; background: color-mix(in srgb, var(--sp-accent-soft) 45%, transparent); }
.upstream-heading { display: flex; align-items: center; justify-content: space-between; font-size: 11px; color: var(--sp-scene-cyan); }
.upstream-heading button { border: 0; padding: 0; background: transparent; color: var(--sp-accent); font-size: 10px; cursor: pointer; }
.upstream-heading button:disabled { opacity: .4; cursor: default; }
.upstream-panel > p { margin: 7px 0 0; color: var(--sp-muted); font-size: 10px; line-height: 1.7; overflow-wrap: anywhere; }
.inherit-url { margin-top: 7px; color: var(--sp-status-success); font-size: 9px; line-height: 1.6; }
.reference-form { display: flex; flex-direction: column; gap: 7px; padding-top: 12px; }
.reference-form label { color: var(--sp-text-2); font-size: 10px; margin-top: 3px; }
.reference-form small { color: var(--sp-muted); font-size: 9px; line-height: 1.7; }
.reference-form label small { margin-left: 7px; color: var(--sp-muted-2); }
.reference-form > code { padding: 8px; color: var(--sp-accent); background: var(--sp-surface); border: 1px solid var(--sp-border); border-radius: 5px; font-size: 10px; overflow-wrap: anywhere; }
.reference-suggestions { display: flex; flex-wrap: wrap; gap: 4px; }
.reference-suggestions button { padding: 3px 5px; border: 1px solid var(--sp-border); border-radius: 4px; background: var(--sp-surface); color: var(--sp-muted); font: 9px ui-monospace, monospace; cursor: pointer; }
.reference-suggestions button:hover { border-color: var(--sp-accent); color: var(--sp-accent); }
.config-section-head { display: flex; align-items: center; justify-content: space-between; padding: 20px 0 11px; color: var(--sp-text); font-size: 11px; font-weight: 600; }
.config-section-head b { margin-left: 4px; font-weight: 400; color: var(--sp-muted); }
.config-tabs { display: flex; gap: 2px; padding: 3px; background: var(--sp-surface-2); border: 1px solid var(--sp-border); border-radius: 6px; }
.config-tabs button { padding: 4px 11px; border: 0; border-radius: 4px; background: transparent; color: var(--sp-muted); cursor: pointer; font-size: 10px; font-weight: 500; }
.config-tabs button.active { background: var(--sp-surface); color: var(--sp-accent); box-shadow: 0 1px 3px #0f172a0d; }
.config-field { padding: 12px 0 14px; border-top: 1px solid var(--sp-border); }
.config-field-heading { display: flex; justify-content: space-between; align-items: center; }
.config-field-heading label { color: var(--sp-text-2); font-size: 11px; font-weight: 550; }
.config-field-heading button { padding: 0 3px; border: 0; background: transparent; color: var(--sp-muted-2); font-size: 16px; cursor: pointer; }
.config-field-heading button:hover { color: var(--sp-status-error); }
.field-key { display: block; margin: 3px 0 8px; color: var(--sp-muted); font-size: 9px; }
.add-config-field { display: flex; gap: 6px; margin-top: 8px; }
.add-config-field :deep(.ant-select) { flex: 1; min-width: 0; font-size: 11px; }
.config-empty { padding: 25px 0; text-align: center; border: 1px dashed var(--sp-border); border-radius: 8px; color: var(--sp-muted); }
.config-empty > span { color: var(--sp-muted-2); font: 24px ui-monospace, monospace; }
.config-empty p { margin: 8px 0 4px; font-size: 11px; }
.config-empty small { font-size: 10px; color: var(--sp-muted-2); }
.json-editor { border: 1px solid var(--sp-border); border-radius: 8px; overflow: hidden; }
.json-editor-head { display: flex; align-items: center; justify-content: space-between; padding: 9px 10px; color: var(--sp-muted); font: 10px ui-monospace, monospace; background: var(--sp-surface-2); border-bottom: 1px solid var(--sp-border); }
.json-editor-head button { border: 0; background: transparent; color: var(--sp-accent); font-size: 10px; cursor: pointer; }
.json-editor :deep(textarea) { border: 0; border-radius: 0; resize: vertical; padding: 12px; color: var(--sp-code-text); background: var(--sp-code-bg); font: 11px/1.8 ui-monospace, SFMono-Regular, Consolas, monospace; }
.json-error { padding: 8px 10px; margin: 0; line-height: 1.7; overflow-wrap: anywhere; border-top: 1px solid var(--sp-border); }
.json-valid { padding: 8px 10px; font-size: 10px; color: var(--sp-status-success); border-top: 1px solid var(--sp-border); }
.inspector-footer { padding: 12px 18px 16px; border-top: 1px solid var(--sp-border); background: var(--sp-surface); }
.inspector-note { margin-bottom: 11px; font-size: 9px; color: var(--sp-muted); }
.inspector-buttons { display: flex; align-items: center; gap: 7px; }
.inspector-buttons :deep(.ant-btn) { font-size: 11px; }
.delete-selection { margin-left: auto; border: 0; background: transparent; color: var(--sp-status-error); cursor: pointer; font-size: 11px; }
.inspector-empty { padding: 55px 24px 20px; color: var(--sp-muted); text-align: center; }
.inspector-empty-icon { display: grid; place-items: center; width: 62px; height: 62px; margin: 0 auto 18px; border: 1px solid var(--sp-border); border-radius: 17px; background: var(--sp-surface-2); color: var(--sp-muted-2); font-size: 33px; }
.inspector-empty h3 { font-size: 14px; color: var(--sp-text-2); margin-bottom: 8px; font-weight: 550; }
.inspector-empty p { font-size: 11px; line-height: 1.9; max-width: 210px; margin: 0 auto; }
.inspector-tips { display: flex; flex-direction: column; gap: 16px; text-align: left; margin: 30px 0; padding: 18px 12px; background: var(--sp-surface-2); border: 1px solid var(--sp-border); border-radius: 9px; }
.inspector-tips span { font-size: 10px; }
.inspector-tips b { color: var(--sp-accent); margin-right: 9px; font: 10px ui-monospace, monospace; }
.inspector-summary { display: flex; justify-content: space-around; border-top: 1px solid var(--sp-border); padding-top: 21px; }
.inspector-summary span { font-size: 10px; }
.inspector-summary strong { display: block; font-size: 21px; font-weight: 500; color: var(--sp-text-2); margin-bottom: 5px; }
.inspector-eyebrow { color: var(--sp-accent); font-size: 10px; margin-bottom: 8px; }
.edge-inspector h3 { font-size: 15px; color: var(--sp-text); margin-bottom: 22px; }
.edge-inspector p { margin: 20px 0; font-size: 11px; line-height: 1.9; color: var(--sp-muted); }
.edge-endpoint { display: flex; flex-direction: column; gap: 7px; padding: 13px 0; border-bottom: 1px solid var(--sp-border); }
.edge-endpoint > span { color: var(--sp-muted); font-size: 10px; }
.edge-endpoint strong, .edge-endpoint code { color: var(--sp-text-2); font-size: 12px; font-weight: 500; overflow-wrap: anywhere; }
.debug-result { margin-top: 20px; }
.debug-input-note { padding: 9px; margin-top: 9px; border: 1px solid var(--sp-scene-border); border-radius: 6px; color: var(--sp-status-success); background: var(--sp-accent-soft); font-size: 10px; }
.debug-input-note code { display: block; margin-top: 5px; font-size: 9px; color: var(--sp-muted); overflow-wrap: anywhere; }
.debug-truncated { margin-top: 6px; color: var(--sp-muted); font-size: 10px; line-height: 1.8; }
.debug-title { display: flex; justify-content: space-between; }
.debug-title button { border: 0; background: transparent; cursor: pointer; color: var(--sp-muted); }
.wf :deep(input.ant-input), .wf :deep(.ant-input-affix-wrapper), .wf :deep(.ant-select-selector) { color: var(--sp-text); background: var(--sp-surface-2); border-color: var(--sp-border); }
.wf :deep(.ant-btn-default) { color: var(--sp-text-2); background: var(--sp-surface); border-color: var(--sp-border); }
.wf :deep(.ant-input::placeholder) { color: var(--sp-muted-2); }
@media (max-width: 1350px) {
  .palette { width: 185px; }
  .inspector { width: 300px; }
  .palette-desc { display: none; }
  .stage-head { padding: 12px; }
  .stage-actions { gap: 5px; }
  .selection-summary { display: none; }
  .workspace-status > span:last-child { max-width: 270px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
}
@media (max-width: 1050px) {
  .palette { width: 155px; }
  .palette-head { padding: 14px 9px; }
  .palette-title { font-size: 11px; }
  .panel-subtitle, .palette-footer, .minimap, .canvas-caption > span:last-child { display: none; }
  .palette-item { gap: 4px; padding: 8px 4px; }
  .palette-label { font-size: 11px; }
  .inspector { width: 280px; }
  .workspace-status > span:last-child { display: none; }
}
</style>
