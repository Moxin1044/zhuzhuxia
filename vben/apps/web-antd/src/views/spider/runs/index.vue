<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';

import { Button, Drawer, Popconfirm, Select, Table, Tag, message } from 'ant-design-vue';

import { runApi } from '#/api/spider';

defineOptions({ name: 'RunList' });

const router = useRouter();

const runs = ref<any[]>([]);
const queue = ref<Record<string, any>>({});
const loading = ref(false);
const refreshing = ref(false);
const statusFilter = ref('all');
const lastUpdated = ref('');
const actingId = ref('');

const detailOpen = ref(false);
const detailLoading = ref(false);
const detail = ref<any>(null);
const selectedId = ref('');

let timer: any = null;

const STATUSES = ['queued', 'running', 'completed', 'partial', 'failed', 'canceled'];

const statusColor: Record<string, string> = {
  canceled: 'default',
  completed: 'green',
  failed: 'red',
  partial: 'orange',
  queued: 'blue',
  running: 'processing',
};

const statusLabel: Record<string, string> = {
  canceled: '已取消',
  completed: '已完成',
  failed: '失败',
  partial: '部分成功',
  queued: '排队中',
  running: '运行中',
};

const statusOptions = [
  { value: 'all', label: '全部状态' },
  ...STATUSES.map((s) => ({ value: s, label: `${statusLabel[s] ?? s} · ${s}` })),
];

const filteredRuns = computed(() => {
  if (statusFilter.value === 'all') return runs.value;
  return runs.value.filter((r) => r.status === statusFilter.value);
});

const queueChips = computed(() => [
  { label: '排队', value: Number(queue.value?.queued ?? 0), color: 'var(--sp-status-running)' },
  { label: '运行中', value: Number(queue.value?.running ?? 0), color: 'var(--sp-status-success)' },
  { label: '重试中', value: Number(queue.value?.retrying ?? 0), color: 'var(--sp-status-pending)' },
]);

const summary = computed(() => {
  const failed = runs.value.filter((r) => r.status === 'failed').length;
  const running = runs.value.filter((r) => r.status === 'running').length;
  const created = runs.value.reduce((sum, r) => sum + Number(r.stats?.created ?? 0), 0);
  return { created, failed, running, total: runs.value.length };
});

const columns: any[] = [
  { dataIndex: 'id', key: 'id', title: '运行 ID', width: 110 },
  { dataIndex: 'project_name', key: 'project_name', title: '项目', width: 170 },
  { dataIndex: 'status', key: 'status', title: '状态', width: 110 },
  { dataIndex: 'priority', key: 'priority', title: '优先级', width: 85 },
  { dataIndex: 'trigger', key: 'trigger', title: '触发方式', width: 105 },
  { key: 'stats', title: '新增 / 更新 / 失败', width: 170 },
  { key: 'duration', title: '耗时', width: 95 },
  { dataIndex: 'created_at', key: 'created_at', title: '创建时间', width: 175 },
  { key: 'action', title: '操作', width: 230, fixed: 'right' },
];

const pagination = computed(() => ({
  pageSize: 12,
  pageSizeOptions: ['12', '24', '50'],
  showSizeChanger: true,
  showTotal: (total: number) => `共 ${total} 条运行记录`,
}));

function shortId(id?: string) {
  return id ? String(id).slice(0, 8) : '-';
}

function toDate(value?: string) {
  if (!value) return null;
  const normal = String(value).includes('T') ? String(value) : String(value).replace(' ', 'T');
  const date = new Date(normal);
  return Number.isNaN(date.getTime()) ? null : date;
}

function fmtTime(value?: string) {
  const date = toDate(value);
  return date ? date.toLocaleString('zh-CN', { hour12: false }) : '-';
}

function durationOf(run: any) {
  const direct = Number(run?.duration_ms ?? 0);
  if (direct > 0) return direct;
  const start = toDate(run?.started_at)?.getTime();
  const end = toDate(run?.finished_at)?.getTime();
  if (start && end && end > start) return end - start;
  return 0;
}

function fmtDuration(run: any) {
  const ms = durationOf(run);
  if (!ms) return '-';
  if (ms < 1000) return `${ms} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`;
  const minutes = Math.floor(ms / 60_000);
  const seconds = Math.floor((ms % 60_000) / 1000);
  return `${minutes} 分 ${seconds} 秒`;
}

function canCancel(run: any) {
  return ['queued', 'retrying', 'running'].includes(String(run?.status));
}

async function load(silent = false) {
  if (!silent) loading.value = true;
  try {
    const [list, qs] = await Promise.all([
      runApi.list(100),
      runApi.queueStats().catch(() => null as any),
    ]);
    runs.value = Array.isArray(list) ? list : ((list as any)?.items ?? []);
    if (qs) queue.value = qs?.queue ?? qs ?? {};
    lastUpdated.value = new Date().toLocaleTimeString('zh-CN');
  } catch (error: any) {
    if (!silent) message.error(error?.message ?? '加载运行记录失败');
  } finally {
    if (!silent) {
      loading.value = false;
      refreshing.value = false;
    }
  }
}

async function manualRefresh() {
  refreshing.value = true;
  await load();
  message.success('运行记录已刷新');
}

function normalizeEvents(data: any, run: any) {
  const raw = data?.events ?? run?.events ?? [];
  if (!Array.isArray(raw)) return [];
  return raw.map((item: any) => {
    if (typeof item === 'string') {
      return { level: 'info', message: item, node: '', ts: '' };
    }
    return {
      level: String(item?.level ?? 'info'),
      message: String(item?.message ?? item?.msg ?? item?.event ?? ''),
      node: String(item?.node ?? item?.node_id ?? item?.type ?? ''),
      ts: item?.ts ?? item?.time ?? item?.created_at ?? '',
    };
  });
}

async function openDetail(run: any, silent = false) {
  selectedId.value = run.id;
  if (!silent) {
    detailOpen.value = true;
    detailLoading.value = true;
  }
  try {
    const data: any = await runApi.get(run.id);
    const record = data?.run ?? data?.record ?? data ?? {};
    detail.value = {
      ...run,
      ...(typeof record === 'object' ? record : {}),
      checkpoint: data?.checkpoint ?? record?.checkpoint ?? run?.checkpoint ?? null,
      events: normalizeEvents(data, run),
      tasks: data?.tasks ?? record?.tasks ?? [],
    };
  } catch (error: any) {
    if (!silent) {
      detail.value = { ...run, events: [], checkpoint: null };
      message.error(error?.message ?? '加载运行详情失败');
    }
  } finally {
    detailLoading.value = false;
  }
}

async function cancelRun(run: any) {
  actingId.value = run.id;
  try {
    await runApi.cancel(run.id);
    message.success('已发送取消信号：Worker 会在下一个节点执行前停止');
    await load(true);
    if (detailOpen.value && selectedId.value === run.id) await openDetail(run, true);
  } catch (error: any) {
    message.error(error?.message ?? '取消运行失败');
  } finally {
    actingId.value = '';
  }
}

async function deleteRun(run: any) {
  actingId.value = run.id;
  try {
    await runApi.remove(run.id);
    message.success('已删除该运行记录');
    if (selectedId.value === run.id) {
      detailOpen.value = false;
      selectedId.value = '';
    }
    await load(true);
  } catch (error: any) {
    message.error(error?.message ?? '删除失败');
  } finally {
    actingId.value = '';
  }
}

function canDelete(run: any) {
  return !['queued', 'running'].includes(run.status);
}

async function retryRun(run: any) {
  actingId.value = run.id;
  try {
    const created: any = await runApi.retry(run.id);
    message.success(created?.id ? `已重新入队，任务 ${shortId(created.id)}` : '已重新入队');
    await load(true);
  } catch (error: any) {
    message.error(error?.message ?? '重跑失败');
  } finally {
    actingId.value = '';
  }
}

function openProject(projectId?: string) {
  if (projectId) router.push(`/spider/projects/${projectId}`);
}

function levelColor(level: string) {
  const lv = level.toLowerCase();
  if (['error', 'fatal'].includes(lv)) return 'var(--sp-status-error)';
  if (['warn', 'warning'].includes(lv)) return 'var(--sp-status-pending)';
  if (['success', 'done'].includes(lv)) return 'var(--sp-status-success)';
  return 'var(--sp-status-running)';
}

const checkpointText = computed(() => {
  const cp = detail.value?.checkpoint;
  if (cp === undefined || cp === null || cp === '') return '';
  if (typeof cp === 'string') {
    try {
      return JSON.stringify(JSON.parse(cp), null, 2);
    } catch {
      return cp;
    }
  }
  try {
    return JSON.stringify(cp, null, 2);
  } catch {
    return String(cp);
  }
});

function statValue(key: string) {
  return Number(detail.value?.stats?.[key] ?? 0);
}

onMounted(() => {
  load();
  timer = setInterval(() => {
    load(true);
    if (detailOpen.value && selectedId.value) {
      const current = runs.value.find((r) => r.id === selectedId.value);
      if (current) openDetail(current, true);
    }
  }, 5000);
});

onBeforeUnmount(() => {
  if (timer) clearInterval(timer);
  timer = null;
});
</script>

<template>
  <div class="runs-page spider-page">
    <div class="hero">
      <div class="hero-left">
        <div class="brand">
          <span class="brand-mark">📊</span>
          <div>
            <h1>运行记录</h1>
            <p>Task Queue 全量运行流水 · 每 5 秒自动刷新 · 断点可恢复</p>
          </div>
        </div>
        <div class="chips">
          <span class="chip">共 {{ summary.total }} 条</span>
          <span class="chip live" v-if="summary.running">{{ summary.running }} 个运行中</span>
          <span class="chip danger" v-if="summary.failed">{{ summary.failed }} 个失败</span>
          <span class="chip">累计新增 {{ summary.created }} 条</span>
          <span class="chip" v-if="lastUpdated">刷新于 {{ lastUpdated }}</span>
        </div>
      </div>
      <div class="hero-right">
        <div class="queue">
          <div v-for="q in queueChips" :key="q.label" class="queue-item">
            <span class="queue-dot" :style="{ background: q.color, boxShadow: `0 0 10px ${q.color}` }"></span>
            <span class="queue-label">{{ q.label }}</span>
            <span class="queue-value" :style="{ color: q.color }">{{ q.value }}</span>
          </div>
        </div>
        <Select v-model:value="statusFilter" class="status-select" :options="statusOptions" />
        <Button :loading="refreshing" @click="manualRefresh">刷新</Button>
      </div>
    </div>

    <div class="table-panel">
      <Table
        row-key="id"
        size="middle"
        :columns="columns"
        :data-source="filteredRuns"
        :loading="loading"
        :pagination="pagination"
        :scroll="{ x: 1180 }"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'id'">
            <span class="mono id-cell">{{ shortId(record.id) }}</span>
          </template>

          <template v-else-if="column.key === 'project_name'">
            <span class="project-cell" @click="openProject(record.project_id)">
              {{ record.project_name || shortId(record.project_id) }}
            </span>
          </template>

          <template v-else-if="column.key === 'status'">
            <Tag :color="statusColor[record.status] ?? 'default'">
              {{ statusLabel[record.status] ?? record.status }}
            </Tag>
          </template>

          <template v-else-if="column.key === 'priority'">
            <span class="mono muted">{{ record.priority ?? 0 }}</span>
          </template>

          <template v-else-if="column.key === 'trigger'">
            <span class="muted">{{ record.trigger || 'manual' }}</span>
          </template>

          <template v-else-if="column.key === 'stats'">
            <div class="stats">
              <span class="st created">+{{ record.stats?.created ?? 0 }}</span>
              <span class="st updated">~{{ record.stats?.updated ?? 0 }}</span>
              <span class="st failed">!{{ record.stats?.errors ?? record.stats?.failed ?? 0 }}</span>
            </div>
          </template>

          <template v-else-if="column.key === 'duration'">
            <span class="muted">{{ fmtDuration(record) }}</span>
          </template>

          <template v-else-if="column.key === 'created_at'">
            <span class="muted">{{ fmtTime(record.created_at) }}</span>
          </template>

          <template v-else-if="column.key === 'action'">
            <div class="row-actions">
              <Button type="link" size="small" @click="openDetail(record)">详情</Button>
              <Popconfirm
                title="取消该运行？"
                description="Worker 会在下一个节点执行前停止，已写入的数据会保留。"
                ok-text="取消运行"
                cancel-text="继续跑"
                :disabled="!canCancel(record)"
                @confirm="cancelRun(record)"
              >
                <Button
                  type="link"
                  size="small"
                  danger
                  :disabled="!canCancel(record)"
                  :loading="actingId === record.id"
                >
                  取消
                </Button>
              </Popconfirm>
              <Popconfirm
                title="删除这条运行记录？"
                description="运行记录和它的节点日志会被删掉，已入库的数据不受影响。"
                ok-text="删除"
                cancel-text="保留"
                :disabled="!canDelete(record)"
                @confirm="deleteRun(record)"
              >
                <Button
                  type="link"
                  size="small"
                  danger
                  :disabled="!canDelete(record)"
                  :loading="actingId === record.id"
                >
                  删除
                </Button>
              </Popconfirm>
              <Popconfirm
                title="重新入队重跑？"
                description="将按同一项目与参数创建一个新的运行任务。"
                ok-text="重跑"
                cancel-text="取消"
                @confirm="retryRun(record)"
              >
                <Button type="link" size="small" :loading="actingId === record.id">重跑</Button>
              </Popconfirm>
            </div>
          </template>
        </template>
      </Table>
    </div>

    <Drawer
      v-model:open="detailOpen"
      :width="620"
      :title="detail ? `运行详情 · ${shortId(detail.id)}` : '运行详情'"
      destroy-on-close
    >
      <div v-if="detailLoading" class="drawer-loading">加载中…</div>
      <div v-else-if="detail" class="drawer-body">
        <div class="detail-head">
          <Tag :color="statusColor[detail.status] ?? 'default'">
            {{ statusLabel[detail.status] ?? detail.status }}
          </Tag>
          <span class="muted mono">{{ detail.id }}</span>
        </div>

        <div class="meta-grid">
          <div class="meta-item">
            <span class="meta-label">项目</span>
            <span class="link" @click="openProject(detail.project_id)">{{ detail.project_name || shortId(detail.project_id) }}</span>
          </div>
          <div class="meta-item">
            <span class="meta-label">优先级</span>
            <span class="mono">{{ detail.priority ?? 0 }}</span>
          </div>
          <div class="meta-item">
            <span class="meta-label">触发方式</span>
            <span>{{ detail.trigger || 'manual' }}</span>
          </div>
          <div class="meta-item">
            <span class="meta-label">耗时</span>
            <span>{{ fmtDuration(detail) }}</span>
          </div>
          <div class="meta-item">
            <span class="meta-label">创建时间</span>
            <span>{{ fmtTime(detail.created_at) }}</span>
          </div>
          <div class="meta-item">
            <span class="meta-label">开始 / 结束</span>
            <span>{{ fmtTime(detail.started_at) }} → {{ fmtTime(detail.finished_at) }}</span>
          </div>
        </div>

        <div class="section-title">数据统计 stats</div>
        <div class="stat-grid">
          <div class="stat-box">
            <span class="stat-num created">{{ statValue('created') }}</span>
            <span class="stat-label">新增</span>
          </div>
          <div class="stat-box">
            <span class="stat-num updated">{{ statValue('updated') }}</span>
            <span class="stat-label">更新</span>
          </div>
          <div class="stat-box">
            <span class="stat-num failed">{{ statValue('failed') }}</span>
            <span class="stat-label">失败</span>
          </div>
          <div class="stat-box">
            <span class="stat-num pages">{{ statValue('pages') }}</span>
            <span class="stat-label">页数</span>
          </div>
        </div>

        <template v-if="detail.error">
          <div class="section-title">错误信息</div>
          <pre class="error-box">{{ detail.error }}</pre>
        </template>

        <div class="section-title">事件时间线 events</div>
        <div v-if="detail.events?.length" class="timeline">
          <div v-for="(event, index) in detail.events" :key="index" class="tl-item">
            <span class="tl-dot" :style="{ background: levelColor(event.level), boxShadow: `0 0 8px ${levelColor(event.level)}` }"></span>
            <div class="tl-body">
              <div class="tl-head">
                <span class="tl-ts">{{ fmtTime(event.ts) }}</span>
                <span v-if="event.node" class="tl-node">{{ event.node }}</span>
                <span class="tl-level" :style="{ color: levelColor(event.level) }">{{ event.level }}</span>
              </div>
              <div class="tl-msg">{{ event.message || '—' }}</div>
            </div>
          </div>
        </div>
        <div v-else class="empty-line">暂无事件记录</div>

        <div class="section-title">断点 checkpoint</div>
        <pre v-if="checkpointText" class="json-box">{{ checkpointText }}</pre>
        <div v-else class="empty-line">该运行没有断点快照（任务结束或尚未产生检查点）</div>

        <div class="drawer-actions">
          <Button
            danger
            :disabled="!canCancel(detail)"
            :loading="actingId === detail.id"
            @click="cancelRun(detail)"
          >
            取消运行
          </Button>
          <Button :loading="actingId === detail.id" @click="retryRun(detail)">重跑</Button>
          <Button @click="openProject(detail.project_id)">进入编排</Button>
        </div>
      </div>
    </Drawer>
  </div>
</template>

<style scoped>
.runs-page {
  padding: 12px 12px 28px;
}

.hero {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  align-items: center;
  justify-content: space-between;
  padding: 22px 26px;
  margin-bottom: 16px;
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

.chip.live {
  color: var(--sp-status-success);
  border-color: var(--sp-status-success);
}

.chip.danger {
  color: var(--sp-status-error);
  border-color: var(--sp-status-error);
}

.hero-right {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
}

.queue {
  display: flex;
  gap: 8px;
  align-items: center;
  padding: 6px 12px;
  background: var(--sp-chip-bg);
  border: 1px solid var(--sp-chip-border);
  border-radius: 12px;
}

.queue-item {
  display: flex;
  gap: 6px;
  align-items: center;
  font-size: 11px;
  color: var(--sp-muted);
}

.queue-item + .queue-item {
  padding-left: 10px;
  border-left: 1px solid var(--sp-border);
}

.queue-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.queue-value {
  font-family: ui-monospace, monospace;
  font-size: 13px;
  font-weight: 700;
}

.status-select {
  width: 170px;
}

.table-panel {
  padding: 10px 14px 4px;
  background: var(--sp-surface);
  border: 1px solid var(--sp-border);
  border-radius: 16px;
  box-shadow: var(--sp-shadow);
}

.table-panel :deep(.ant-table-thead > tr > th) {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.06em;
}

.table-panel :deep(.ant-table-tbody > tr > td) {
  font-size: 12px;
}

.table-panel :deep(.ant-pagination) {
  padding: 10px 4px;
  font-size: 12px;
}

.mono {
  font-family: ui-monospace, monospace;
}

.id-cell {
  color: var(--sp-accent);
}

.project-cell {
  color: var(--sp-accent-2);
  cursor: pointer;
}

.project-cell:hover {
  text-decoration: underline;
}

.muted {
  color: var(--sp-muted);
}

.stats {
  display: flex;
  gap: 6px;
}

.st {
  padding: 1px 7px;
  font-family: ui-monospace, monospace;
  font-size: 11px;
  border-radius: 999px;
}

.st.created {
  color: var(--sp-status-success);
  background: var(--sp-accent-soft);
}

.st.updated {
  color: var(--sp-accent-2);
  background: var(--sp-accent-soft);
}

.st.failed {
  color: var(--sp-status-error);
  background: var(--sp-accent-soft);
}

.row-actions {
  display: flex;
  gap: 2px;
  align-items: center;
}

.drawer-loading {
  padding: 40px 0;
  font-size: 13px;
  color: var(--sp-muted);
  text-align: center;
}

.drawer-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.detail-head {
  display: flex;
  gap: 10px;
  align-items: center;
  padding-bottom: 10px;
  border-bottom: 1px dashed var(--sp-border);
}

.meta-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px 14px;
}

.meta-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 10px;
  font-size: 12px;
  color: var(--sp-text);
  background: var(--sp-surface-2);
  border: 1px solid var(--sp-border);
  border-radius: 10px;
}

.meta-label {
  font-size: 10px;
  color: var(--sp-muted-2);
  letter-spacing: 0.08em;
}

.link {
  color: var(--sp-accent-2);
  cursor: pointer;
}

.section-title {
  margin-top: 4px;
  font-size: 11px;
  font-weight: 600;
  color: var(--sp-muted);
  letter-spacing: 0.12em;
}

.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
}

.stat-box {
  display: flex;
  flex-direction: column;
  gap: 2px;
  align-items: center;
  padding: 10px 6px;
  background: var(--sp-surface-2);
  border: 1px solid var(--sp-border);
  border-radius: 12px;
}

.stat-num {
  font-family: ui-monospace, monospace;
  font-size: 20px;
  font-weight: 700;
  line-height: 1.1;
}

.stat-num.created {
  color: var(--sp-status-success);
}

.stat-num.updated {
  color: var(--sp-status-running);
}

.stat-num.failed {
  color: var(--sp-status-error);
}

.stat-num.pages {
  color: var(--sp-accent);
}

.stat-label {
  font-size: 10px;
  color: var(--sp-muted-2);
}

.error-box {
  padding: 10px 12px;
  margin: 0;
  overflow-x: auto;
  font-family: ui-monospace, monospace;
  font-size: 11px;
  line-height: 1.6;
  color: var(--sp-code-text);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  background: var(--sp-code-bg);
  border: 1px solid var(--sp-border-strong);
  border-left: 3px solid var(--sp-status-error);
  border-radius: 10px;
}

.timeline {
  display: flex;
  flex-direction: column;
  gap: 2px;
  max-height: 320px;
  padding-left: 4px;
  overflow-y: auto;
}

.tl-item {
  position: relative;
  display: flex;
  gap: 10px;
  padding: 4px 0 10px 4px;
}

.tl-item::before {
  position: absolute;
  top: 14px;
  bottom: 0;
  left: 8px;
  content: '';
  border-left: 1px dashed var(--sp-border-strong);
}

.tl-item:last-child::before {
  display: none;
}

.tl-dot {
  z-index: 1;
  flex: none;
  width: 8px;
  height: 8px;
  margin-top: 5px;
  border-radius: 50%;
}

.tl-body {
  flex: 1;
  min-width: 0;
}

.tl-head {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  font-size: 10px;
  color: var(--sp-muted-2);
}

.tl-ts {
  font-family: ui-monospace, monospace;
}

.tl-node {
  padding: 0 6px;
  color: var(--sp-accent);
  background: var(--sp-accent-soft);
  border-radius: 999px;
}

.tl-level {
  font-family: ui-monospace, monospace;
  text-transform: uppercase;
}

.tl-msg {
  margin-top: 2px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--sp-text-2);
  overflow-wrap: anywhere;
}

.json-box {
  max-height: 260px;
  padding: 10px 12px;
  margin: 0;
  overflow: auto;
  font-family: ui-monospace, monospace;
  font-size: 11px;
  line-height: 1.6;
  color: var(--sp-code-text);
  background: var(--sp-code-bg);
  border: 1px solid var(--sp-border-strong);
  border-radius: 10px;
}

.empty-line {
  padding: 14px 0;
  font-size: 12px;
  color: var(--sp-muted-2);
}

.drawer-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  padding-top: 6px;
  border-top: 1px dashed var(--sp-border);
}

.drawer-body :deep(.ant-tag) {
  margin-inline-end: 0;
}
</style>
