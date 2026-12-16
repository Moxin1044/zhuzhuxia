<script setup lang="ts">
import type { WebNode } from '../types';

import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';

import { useAccessStore } from '@vben/stores';

import { Button, Card, Col, Row, Tag } from 'ant-design-vue';

import { projectApi, systemApi } from '#/api/spider';
import { useSpiderFullscreen } from '#/composables/use-spider-fullscreen';

import SpiderWeb from '../components/SpiderWeb.vue';

const router = useRouter();
const accessStore = useAccessStore();
const webRef = ref<HTMLElement>();
const webFullHeight = ref(560);
const { isFullscreen, toggle: toggleFullscreen } = useSpiderFullscreen();

watch(isFullscreen, (value) => {
  webFullHeight.value = value ? Math.max(620, window.innerHeight - 60) : 560;
});

const stats = ref<any>({});
const projects = ref<any[]>([]);
const dbKind = ref('sqlite');
const dbLabel = computed(() => {
  const labels: Record<string, string> = { mysql: 'MySQL', postgres: 'PostgreSQL', sqlite: 'SQLite · WAL' };
  return labels[dbKind.value] ?? String(dbKind.value).toUpperCase();
});
const connected = ref(false);
const monitorRuns = ref<any[]>([]);
const now = ref(new Date().toLocaleTimeString('zh-CN'));
let ws: null | WebSocket = null;
let timer: any = null;
let reconnect: any = null;
let live = false;

const runningCount = computed(() => monitorRuns.value.filter((r) => r.status === 'running').length);
const failedCount = computed(() => monitorRuns.value.filter((r) => r.status === 'failed').length);
const isActive = computed(() => runningCount.value > 0);

// FFmpeg 是节点级能力：统计最近运行里有没有真正调用过，调过就点亮
const ffmpegCalls = computed(() =>
  monitorRuns.value.filter((r) =>
    (r.stats?.nodeReports ?? []).some((n: any) => String(n.type || '').startsWith('media.')),
  ).length,
);

const nodes = computed<WebNode[]>(() => {
  const queue = stats.value?.queue ?? {};
  return [
    { id: 'queue', label: '任务队列', status: (queue.queued ?? 0) > 0 ? 'pending' : 'success', value: `${queue.queued ?? 0} 待调度` },
    { id: 'schedule', label: '定时调度', status: 'success', value: '正常' },
    { id: 'worker', label: '执行集群', status: runningCount.value > 0 ? 'running' : 'idle', value: `${stats.value?.workers?.filter((w: any) => w.status === 'online').length ?? 0} 在线` },
    { id: 'http', label: 'HTTP 引擎', status: runningCount.value > 0 ? 'running' : 'idle', value: '就绪' },
    { id: 'browser', label: '浏览器引擎', status: 'idle', value: '就绪' },
    { id: 'parse', label: '解析提取', status: 'success', value: '正常' },
    { id: 'clean', label: '清洗去重', status: 'idle', value: '队列化' },
    { id: 'store', label: '数据入库', status: 'success', value: `${stats.value?.records ?? 0} 条` },
    {
      id: 'ffmpeg',
      label: 'FFmpeg 转码',
      status: ffmpegCalls.value > 0 ? 'success' : 'idle',
      value: ffmpegCalls.value > 0 ? `近 ${ffmpegCalls.value} 次调用` : '按需调用',
    },
    { id: 'notify', label: '飞书通知', status: failedCount.value > 0 ? 'error' : 'idle', value: '按订阅推送' },
  ];
});

const cards = computed(() => [
  { label: '采集项目', value: stats.value?.projects ?? 0, hint: `${projects.value.filter((p) => p.status === 'active').length} 个已启用`, tone: 'var(--sp-accent)' },
  { label: '数据记录', value: stats.value?.records ?? 0, hint: '统一数据模型', tone: 'var(--sp-status-success)' },
  { label: '运行任务', value: Object.values(stats.value?.runs ?? {}).reduce((a: number, b: any) => a + Number(b), 0), hint: `${runningCount.value} 个运行中`, tone: 'var(--sp-status-running)' },
  { label: '成功率', value: `${stats.value?.successRate ?? 0}%`, hint: '近全部运行', tone: 'var(--sp-status-pending)' },
]);

const recent = computed(() => monitorRuns.value.slice(0, 8));

const statusColor: Record<string, string> = {
  canceled: 'default',
  completed: 'green',
  failed: 'red',
  partial: 'orange',
  queued: 'blue',
  running: 'processing',
};

const RUN_STATUS_LABEL: Record<string, string> = {
  canceled: '已取消',
  completed: '已完成',
  failed: '失败',
  partial: '部分失败',
  paused: '已暂停',
  queued: '排队中',
  running: '运行中',
};

function runStatusLabel(status: string) {
  return RUN_STATUS_LABEL[status] ?? status;
}

const PROJECT_STATUS_LABEL: Record<string, string> = {
  active: '空闲',
  archived: '已归档',
  draft: '草稿',
  paused: '已暂停',
};

// 项目平时是空闲的，只有真的在跑才显示运行中
function projectStatusLabel(p: any) {
  const running = monitorRuns.value.some(
    (r: any) => r.status === 'running' && r.project_id === p?.id,
  );
  if (running) return '运行中';
  return PROJECT_STATUS_LABEL[p?.status] ?? p?.status ?? '空闲';
}

function openProject(id: string) {
  router.push(`/spider/projects/${id}`);
}

function projectName(id: string) {
  return projects.value.find((p: any) => p.id === id)?.name ?? String(id || '').slice(0, 6);
}

function barHeight(count: any) {
  const list: any[] = stats.value?.trend ?? [];
  const max = Math.max(1, ...list.map((t: any) => Number(t.count) || 0));
  return `${Math.min(100, Math.max(6, ((Number(count) || 0) / max) * 100))}%`;
}

function connect() {
  if (!live || (ws && ws.readyState <= WebSocket.OPEN)) return;
  const token = accessStore.accessToken ?? '';
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  try {
    const socket = new WebSocket(`${proto}://${location.host}/ws/monitor?token=${encodeURIComponent(token)}`);
    ws = socket;
    socket.onopen = () => (connected.value = true);
    socket.onclose = () => {
      if (ws !== socket) return;
      ws = null;
      connected.value = false;
      if (live) reconnect = setTimeout(connect, 3000);
    };
    ws.onerror = () => (connected.value = false);
    ws.onmessage = (event) => {
      const data = JSON.parse(event.data);
      if (data.type === 'monitor') {
        monitorRuns.value = data.runs ?? [];
        if (data.queue) stats.value = { ...stats.value, queue: data.queue };
        if (data.workers) stats.value = { ...stats.value, workers: data.workers };
      }
    };
  } catch {
    connected.value = false;
  }
}

async function load() {
  try {
    const [s, p, h] = await Promise.all([
      systemApi.stats(),
      projectApi.list(),
      systemApi.health().catch(() => null),
    ]);
    stats.value = s;
    projects.value = p;
    if (h?.database) dbKind.value = h.database;
  } catch {
    /* 未登录时不阻塞 */
  }
}

function start() {
  if (live) return;
  live = true;
  load();
  connect();
  timer = setInterval(() => {
    now.value = new Date().toLocaleTimeString('zh-CN');
    load();
  }, 20_000);
}

function stop() {
  live = false;
  connected.value = false;
  const socket = ws;
  ws = null;
  socket?.close();
  clearInterval(timer);
  if (reconnect) clearTimeout(reconnect);
}
onMounted(start);
onActivated(start);
onDeactivated(stop);
onBeforeUnmount(stop);
</script>

<template>
  <div class="overview spider-page">
    <div class="hero">
      <div class="hero-left">
        <div class="brand">
          <span class="brand-mark">🕷️</span>
          <div>
            <h1>珠珠侠</h1>
            <p>可视化采集编排 · 分布式执行 · 增量数据资产</p>
          </div>
        </div>
        <div class="chips">
          <span class="chip" :class="{ live: connected }">
            <i></i>{{ connected ? '实时链路在线' : '等待连接' }}
          </span>
          <span class="chip">{{ dbLabel }}</span>
          <span class="chip">{{ now }}</span>
        </div>
      </div>
      <div class="hero-right">
        <button class="cta" @click="router.push('/spider/projects')">新建采集项目 →</button>
      </div>
    </div>

    <Row :gutter="[16, 16]" class="cards">
      <Col v-for="c in cards" :key="c.label" :xs="24" :sm="12" :xl="6">
        <Card class="metric" :bordered="false">
          <div class="metric-label">{{ c.label }}</div>
          <div class="metric-value" :style="{ color: c.tone }">{{ c.value }}</div>
          <div class="metric-hint">{{ c.hint }}</div>
        </Card>
      </Col>
    </Row>

    <Row :gutter="[16, 16]">
      <Col :xs="24" :xl="16">
        <div ref="webRef" class="web-panel">
          <SpiderWeb :active="isActive" :nodes="nodes" :height="webFullHeight" title="实时采集拓扑" />
          <Button class="web-fullscreen" size="small" @click="toggleFullscreen(webRef)">
            {{ isFullscreen ? '退出全屏' : '全屏展示' }}
          </Button>
        </div>
      </Col>
      <Col :xs="24" :xl="8">
        <Card class="panel" :bordered="false" title="最近运行">
          <div v-if="recent.length === 0" class="empty">还没有运行记录，先创建一个项目吧</div>
          <div v-for="run in recent" :key="run.id" class="run-row" @click="openProject(run.project_id)">
            <div class="run-main">
              <Tag :color="statusColor[run.status] ?? 'default'">{{ runStatusLabel(run.status) }}</Tag>
              <span class="run-id">{{ run.id.slice(0, 8) }}</span>
              <span class="run-pages">{{ run.pages ?? 0 }} 页</span>
            </div>
            <div class="run-sub">
              <span>{{ projectName(run.project_id) }}</span>
              <span>{{ run.stats?.created ?? 0 }} 新增 / {{ run.stats?.updated ?? 0 }} 更新</span>
            </div>
          </div>
        </Card>
      </Col>
    </Row>

    <Row :gutter="[16, 16]" class="bottom">
      <Col :xs="24" :xl="12">
        <Card class="panel" :bordered="false" title="项目速览">
          <div v-for="p in projects.slice(0, 6)" :key="p.id" class="project-row" @click="openProject(p.id)">
            <div class="project-name">{{ p.name }}</div>
            <div class="project-meta">
              <span class="engine">{{ p.engine }}</span>
              <Tag :color="projectStatusLabel(p) === '运行中' ? 'blue' : p.status === 'active' ? 'green' : 'default'">
                {{ projectStatusLabel(p) }}
              </Tag>
            </div>
          </div>
          <div v-if="projects.length === 0" class="empty">暂无项目</div>
        </Card>
      </Col>
      <Col :xs="24" :xl="12">
        <Card class="panel" :bordered="false" title="7 日采集趋势">
          <div class="trend">
            <div v-for="point in stats.trend ?? []" :key="point.date" class="trend-bar">
              <div class="bar" :style="{ height: barHeight(point.count) }"></div>
              <span>{{ String(point.date).slice(5) }}</span>
            </div>
            <div v-if="!stats.trend?.length" class="empty">暂无数据</div>
          </div>
        </Card>
      </Col>
    </Row>
  </div>
</template>

<style scoped>
.overview {
  padding: 4px 4px 24px;
}

.web-panel {
  position: relative;
}

.web-fullscreen {
  position: absolute;
  top: 12px;
  right: 14px;
  z-index: 3;
  color: var(--sp-text-2);
  background: var(--sp-chip-bg);
  border-color: var(--sp-border);
}

.web-panel:fullscreen {
  padding: 16px;
  background: var(--sp-bg);
}

.hero {
  display: flex;  flex-wrap: wrap;
  gap: 16px;
  align-items: center;
  justify-content: space-between;
  padding: 22px 26px;
  margin-bottom: 18px;
  background: var(--sp-hero-bg);
  border: 1px solid var(--sp-hero-border);
  border-radius: 20px;
  box-shadow: var(--sp-shadow-strong);
}

.brand {
  display: flex;
  gap: 14px;
  align-items: center;
}

.brand-mark {
  display: grid;
  width: 54px;
  height: 54px;
  font-size: 28px;
  place-items: center;
  background: var(--sp-accent-soft);
  border: 1px solid var(--sp-hero-border);
  border-radius: 16px;
}

.hero h1 {
  margin: 0;
  font-size: 24px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: var(--sp-text);
}

.hero p {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--sp-muted);
}

.chips {
  display: flex;
  gap: 8px;
  margin-top: 12px;
}

.chip {
  display: inline-flex;
  gap: 6px;
  align-items: center;
  padding: 4px 10px;
  font-size: 11px;
  color: var(--sp-text-2);
  background: var(--sp-chip-bg);
  border: 1px solid var(--sp-chip-border);
  border-radius: 999px;
}

.chip i {
  width: 6px;
  height: 6px;
  background: var(--sp-status-pending);
  border-radius: 50%;
}

.chip.live i {
  background: var(--sp-status-success);
  box-shadow: 0 0 10px var(--sp-status-success);
}

.cta {
  padding: 12px 22px;
  font-size: 14px;
  font-weight: 600;
  color: #fff;
  cursor: pointer;
  background: linear-gradient(120deg, var(--sp-accent), var(--sp-accent-2));
  border: none;
  border-radius: 12px;
  box-shadow: 0 10px 24px var(--sp-accent-soft);
  transition: transform 0.18s ease;
}

.cta:hover {
  transform: translateY(-2px);
}

.cards {
  margin-bottom: 16px;
}

.metric {
  position: relative;
  overflow: hidden;
  background: var(--sp-surface);
  border: 1px solid var(--sp-border);
  border-radius: 16px;
  box-shadow: var(--sp-shadow);
}

.metric::after { content: ''; position: absolute; right: -20px; top: -35px; width: 110px; height: 110px; border: 1px solid var(--sp-scene-border); border-radius: 50%; box-shadow: 0 0 0 17px var(--sp-accent-soft); pointer-events: none; }
.metric-value { font-variant-numeric: tabular-nums; }

.metric-label {
  font-size: 12px;
  color: var(--sp-muted);
  letter-spacing: 0.08em;
}

.metric-value {
  margin: 8px 0 4px;
  font-size: 32px;
  font-weight: 700;
  line-height: 1;
}

.metric-hint {
  font-size: 11px;
  color: var(--sp-muted-2);
}

.panel {
  background: var(--sp-surface);
  border: 1px solid var(--sp-border);
  border-radius: 16px;
  box-shadow: var(--sp-shadow);
}

.panel :deep(.ant-card-head-title) {
  color: var(--sp-text);
}

.run-row,
.project-row {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 8px;
  cursor: pointer;
  border-bottom: 1px dashed var(--sp-border);
  transition: background 0.16s ease;
}

.run-row:hover,
.project-row:hover {
  background: var(--sp-accent-soft);
}

.run-main {
  display: flex;
  gap: 10px;
  align-items: center;
  font-size: 13px;
  color: var(--sp-text);
}

.run-id {
  font-family: ui-monospace, monospace;
  color: var(--sp-accent);
}

.run-pages,
.run-sub {
  font-size: 11px;
  color: var(--sp-muted);
}

.run-sub {
  display: flex;
  gap: 12px;
  justify-content: space-between;
}

.project-row {
  flex-direction: row;
  align-items: center;
  justify-content: space-between;
}

.project-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--sp-text);
}

.project-meta {
  display: flex;
  gap: 8px;
  align-items: center;
}

.engine {
  padding: 2px 8px;
  font-size: 11px;
  color: var(--sp-accent-2);
  background: var(--sp-accent-soft);
  border-radius: 999px;
}

.trend {
  display: flex;
  gap: 10px;
  align-items: flex-end;
  height: 160px;
  padding: 8px 4px 0;
}

.trend-bar {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 6px;
  align-items: center;
  justify-content: flex-end;
  height: 100%;
}

.trend-bar .bar {
  width: 100%;
  background: linear-gradient(180deg, var(--sp-accent), var(--sp-accent-2));
  border-radius: 6px 6px 2px 2px;
  opacity: 0.85;
}

.trend-bar span {
  font-size: 10px;
  color: var(--sp-muted);
}

.empty {
  padding: 24px 0;
  font-size: 12px;
  color: var(--sp-muted);
  text-align: center;
}

.bottom {
  margin-top: 16px;
}
</style>
