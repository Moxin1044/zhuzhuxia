<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';

import { Button, Card, Empty, Input, Table, Tag, message } from 'ant-design-vue';

import { systemApi } from '#/api/spider';

defineOptions({ name: 'AuditList' });

/** 兼容后端直出 JSON 与 axios 原始响应两种返回 */
function unwrap(res: any) {
  if (res && typeof res === 'object' && 'config' in res && 'status' in res && 'data' in res) {
    return res.data;
  }
  return res;
}

const rows = ref<any[]>([]);
const loading = ref(false);
const action = ref('');
const total = ref(0);
const updatedAt = ref('');

const pagination = reactive<any>({
  current: 1,
  pageSize: 20,
  pageSizeOptions: ['20', '50', '100'],
  showSizeChanger: true,
  showTotal: (t: number) => `共 ${t} 条`,
  total: 0,
});

const presets = ['project.', 'run.', 'auth.', 'session.', 'setting.', 'user.', 'takeover.'];

const columns = [
  { dataIndex: 'created_at', key: 'created_at', title: '时间', width: 180 },
  { dataIndex: 'actor', key: 'actor', title: '操作人', width: 140 },
  { dataIndex: 'action', key: 'action', title: '动作', width: 200 },
  { dataIndex: 'resource_type', key: 'resource_type', title: '资源类型', width: 140 },
  { dataIndex: 'resource_id', key: 'resource_id', title: '资源 ID', width: 140 },
  { dataIndex: 'ip', key: 'ip', title: 'IP', width: 140 },
  { dataIndex: 'detail', key: 'detail', title: '详情', ellipsis: true },
];

const pageCount = computed(() => rows.value.length);

function pad(n: number) {
  return String(n).padStart(2, '0');
}

function parseTime(value: any) {
  if (!value) return Number.NaN;
  const raw = String(value);
  const iso = /([zZ]|[+-]\d{2}:?\d{2})$/.test(raw) ? raw : `${raw.replace(' ', 'T')}Z`;
  return new Date(iso).getTime();
}

function formatTime(value: any) {
  const t = parseTime(value);
  if (Number.isNaN(t)) return value ? String(value) : '—';
  const d = new Date(t);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function detailText(detail: any) {
  if (detail === null || detail === undefined) return '—';
  if (typeof detail === 'string') return detail;
  try {
    const text = JSON.stringify(detail);
    return text && text !== '{}' ? text : '—';
  } catch {
    return String(detail);
  }
}

function pretty(detail: any) {
  try {
    return JSON.stringify(detail ?? {}, null, 2);
  } catch {
    return String(detail);
  }
}

function actionTone(value: string) {
  const prefix = String(value ?? '').split('.')[0] ?? '';
  const tones: Record<string, string> = {
    auth: 'blue',
    project: 'purple',
    run: 'cyan',
    session: 'gold',
    setting: 'geekblue',
    takeover: 'orange',
    user: 'magenta',
  };
  return tones[prefix] ?? 'default';
}

async function load() {
  loading.value = true;
  try {
    const res: any = unwrap(
      await systemApi.audit({
        action: action.value.trim() || undefined,
        page: pagination.current,
        page_size: pagination.pageSize,
      }),
    );
    rows.value = Array.isArray(res) ? res : (res?.items ?? []);
    total.value = Number(res?.total ?? rows.value.length);
    pagination.total = total.value;
    if (res?.page) pagination.current = Number(res.page);
    if (res?.pageSize) pagination.pageSize = Number(res.pageSize);
    updatedAt.value = new Date().toLocaleTimeString('zh-CN');
  } catch {
    rows.value = [];
    total.value = 0;
    pagination.total = 0;
  } finally {
    loading.value = false;
  }
}

function search() {
  pagination.current = 1;
  load();
}

function reset() {
  action.value = '';
  pagination.current = 1;
  load();
}

function usePreset(prefix: string) {
  action.value = prefix;
  pagination.current = 1;
  load();
}

function onTableChange(pag: any) {
  pagination.current = Number(pag?.current ?? 1);
  pagination.pageSize = Number(pag?.pageSize ?? pagination.pageSize);
  load();
}

function copy(text: string) {
  if (!text || text === '—') return;
  navigator.clipboard
    ?.writeText(text)
    .then(() => message.success('已复制'))
    .catch(() => message.warning('复制失败'));
}

onMounted(() => {
  load();
});
</script>

<template>
  <div class="audit spider-page">
    <div class="head">
      <div class="head-left">
        <h1>操作审计</h1>
        <p>全量动作留痕 · 前缀筛选 · 详情展开 JSON · 分页检索</p>
      </div>
      <div class="head-right">
        <div class="stat">
          <span>总记录</span>
          <b>{{ total }}</b>
        </div>
        <div class="stat">
          <span>本页</span>
          <b>{{ pageCount }}</b>
        </div>
        <div class="chips">
          <span class="chip">第 {{ pagination.current }} 页</span>
          <span class="chip">{{ pagination.pageSize }} / 页</span>
          <span v-if="updatedAt" class="chip">{{ updatedAt }}</span>
        </div>
      </div>
    </div>

    <Card class="panel" :bordered="false">
      <div class="toolbar">
        <Input
          v-model:value="action"
          class="filter"
          placeholder="动作前缀，如 project. / run. / auth."
          allow-clear
          @press-enter="search"
        />
        <Button type="primary" :loading="loading" @click="search">查询</Button>
        <Button @click="reset">重置</Button>
        <Button type="link" :loading="loading" @click="load">刷新</Button>
      </div>
      <div class="presets">
        <span class="cell-sub">快捷前缀</span>
        <Tag
          v-for="p in presets"
          :key="p"
          class="preset"
          :color="action === p ? 'purple' : undefined"
          @click="usePreset(p)"
        >{{ p }}</Tag>
      </div>

      <Table
        :columns="columns"
        :data-source="rows"
        :loading="loading"
        :pagination="pagination"
        :scroll="{ x: 1100 }"
        row-key="id"
        size="middle"
        @change="onTableChange"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'created_at'">
            <span class="cell-sub mono">{{ formatTime(record.created_at) }}</span>
          </template>
          <template v-else-if="column.key === 'actor'">
            <span class="actor">{{ record.actor || '—' }}</span>
          </template>
          <template v-else-if="column.key === 'action'">
            <Tag :color="actionTone(record.action)">{{ record.action || '—' }}</Tag>
          </template>
          <template v-else-if="column.key === 'resource_type'">
            <span class="cell-sub">{{ record.resource_type || '—' }}</span>
          </template>
          <template v-else-if="column.key === 'resource_id'">
            <span class="mono cell-id" :title="String(record.resource_id ?? '')">{{ String(record.resource_id || '—').slice(0, 12) }}</span>
          </template>
          <template v-else-if="column.key === 'ip'">
            <span class="mono cell-sub">{{ record.ip || '—' }}</span>
          </template>
          <template v-else-if="column.key === 'detail'">
            <span class="cell-sub detail">{{ detailText(record.detail) }}</span>
          </template>
        </template>
        <template #expandedRowRender="{ record }">
          <div class="expand">
            <div class="expand-head">
              <span class="cell-sub">审计 ID</span>
              <span class="mono cell-sub">{{ record.id }}</span>
              <Button size="small" type="link" @click="copy(pretty(record.detail))">复制 JSON</Button>
            </div>
            <pre class="json">{{ pretty(record.detail) }}</pre>
          </div>
        </template>
        <template #emptyText>
          <Empty description="没有匹配的审计记录" />
        </template>
      </Table>
    </Card>
  </div>
</template>

<style scoped>
.audit {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 4px 4px 24px;
}

.head {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  align-items: center;
  justify-content: space-between;
  padding: 20px 24px;
  background: var(--sp-hero-bg);
  border: 1px solid var(--sp-hero-border);
  border-radius: 20px;
  box-shadow: var(--sp-shadow-strong);
}

.head h1 {
  margin: 0;
  font-size: 22px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: var(--sp-text);
}

.head p {
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--sp-text-2);
}

.head-right {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
}

.stat {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 76px;
  padding: 8px 14px;
  background: var(--sp-chip-bg);
  border: 1px solid var(--sp-chip-border);
  border-radius: 12px;
}

.stat span {
  font-size: 11px;
  color: var(--sp-muted);
}

.stat b {
  font-size: 18px;
  color: var(--sp-accent);
}

.chips {
  display: flex;
  gap: 8px;
}

.chip {
  padding: 4px 10px;
  font-size: 11px;
  color: var(--sp-text-2);
  background: var(--sp-chip-bg);
  border: 1px solid var(--sp-chip-border);
  border-radius: 999px;
}

.panel {
  background: var(--sp-surface);
  border: 1px solid var(--sp-border);
  border-radius: 16px;
  box-shadow: var(--sp-shadow);
}

.toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  margin-bottom: 10px;
}

.filter {
  width: 320px;
}

.presets {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 14px;
}

.preset {
  cursor: pointer;
  transition: opacity 0.16s ease;
}

.preset:hover {
  opacity: 0.8;
}

.cell-sub {
  font-size: 11px;
  color: var(--sp-muted);
}

.actor {
  font-size: 12px;
  font-weight: 600;
  color: var(--sp-text);
}

.cell-id {
  font-size: 11px;
  color: var(--sp-accent-2);
}

.mono {
  font-family: ui-monospace, monospace;
}

.detail {
  display: inline-block;
  max-width: 320px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.expand {
  padding: 6px 4px;
}

.expand-head {
  display: flex;
  gap: 10px;
  align-items: center;
  margin-bottom: 6px;
}

.json {
  max-height: 300px;
  padding: 12px 14px;
  margin: 0;
  overflow: auto;
  font-family: ui-monospace, monospace;
  font-size: 11px;
  line-height: 1.65;
  color: var(--sp-code-text);
  background: var(--sp-code-bg);
  border: 1px solid var(--sp-console-border);
  border-radius: 10px;
  white-space: pre-wrap;
  word-break: break-all;
}

.audit :deep(.ant-table) {
  background: transparent;
}

.audit :deep(.ant-table-thead > tr > th) {
  font-size: 12px;
  color: var(--sp-muted);
  background: var(--sp-surface-2);
  border-bottom: 1px solid var(--sp-border);
}

.audit :deep(.ant-table-tbody > tr > td) {
  font-size: 12px;
  color: var(--sp-text-2);
  border-bottom: 1px dashed var(--sp-border);
}

.audit :deep(.ant-table-tbody > tr:hover > td) {
  background: var(--sp-accent-soft) !important;
}

.audit :deep(.ant-table-expanded-row > td) {
  background: var(--sp-surface-2);
}

.audit :deep(.ant-empty-description) {
  color: var(--sp-muted);
}

.audit :deep(.ant-pagination) {
  margin-top: 14px;
}
</style>
