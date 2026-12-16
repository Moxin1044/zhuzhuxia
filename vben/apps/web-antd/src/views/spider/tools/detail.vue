<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { Button, Card, Empty, Spin, Tag, Textarea, message } from 'ant-design-vue';

import { projectApi, runApi, workflowApi } from '#/api/spider';

defineOptions({ name: 'ToolDetail' });

const route = useRoute();
const router = useRouter();
const projectId = String(route.params.id || '');

const project = ref<any>(null);
const graph = ref<any>({ nodes: [], edges: [] });
const loading = ref(false);
const loadError = ref('');

const paramsText = ref('');
const running = ref(false);
const runId = ref('');
const runStatus = ref('');
const logs = ref<any[]>([]);
const nodeStatus = ref<Record<string, string>>({});
const logBox = ref<HTMLElement | null>(null);
let timer: any = null;

const cfg = computed(() => project.value?.config || {});
const tool = computed(() => cfg.value.tool || {});
const paramKey = computed(() => tool.value.param_key || 'urls');
const nodes = computed<any[]>(() => graph.value?.nodes || []);
const sensitive = computed(() => Boolean(cfg.value.sensitive));

const statusLabel: Record<string, string> = {
  queued: '排队中',
  running: '运行中',
  completed: '已完成',
  partial: '部分成功',
  failed: '失败',
  canceled: '已取消',
};

const statusColor: Record<string, string> = {
  queued: 'blue',
  running: 'processing',
  completed: 'green',
  partial: 'orange',
  failed: 'red',
  canceled: 'default',
};

async function load() {
  loading.value = true;
  loadError.value = '';
  try {
    const p: any = await projectApi.get(projectId);
    project.value = p;
    paramsText.value = (p?.config || {}).tool?.params_example || '';
    try {
      const wf: any = await workflowApi.get(projectId);
      graph.value = wf?.graph || { nodes: [], edges: [] };
    } catch {
      graph.value = { nodes: [], edges: [] };
    }
  } catch (error: any) {
    loadError.value = error?.message ?? '加载工具失败';
    message.error(loadError.value);
  } finally {
    loading.value = false;
  }
}

function stopPoll() {
  if (timer) {
    clearInterval(timer);
    timer = null;
  }
}

async function poll() {
  if (!runId.value) return;
  try {
    const d: any = await runApi.get(runId.value);
    runStatus.value = d.status;
    logs.value = d.events || d.logs?.entries || [];
    const ns: Record<string, string> = {};
    for (const e of logs.value as any[]) {
      const nodeId = e.node || e.node_id;
      if (nodeId) ns[nodeId] = e.level === 'error' ? 'error' : 'success';
    }
    nodeStatus.value = ns;
    if (['completed', 'failed', 'canceled', 'partial'].includes(d.status)) {
      stopPoll();
      running.value = false;
    }
  } catch {
    // ignore transient errors
  }
}

function logTime(l: any) {
  const raw = String(l?.ts || l?.created_at || l?.time || '');
  const m = raw.match(/T(\d{2}:\d{2}:\d{2})/);
  return m ? m[1] : raw.slice(11, 19);
}

function logMessage(l: any) {
  return String(l?.message ?? l?.msg ?? l?.event ?? '');
}

function logLevel(l: any) {
  const level = String(l?.level || 'info').toLowerCase();
  if (level === 'error' || level === 'warning' || level === 'warn') return level === 'warning' ? 'warn' : level;
  return level;
}

async function run() {
  if (running.value) return;
  let params: any = {};
  const text = paramsText.value.trim();
  if (text) {
    try {
      const parsed = JSON.parse(text);
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        params = parsed;
      } else {
        params = { [paramKey.value]: text };
      }
    } catch {
      params = { [paramKey.value]: text };
    }
  } else {
    params = { [paramKey.value]: '' };
  }
  running.value = true;
  runStatus.value = 'queued';
  logs.value = [];
  nodeStatus.value = {};
  try {
    const r: any = await runApi.create(projectId, { params });
    runId.value = String(r?.id || '');
    runStatus.value = r?.status || 'queued';
    message.success('已提交运行');
    stopPoll();
    timer = setInterval(poll, 2000);
    await poll();
  } catch (error: any) {
    running.value = false;
    const detail = error?.response?.data?.detail;
    message.error(
      (typeof detail === 'string' ? detail : detail?.message) ?? error?.message ?? '提交失败',
    );
  }
}

function fillExample() {
  if (tool.value.params_example) paramsText.value = tool.value.params_example;
}

function back() {
  router.push('/tools');
}

watch(
  logs,
  () => {
    nextTick(() => {
      if (logBox.value) logBox.value.scrollTop = logBox.value.scrollHeight;
    });
  },
  { deep: false },
);

onMounted(load);
onBeforeUnmount(stopPoll);
</script>

<template>
  <div class="tool-detail spider-page">
    <div class="hero">
      <div class="hero-left">
        <div class="brand">
          <span class="brand-mark">🧰</span>
          <div>
            <h1>{{ project?.name || '工具' }}</h1>
            <p>{{ tool.summary || project?.description || '输入内容并运行工具' }}</p>
          </div>
        </div>
        <div class="chips">
          <span class="chip">🧩 工具</span>
          <span class="chip">节点 {{ nodes.length }} 个</span>
          <span v-if="runStatus" class="chip" :class="`st-${runStatus}`">
            {{ statusLabel[runStatus] || runStatus }}
          </span>
          <span v-if="sensitive" class="chip warn">仅管理员</span>
        </div>
      </div>
      <div class="hero-right">
        <Button @click="back">← 工具列表</Button>
      </div>
    </div>

    <Spin :spinning="loading">
      <div v-if="loadError" class="empty-panel">
        <Empty :description="loadError">
          <Button type="primary" @click="back">返回工具列表</Button>
        </Empty>
      </div>

      <template v-else>
        <div class="detail-grid">
          <Card class="panel-card" :bordered="false">
            <div class="panel-head">
              <div>
                <div class="block-title">{{ tool.input_label || '输入内容' }}</div>
                <p class="hint">{{ tool.input_hint || '直接粘贴地址，逗号或换行分隔；点击运行即可' }}</p>
              </div>
              <Button v-if="tool.params_example && tool.params_example !== paramsText" size="small" @click="fillExample">
                填入示例
              </Button>
            </div>

            <Textarea
              v-model:value="paramsText"
              class="inp"
              :rows="7"
              :placeholder="tool.placeholder || 'https://...'"
              @keydown.ctrl.enter="run"
              @keydown.meta.enter="run"
            />

            <div class="run-row">
              <Button type="primary" :loading="running" @click="run">
                {{ running ? '运行中…' : '▶ 运行' }}
              </Button>
              <Tag v-if="runStatus" :color="statusColor[runStatus] || 'default'">
                {{ statusLabel[runStatus] || runStatus }}
              </Tag>
              <span v-if="runId" class="mono muted">run {{ runId.slice(0, 8) }}</span>
              <span class="kbd-hint">Ctrl / ⌘ + Enter 快速运行</span>
            </div>
          </Card>

          <Card class="panel-card logs-card" :bordered="false">
            <div class="panel-head">
              <div class="block-title">
                运行日志
                <span v-if="running" class="pulse-dot"></span>
              </div>
              <span class="hint no-margin">{{ running ? '每 2 秒刷新' : runId ? '已结束' : '' }}</span>
            </div>

            <div ref="logBox" class="console">
              <div v-if="!logs.length" class="console-empty">
                <span class="console-empty-icon">📜</span>
                <span>{{ running ? '等待日志输出…' : '提交运行后在这里查看实时日志' }}</span>
              </div>
              <div
                v-for="(l, i) in logs.slice(-200)"
                :key="i"
                class="log-line"
                :class="logLevel(l)"
              >
                <span class="log-time">{{ logTime(l) }}</span>
                <span class="log-dot"></span>
                <span class="log-msg">{{ logMessage(l) }}</span>
              </div>
            </div>
          </Card>
        </div>

        <Card class="panel-card nodes-card" :bordered="false">
          <div class="panel-head">
            <div class="block-title">流程节点</div>
            <span class="hint no-margin">共 {{ nodes.length }} 个节点</span>
          </div>
          <div v-if="!nodes.length" class="hint">还没有配置工作流节点</div>
          <div v-else class="nodes">
            <template v-for="(n, idx) in nodes" :key="n.id">
              <div class="node" :class="nodeStatus[n.id] || ''">
                <span class="node-dot"></span>
                <div class="node-text">
                  <span class="node-name">{{ n.name || n.id }}</span>
                  <span class="node-type">{{ n.type }}</span>
                </div>
              </div>
              <span v-if="idx < nodes.length - 1" class="node-arrow">→</span>
            </template>
          </div>
        </Card>
      </template>
    </Spin>
  </div>
</template>

<style scoped>
.tool-detail {
  padding: 12px 12px 28px;
}

.hero {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  align-items: center;
  justify-content: space-between;
  padding: 22px 26px;
  margin-bottom: 18px;
  background: var(--sp-hero-bg);
  border: 1px solid var(--sp-hero-border);
  border-radius: 20px;
  box-shadow: var(--sp-shadow);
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
  font-size: 26px;
  place-items: center;
  background: var(--sp-accent-soft);
  border: 1px solid var(--sp-chip-border);
  border-radius: 16px;
  box-shadow: var(--sp-shadow);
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
  max-width: 720px;
  font-size: 12px;
  color: var(--sp-muted);
}

.chips {
  display: flex;
  flex-wrap: wrap;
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

.chip.warn {
  color: var(--sp-status-pending);
  border-color: var(--sp-status-pending);
}

.chip.st-completed {
  color: var(--sp-status-success);
  border-color: var(--sp-status-success);
}

.chip.st-failed {
  color: var(--sp-status-error);
  border-color: var(--sp-status-error);
}

.chip.st-running,
.chip.st-queued {
  color: var(--sp-status-running);
  border-color: var(--sp-status-running);
}

.chip.st-partial,
.chip.st-canceled {
  color: var(--sp-status-pending);
  border-color: var(--sp-status-pending);
}

.hero-right {
  display: flex;
  gap: 10px;
  align-items: center;
}

.empty-panel {
  padding: 64px 0;
  background: var(--sp-surface);
  border: 1px dashed var(--sp-border-strong);
  border-radius: 16px;
}

.detail-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 16px;
  align-items: stretch;
}

.panel-card {
  background: var(--sp-surface);
  border: 1px solid var(--sp-border);
  border-radius: 16px;
  box-shadow: var(--sp-shadow);
}

.panel-card :deep(.ant-card-body) {
  padding: 18px 20px;
}

.panel-head {
  display: flex;
  gap: 12px;
  align-items: flex-start;
  justify-content: space-between;
  margin-bottom: 12px;
}

.block-title {
  display: flex;
  gap: 8px;
  align-items: center;
  font-size: 14px;
  font-weight: 600;
  color: var(--sp-text);
}

.hint {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--sp-muted);
}

.hint.no-margin {
  margin: 0;
  white-space: nowrap;
}

.inp {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}

.run-row {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  margin-top: 12px;
}

.kbd-hint {
  margin-left: auto;
  font-size: 11px;
  color: var(--sp-muted-2);
}

.console {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-height: 300px;
  min-height: 208px;
  padding: 12px 14px;
  overflow: auto;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  line-height: 1.55;
  background: var(--sp-console-bg);
  border: 1px solid var(--sp-console-border);
  border-radius: 12px;
}

html.dark .console {
  background: rgb(2 6 23 / 72%);
}

.console-empty {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 8px;
  align-items: center;
  justify-content: center;
  padding: 40px 0;
  font-family: inherit;
  color: var(--sp-muted-2);
}

.console-empty-icon {
  font-size: 22px;
  opacity: 0.75;
}

.log-line {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  color: var(--sp-text-2);
}

.log-time {
  flex: none;
  color: var(--sp-muted-2);
}

.log-dot {
  flex: none;
  width: 6px;
  height: 6px;
  margin-top: 5px;
  background: var(--sp-status-idle);
  border-radius: 50%;
}

.log-msg {
  min-width: 0;
  word-break: break-word;
  white-space: pre-wrap;
}

.log-line.error {
  color: var(--sp-status-error);
}

.log-line.error .log-dot {
  background: var(--sp-status-error);
}

.log-line.warn {
  color: var(--sp-status-pending);
}

.log-line.warn .log-dot {
  background: var(--sp-status-pending);
}

.log-line.success .log-dot {
  background: var(--sp-status-success);
}

.pulse-dot {
  width: 8px;
  height: 8px;
  background: var(--sp-status-running);
  border-radius: 50%;
  box-shadow: 0 0 0 0 var(--sp-status-running);
  animation: pulse 1.4s ease-out infinite;
}

@keyframes pulse {
  0% {
    box-shadow: 0 0 0 0 rgb(56 189 248 / 55%);
  }

  100% {
    box-shadow: 0 0 0 7px rgb(56 189 248 / 0%);
  }
}

.nodes-card {
  margin-top: 16px;
}

.nodes {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.node {
  display: flex;
  gap: 8px;
  align-items: center;
  min-width: 132px;
  padding: 8px 12px;
  background: var(--sp-surface-2);
  border: 1px solid var(--sp-border);
  border-radius: 10px;
  transition:
    border-color 0.18s ease,
    background 0.18s ease;
}

.node-dot {
  flex: none;
  width: 8px;
  height: 8px;
  background: var(--sp-status-idle);
  border-radius: 50%;
}

.node.success {
  border-color: var(--sp-status-success);
}

.node.success .node-dot {
  background: var(--sp-status-success);
}

.node.error {
  border-color: var(--sp-status-error);
}

.node.error .node-dot {
  background: var(--sp-status-error);
}

.node-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.node-name {
  overflow: hidden;
  font-size: 13px;
  color: var(--sp-text);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.node-type {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11px;
  color: var(--sp-muted);
}

.node-arrow {
  color: var(--sp-muted-2);
  font-size: 13px;
}

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}

.muted {
  color: var(--sp-muted);
}

@media (max-width: 960px) {
  .detail-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .kbd-hint {
    display: none;
  }
}

@media (max-width: 640px) {
  .hero {
    padding: 18px;
    border-radius: 16px;
  }
}
</style>
