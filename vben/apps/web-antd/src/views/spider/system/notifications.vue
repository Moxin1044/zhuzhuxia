<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';
import { useRouter } from 'vue-router';

import {
  Button,
  Card,
  Empty,
  Select,
  Table,
  Tag,
  message,
} from 'ant-design-vue';

import { notificationApi, systemApi } from '#/api/spider';

defineOptions({ name: 'NotificationCenter' });

/** 兼容后端直出 JSON 与 axios 原始响应两种返回 */
function unwrap(res: any) {
  if (res && typeof res === 'object' && 'config' in res && 'status' in res && 'data' in res) {
    return res.data;
  }
  return res;
}

const router = useRouter();

const FALLBACK_EVENTS: { label: string; value: string }[] = [
  { label: '采集完成', value: 'run.completed' },
  { label: '部分失败', value: 'run.partial' },
  { label: '采集失败', value: 'run.failed' },
  { label: '登录态失效', value: 'login.invalid' },
  { label: '需要人工接管', value: 'takeover.required' },
  { label: '测试', value: 'test' },
];

const EVENT_LABELS: Record<string, string> = {
  'run.completed': '采集完成',
  'run.partial': '部分失败',
  'run.failed': '采集失败',
  'login.invalid': '登录态失效',
  'takeover.required': '需要人工接管',
  'test': '测试',
};

const STATUS_META: Record<string, { color: string; text: string }> = {
  failed: { color: 'red', text: '失败' },
  pending: { color: 'blue', text: '待发送' },
  sending: { color: 'processing', text: '发送中' },
  sent: { color: 'green', text: '已发送' },
};

const rows = ref<any[]>([]);
const loading = ref(false);
const total = ref(0);
const updatedAt = ref('');
const expandedKeys = ref<string[]>([]);
const retrying = ref('');

const status = ref<string | undefined>(undefined);
const event = ref<string | undefined>(undefined);

const eventOptions = ref<{ label: string; value: string }[]>([]);

const feishu = reactive<any>({
  webhook: '',
  secret: '',
  enabled: true,
  events: [] as string[],
});
const configReady = ref(false);

const testing = ref(false);

const pagination = reactive<any>({
  current: 1,
  pageSize: 20,
  pageSizeOptions: ['10', '20', '50', '100'],
  showSizeChanger: true,
  showTotal: (t: number) => `共 ${t} 条`,
  total: 0,
});

const statusOptions = [
  { label: '全部状态', value: '' },
  { label: '已发送 sent', value: 'sent' },
  { label: '失败 failed', value: 'failed' },
  { label: '发送中 sending', value: 'sending' },
];

const webhookConfigured = computed(() => Boolean(String(feishu.webhook ?? '').trim()));

const webhookHost = computed(() => {
  const url = String(feishu.webhook ?? '').trim();
  if (!url) return '未设置 Webhook';
  try {
    return new URL(url).host;
  } catch {
    return url.length > 48 ? `${url.slice(0, 48)}…` : url;
  }
});

const failedOnPage = computed(() => rows.value.filter((r) => r.status === 'failed').length);

const columns = [
  { dataIndex: 'created_at', key: 'created_at', title: '时间', width: 172 },
  { dataIndex: 'event', key: 'event', title: '事件', width: 150 },
  { dataIndex: 'status', key: 'status', title: '状态', width: 110 },
  { dataIndex: 'target', key: 'target', title: '目标', ellipsis: true },
  { dataIndex: 'run_id', key: 'run_id', title: '关联运行', width: 130 },
  { fixed: 'right' as const, key: 'action', title: '操作', width: 168 },
];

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

function eventLabel(value: any) {
  const key = String(value ?? '');
  if (!key) return '—';
  return EVENT_LABELS[key] ?? eventOptions.value.find((e) => e.value === key)?.label ?? key;
}

function statusMeta(value: any) {
  const key = String(value ?? '');
  return STATUS_META[key] ?? { color: 'default', text: key || '未知' };
}

function targetText(value: any) {
  const text = String(value ?? '').trim();
  return text || '—';
}

function runShort(value: any) {
  const text = String(value ?? '').trim();
  return text ? text.slice(0, 8) : '—';
}

function pretty(value: any) {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'string') return value;
  try {
    const text = JSON.stringify(value, null, 2);
    return text && text !== '{}' && text !== '[]' ? text : '—';
  } catch {
    return String(value);
  }
}

async function loadEvents() {
  try {
    const res: any = unwrap(await notificationApi.events());
    const list = Array.isArray(res?.events) ? res.events : [];
    const merged = list.some((e: any) => e.value === 'test')
      ? list
      : [...list, { label: '测试', value: 'test' }];
    eventOptions.value = merged.length ? merged : FALLBACK_EVENTS;
  } catch {
    eventOptions.value = FALLBACK_EVENTS;
  }
}

async function loadSettings() {
  try {
    const res: any = unwrap(await systemApi.settings());
    const f = res?.['notify.feishu'] ?? {};
    feishu.webhook = f.webhook ?? '';
    feishu.secret = f.secret ?? '';
    feishu.enabled = f.enabled ?? true;
    feishu.events = Array.isArray(f.events) ? f.events : [];
    configReady.value = true;
  } catch {
    configReady.value = false;
  }
}

async function load() {
  loading.value = true;
  try {
    const res: any = unwrap(
      await notificationApi.list({
        event: event.value || undefined,
        page: pagination.current,
        page_size: pagination.pageSize,
        status: status.value || undefined,
      }),
    );
    rows.value = Array.isArray(res?.items) ? res.items : [];
    total.value = Number(res?.total ?? rows.value.length);
    pagination.total = total.value;
    if (res?.page) pagination.current = Number(res.page);
    if (res?.pageSize) pagination.pageSize = Number(res.pageSize);
    updatedAt.value = new Date().toLocaleTimeString('zh-CN');
  } catch {
    rows.value = [];
    total.value = 0;
    pagination.total = 0;
    message.error('加载通知记录失败，请稍后重试');
  } finally {
    loading.value = false;
  }
}

function search() {
  pagination.current = 1;
  expandedKeys.value = [];
  load();
}

function reset() {
  status.value = undefined;
  event.value = undefined;
  pagination.current = 1;
  expandedKeys.value = [];
  load();
}

function onTableChange(pag: any) {
  pagination.current = Number(pag?.current ?? 1);
  pagination.pageSize = Number(pag?.pageSize ?? pagination.pageSize);
  load();
}

function toggleExpand(record: any) {
  const id = String(record?.id ?? '');
  if (!id) return;
  expandedKeys.value = expandedKeys.value.includes(id)
    ? expandedKeys.value.filter((k) => k !== id)
    : [...expandedKeys.value, id];
}

function isExpanded(record: any) {
  return expandedKeys.value.includes(String(record?.id ?? ''));
}

async function retry(row: any) {
  const id = String(row?.id ?? '');
  if (!id) return;
  retrying.value = id;
  try {
    const res: any = unwrap(await notificationApi.retry(id));
    if (res?.ok === false) {
      message.warning(res?.error || res?.reason || '重试未成功');
    } else {
      message.success('已重新推送');
    }
    await load();
  } catch {
    message.error('重试失败，请检查 Webhook 配置');
  } finally {
    retrying.value = '';
  }
}

async function testNotify() {
  testing.value = true;
  try {
    const res: any = unwrap(
      await systemApi.notifyTest({
        secret: feishu.secret || undefined,
        text: '珠珠侠 · 通知中心测试消息',
        webhook: feishu.webhook || undefined,
      }),
    );
    if (res?.sent === false) {
      message.warning(res?.reason || '测试消息未发送');
    } else {
      message.success('测试消息已发送');
    }
    await load();
  } catch {
    message.error('测试消息发送失败，请检查 Webhook 与 Secret');
  } finally {
    testing.value = false;
  }
}

function goSettings() {
  router.push('/system/settings');
}

onMounted(() => {
  loadEvents();
  loadSettings();
  load();
});
</script>

<template>
  <div class="notifications spider-page">
    <Card class="hero-card" :bordered="false">
      <div class="hero-left">
        <div class="brand">
          <span class="brand-mark">🔔</span>
          <div>
            <h1>通知中心</h1>
            <p>飞书 Webhook 推送记录 · 事件订阅 · 失败重试</p>
          </div>
        </div>
        <div class="chips">
          <Tag :color="webhookConfigured ? 'green' : 'red'">
            {{ webhookConfigured ? 'Webhook 已配置' : 'Webhook 未配置' }}
          </Tag>
          <Tag :color="feishu.enabled ? 'blue' : 'default'">
            {{ feishu.enabled ? '通知已启用' : '通知已停用' }}
          </Tag>
          <Tag>{{ feishu.events.length }} 个订阅事件</Tag>
          <span class="chip mono" :title="feishu.webhook || '未设置 Webhook'">{{ webhookHost }}</span>
        </div>
        <div class="hint">
          订阅事件与 Webhook 地址在
          <a @click="goSettings">平台设置</a>
          中维护；下方列表仅展示本租户最近推送记录，失败可单独重试。
        </div>
      </div>
      <div class="hero-actions">
        <Button @click="goSettings">去设置</Button>
        <Button
          type="primary"
          :loading="testing"
          :disabled="!webhookConfigured"
          @click="testNotify"
        >
          发送测试
        </Button>
      </div>
    </Card>

    <Card class="panel" :bordered="false">
      <div class="toolbar">
        <Select
          v-model:value="status"
          class="filter"
          :options="statusOptions"
          placeholder="状态"
          @change="search"
        />
        <Select
          v-model:value="event"
          class="filter"
          allow-clear
          :options="eventOptions"
          placeholder="事件类型"
          @change="search"
        />
        <Button type="primary" :loading="loading" @click="search">查询</Button>
        <Button @click="reset">重置</Button>
        <Button type="link" :loading="loading" @click="load">刷新</Button>
        <span class="toolbar-meta">
          共 <b>{{ total }}</b> 条 · 本页失败 <b class="warn">{{ failedOnPage }}</b>
          <span v-if="updatedAt"> · {{ updatedAt }}</span>
        </span>
      </div>

      <Table
        v-model:expanded-row-keys="expandedKeys"
        :columns="columns"
        :data-source="rows"
        :loading="loading"
        :pagination="pagination"
        :scroll="{ x: 1000 }"
        row-key="id"
        size="middle"
        @change="onTableChange"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'created_at'">
            <span class="cell-sub mono">{{ formatTime(record.created_at) }}</span>
          </template>
          <template v-else-if="column.key === 'event'">
            <Tag color="geekblue">{{ eventLabel(record.event) }}</Tag>
            <div class="cell-sub mono">{{ record.event || '—' }}</div>
          </template>
          <template v-else-if="column.key === 'status'">
            <Tag :color="statusMeta(record.status).color">{{ statusMeta(record.status).text }}</Tag>
          </template>
          <template v-else-if="column.key === 'target'">
            <span class="cell-sub target" :title="targetText(record.target)">{{ targetText(record.target) }}</span>
          </template>
          <template v-else-if="column.key === 'run_id'">
            <span class="mono run-code" :title="String(record.run_id ?? '')">{{ runShort(record.run_id) }}</span>
          </template>
          <template v-else-if="column.key === 'action'">
            <Button size="small" type="link" @click="toggleExpand(record)">
              {{ isExpanded(record) ? '收起' : '查看详情' }}
            </Button>
            <Button
              v-if="record.status === 'failed'"
              size="small"
              type="link"
              danger
              :loading="retrying === record.id"
              @click="retry(record)"
            >
              重试
            </Button>
          </template>
        </template>

        <template #expandedRowRender="{ record }">
          <div class="detail">
            <div class="detail-head">
              <span class="cell-sub">通知 ID</span>
              <span class="mono cell-sub">{{ record.id }}</span>
              <Tag>{{ record.channel || 'feishu' }}</Tag>
              <Tag :color="statusMeta(record.status).color">{{ statusMeta(record.status).text }}</Tag>
            </div>
            <div class="detail-grid">
              <div class="detail-block">
                <div class="detail-title">Payload</div>
                <pre class="json">{{ pretty(record.payload) }}</pre>
              </div>
              <div class="detail-block">
                <div class="detail-title">Response</div>
                <pre class="json">{{ pretty(record.response) }}</pre>
              </div>
              <div class="detail-block" :class="{ bad: Boolean(record.error) }">
                <div class="detail-title">Error</div>
                <pre class="json">{{ pretty(record.error) }}</pre>
              </div>
            </div>
          </div>
        </template>

        <template #emptyText>
          <Empty description="暂无通知记录，运行事件触发后会自动生成" />
        </template>
      </Table>
    </Card>
  </div>
</template>

<style scoped>
.notifications {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 4px 4px 24px;
}

.hero-card {
  background: var(--sp-hero-bg);
  border: 1px solid var(--sp-hero-border);
  border-radius: 20px;
  box-shadow: var(--sp-shadow-strong);
}

.hero-card :deep(.ant-card-body) {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  align-items: center;
  justify-content: space-between;
  padding: 20px 24px;
  background: transparent;
}

.hero-left {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.brand {
  display: flex;
  gap: 12px;
  align-items: center;
}

.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  font-size: 20px;
  background: var(--sp-accent-soft);
  border: 1px solid var(--sp-border);
  border-radius: 12px;
}

.hero-card h1 {
  margin: 0;
  font-size: 22px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: var(--sp-text);
}

.hero-card p {
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--sp-muted);
}

.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.chip {
  padding: 4px 10px;
  font-size: 11px;
  color: var(--sp-text-2);
  background: var(--sp-chip-bg);
  border: 1px solid var(--sp-chip-border);
  border-radius: 999px;
}

.hint {
  font-size: 11px;
  line-height: 1.6;
  color: var(--sp-muted);
}

.hint a {
  color: var(--sp-accent);
  cursor: pointer;
}

.hero-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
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
  margin-bottom: 14px;
}

.filter {
  width: 180px;
}

.toolbar-meta {
  margin-left: auto;
  font-size: 11px;
  color: var(--sp-muted);
}

.toolbar-meta b {
  color: var(--sp-accent);
}

.toolbar-meta b.warn {
  color: var(--sp-status-error);
}

.cell-sub {
  font-size: 11px;
  color: var(--sp-muted);
}

.mono {
  font-family: ui-monospace, monospace;
}

.target {
  display: inline-block;
  max-width: 320px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.run-code {
  font-size: 11px;
  color: var(--sp-accent);
}

.detail {
  padding: 6px 4px;
}

.detail-head {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  margin-bottom: 10px;
}

.detail-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 12px;
}

.detail-block {
  padding: 10px 12px;
  background: var(--sp-surface-2);
  border: 1px solid var(--sp-border);
  border-radius: 12px;
}

.detail-block.bad {
  border-color: var(--sp-status-error);
}

.detail-title {
  margin-bottom: 8px;
  font-size: 11px;
  color: var(--sp-muted);
  letter-spacing: 0.12em;
  text-transform: uppercase;
}

.json {
  max-height: 240px;
  padding: 10px 12px;
  margin: 0;
  overflow: auto;
  font-family: ui-monospace, monospace;
  font-size: 11px;
  line-height: 1.65;
  color: var(--sp-code-text);
  background: var(--sp-code-bg);
  border: 1px solid var(--sp-border);
  border-radius: 10px;
  white-space: pre-wrap;
  word-break: break-all;
}

.notifications :deep(.ant-table) {
  background: transparent;
  color: var(--sp-text);
}

.notifications :deep(.ant-table-thead > tr > th) {
  font-size: 12px;
  color: var(--sp-text-2);
  background: var(--sp-surface-2);
  border-bottom: 1px solid var(--sp-border);
}

.notifications :deep(.ant-table-tbody > tr > td) {
  font-size: 12px;
  color: var(--sp-text);
  border-bottom: 1px dashed var(--sp-border);
}

.notifications :deep(.ant-table-tbody > tr:hover > td) {
  background: var(--sp-accent-soft) !important;
}

.notifications :deep(.ant-table-expanded-row > td) {
  background: var(--sp-surface-2);
}

.notifications :deep(.ant-empty-description) {
  color: var(--sp-muted);
}

.notifications :deep(.ant-pagination) {
  margin-top: 14px;
}

.notifications :deep(.ant-card-head-title) {
  color: var(--sp-text);
}
</style>
