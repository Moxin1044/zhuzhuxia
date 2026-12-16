<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';

import { Alert, Button, Card, Empty, message, Popconfirm, Table, Tag, Tooltip } from 'ant-design-vue';

import { exportApi, projectApi, recordApi } from '#/api/spider';

defineOptions({ name: 'ExportList' });

const router = useRouter();

const rows = ref<any[]>([]);
const projects = ref<any[]>([]);
const loading = ref(false);
const lastRefresh = ref('');
const loadError = ref('');

const statusMap: Record<string, { color: string; label: string }> = {
  completed: { color: 'green', label: '已完成' },
  failed: { color: 'red', label: '失败' },
  queued: { color: 'blue', label: '排队中' },
  running: { color: 'processing', label: '生成中' },
  canceled: { color: 'default', label: '已取消' },
};

const formatMeta: Record<string, { color: string; icon: string }> = {
  csv: { color: 'var(--sp-status-success)', icon: '▤' },
  json: { color: 'var(--sp-accent)', icon: '{}' },
  jsonl: { color: 'var(--sp-accent-2)', icon: '≡' },
  xlsx: { color: 'var(--sp-status-pending)', icon: '▦' },
  sql: { color: 'var(--sp-accent-2)', icon: '⌘' },
  sqlite: { color: 'var(--sp-status-success)', icon: '▤' },
};

const columns: any[] = [
  { dataIndex: 'file', key: 'file', title: '文件', ellipsis: true, width: 300 },
  { dataIndex: 'format', key: 'format', title: '格式', width: 96 },
  { dataIndex: 'status', key: 'status', title: '状态', width: 108 },
  { dataIndex: 'rows', key: 'rows', title: '行数', width: 96, align: 'right' },
  { dataIndex: 'created_at', key: 'created_at', title: '创建时间', width: 168 },
  { dataIndex: 'finished_at', key: 'finished_at', title: '完成时间', width: 168 },
  { key: 'actions', title: '操作', width: 168, fixed: 'right' },
];

const projectMap = computed(() => {
  const map: Record<string, string> = {};
  for (const p of projects.value) map[p.id] = p.name;
  return map;
});

const stats = computed(() => {
  const total = rows.value.length;
  const done = rows.value.filter((r) => r.status === 'completed').length;
  const running = rows.value.filter((r) => r.status === 'running' || r.status === 'queued').length;
  const failed = rows.value.filter((r) => r.status === 'failed').length;
  return { done, failed, running, total };
});

function fmtTime(value: any): string {
  if (!value) return '—';
  let text = String(value).trim();
  if (!text) return '—';
  text = text.replace('T', ' ');
  text = text.replace(/\.\d+/, '');
  text = text.replace(/(Z|[+-]\d{2}:?\d{2})$/, '');
  return text.slice(0, 19);
}

function fmtRows(value: any): string {
  const n = Number(value ?? 0);
  if (!Number.isFinite(n)) return '—';
  return n.toLocaleString('zh-CN');
}

function sizeLabel(row: any): string {
  return row?.file ? String(row.file) : '未生成文件';
}

async function loadProjects() {
  try {
    projects.value = (await projectApi.list()) ?? [];
  } catch {
    /* 项目名缺失时降级显示 ID */
  }
}

async function load(silent = false) {
  loading.value = true;
  loadError.value = '';
  try {
    const list = await recordApi.exports();
    rows.value = Array.isArray(list) ? list : [];
    lastRefresh.value = fmtTime(new Date().toISOString());
  } catch (error: any) {
    rows.value = [];
    loadError.value = error?.message ?? '导出列表加载失败';
    if (!silent) message.error(loadError.value);
  } finally {
    loading.value = false;
  }
}

async function download(row: any) {
  if (row?.status !== 'completed') {
    message.warning('文件尚未生成完成，请稍后再试');
    return;
  }
  try {
    const blob = await exportApi.download(row.id);
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = String(row.file || `export-${row.id}.${row.format || 'csv'}`).split(/[\\/]/).pop()!;
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } catch {
    // 认证与下载错误由请求客户端统一提示。
  }
}

function goRecords() {
  router.push('/data/records');
}

async function removeExport(row: any) {
  try {
    await exportApi.remove(row.id);
    message.success('导出任务与文件已删除');
    await load(true);
  } catch {
    /* 错误已由请求拦截器提示 */
  }
}

async function cleanup(status: string) {
  try {
    const res: any = await exportApi.cleanup({ status });
    const freed = Number(res?.freed_bytes ?? 0);
    const size = freed > 0 ? `，释放 ${(freed / 1024 / 1024).toFixed(1)} MB` : '';
    message.success(`已清理 ${res?.removed ?? 0} 个任务${size}`);
    await load(true);
  } catch {
    /* 错误已由请求拦截器提示 */
  }
}

onMounted(async () => {
  await loadProjects();
  await load();
});
</script>

<template>
  <div class="exports spider-page">
    <div class="hero">
      <div class="hero-left">
        <div class="brand">
          <span class="brand-mark">⬇️</span>
          <div>
            <h1>导出中心</h1>
            <p>数据快照导出 · CSV / JSON / JSONL / XLSX · 异步生成</p>
          </div>
        </div>
        <div class="chips">
          <span class="chip live"><i></i>任务 {{ stats.total }}</span>
          <span class="chip">已完成 {{ stats.done }}</span>
          <span class="chip">进行中 {{ stats.running }}</span>
          <span class="chip">失败 {{ stats.failed }}</span>
          <span v-if="lastRefresh" class="chip">刷新于 {{ lastRefresh }}</span>
        </div>
      </div>
      <div class="hero-right">
        <Button class="ghost-btn" @click="goRecords">← 返回数据记录</Button>
        <Popconfirm title="删除所有已完成的导出任务与文件？" ok-text="清理" cancel-text="取消" @confirm="cleanup('completed')">
          <Button class="ghost-btn">清理已完成</Button>
        </Popconfirm>
        <Popconfirm title="清空全部导出任务与文件？该操作不可恢复" ok-text="清空" cancel-text="取消" @confirm="cleanup('all')">
          <Button class="ghost-btn" danger>全部清空</Button>
        </Popconfirm>
        <Button class="primary-btn" :loading="loading" @click="load()">刷新列表</Button>
      </div>
    </div>

    <Alert
      class="hint"
      type="info"
      show-icon
      closeable
      message="下载说明"
      description="文件生成完成后即可下载。"
    />

    <Card class="panel" :bordered="false">
      <Table
        :columns="columns"
        :data-source="rows"
        :loading="loading"
        :pagination="{ pageSize: 10, showSizeChanger: false, showTotal: (t: number) => `共 ${t} 个导出任务` }"
        :scroll="{ x: 1080 }"
        row-key="id"
        size="middle"
        class="dark-table"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'file'">
            <div class="file-cell">
              <span class="file-icon" :style="{ color: formatMeta[record.format]?.color ?? 'var(--sp-status-idle)' }">
                {{ formatMeta[record.format]?.icon ?? '▤' }}
              </span>
              <div class="file-main">
                <Tooltip :title="sizeLabel(record)">
                  <span class="file-name">{{ sizeLabel(record) }}</span>
                </Tooltip>
                <span class="file-sub">
                  {{ projectMap[record.project_id] ?? record.project_id ?? '未知项目' }}
                  <span v-if="record.error" class="file-error" :title="record.error">· 出错了</span>
                </span>
              </div>
            </div>
          </template>
          <template v-else-if="column.key === 'format'">
            <span class="fmt-tag" :style="{ color: formatMeta[record.format]?.color ?? 'var(--sp-muted)' }">
              {{ (record.format || '—').toUpperCase() }}
            </span>
          </template>
          <template v-else-if="column.key === 'status'">
            <Tag :color="statusMap[record.status]?.color ?? 'default'">
              {{ statusMap[record.status]?.label ?? record.status ?? '—' }}
            </Tag>
          </template>
          <template v-else-if="column.key === 'rows'">
            <span class="mono">{{ fmtRows(record.rows) }}</span>
          </template>
          <template v-else-if="column.key === 'created_at'">
            <span class="mono dim">{{ fmtTime(record.created_at) }}</span>
          </template>
          <template v-else-if="column.key === 'finished_at'">
            <span class="mono dim">{{ fmtTime(record.finished_at) }}</span>
          </template>
          <template v-else-if="column.key === 'actions'">
            <Button
              type="link"
              size="small"
              :disabled="record.status !== 'completed'"
              @click="download(record)"
            >
              下载
            </Button>
            <Tooltip v-if="record.status === 'failed' && record.error" :title="record.error">
              <Button type="link" size="small" danger>原因</Button>
            </Tooltip>
            <Popconfirm title="删除该导出任务与文件？" ok-text="删除" cancel-text="取消" @confirm="removeExport(record)">
              <Button type="link" size="small" danger>删除</Button>
            </Popconfirm>
          </template>
        </template>

        <template #emptyText>
          <Empty
            :description="loadError || '还没有导出任务，去「数据记录」页点一次导出'"
            :image="Empty.PRESENTED_IMAGE_SIMPLE"
          />
        </template>
      </Table>
    </Card>
  </div>
</template>

<style scoped>
.exports {
  padding: 4px 4px 24px;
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
  font-size: 24px;
  place-items: center;
  background: var(--sp-accent-soft);
  border: 1px solid var(--sp-chip-border);
  border-radius: 16px;
  box-shadow: var(--sp-shadow);
}

.hero h1 {
  margin: 0;
  font-size: 22px;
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

.hero-right {
  display: flex;
  gap: 10px;
  align-items: center;
}

.ghost-btn {
  color: var(--sp-text-2);
  background: var(--sp-surface-2);
  border: 1px solid var(--sp-border);
  border-radius: 10px;
}

.ghost-btn:hover {
  color: var(--sp-text);
  border-color: var(--sp-border-strong);
}

.primary-btn {
  font-weight: 600;
  color: var(--sp-bg);
  background: linear-gradient(120deg, var(--sp-accent), var(--sp-accent-2));
  border: none;
  border-radius: 10px;
  box-shadow: var(--sp-shadow);
}

.primary-btn:hover {
  color: var(--sp-bg);
  border-color: transparent;
}

.hint {
  margin-bottom: 14px;
  background: var(--sp-surface-2);
  border: 1px solid var(--sp-border);
  border-radius: 12px;
}

.hint :deep(.ant-alert-message) {
  color: var(--sp-text);
}

.hint :deep(.ant-alert-description) {
  font-size: 12px;
  line-height: 1.7;
  color: var(--sp-muted);
}

.panel {
  background: var(--sp-surface);
  border: 1px solid var(--sp-border);
  border-radius: 16px;
  box-shadow: var(--sp-shadow);
}

.panel :deep(.ant-card-body) {
  padding: 12px 16px 8px;
}

.dark-table :deep(.ant-table-thead > tr > th) {
  font-size: 12px;
  letter-spacing: 0.06em;
}

.dark-table :deep(.ant-table-tbody > tr > td) {
  font-size: 13px;
}

.file-cell {
  display: flex;
  gap: 10px;
  align-items: center;
  min-width: 0;
}

.file-icon {
  display: grid;
  width: 30px;
  height: 30px;
  font-family: ui-monospace, monospace;
  font-size: 13px;
  place-items: center;
  background: var(--sp-surface-2);
  border: 1px solid var(--sp-border);
  border-radius: 9px;
}

.file-main {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.file-name {
  overflow: hidden;
  font-family: ui-monospace, monospace;
  font-size: 12.5px;
  color: var(--sp-text);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file-sub {
  overflow: hidden;
  font-size: 11px;
  color: var(--sp-muted-2);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file-error {
  color: var(--sp-status-error);
}

.fmt-tag {
  display: inline-block;
  padding: 1px 8px;
  font-family: ui-monospace, monospace;
  font-size: 11px;
  background: var(--sp-surface-2);
  border: 1px solid var(--sp-border);
  border-radius: 999px;
}

.mono {
  font-family: ui-monospace, monospace;
}

.dim {
  color: var(--sp-muted);
}
</style>
