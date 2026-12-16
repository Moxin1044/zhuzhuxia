<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue';

import {
  Button,
  Card,
  Drawer,
  Empty,
  Form,
  FormItem,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Select,
  SelectOption,
  Spin,
  Table,
  Tag,
  Textarea,
  Timeline,
  TimelineItem,
  message,
} from 'ant-design-vue';

import { sessionApi } from '#/api/spider';
import { requestClient } from '#/api/request';

defineOptions({ name: 'SessionList' });

/** 兼容后端直出 JSON 与 axios 原始响应两种返回 */
function unwrap(res: any) {
  if (res && typeof res === 'object' && 'config' in res && 'status' in res && 'data' in res) {
    return res.data;
  }
  return res;
}

/* -------------------------------------------------------------------------- */
/* 状态                                                                        */
/* -------------------------------------------------------------------------- */
const rows = ref<any[]>([]);
const loading = ref(false);

const drawerOpen = ref(false);
const saving = ref(false);
const editing = ref<any>(null);
const payloadText = ref('');

const checkingId = ref('');
const checkOpen = ref(false);
const checkResult = ref<any>(null);

const eventsOpen = ref(false);
const eventsLoading = ref(false);
const events = ref<any[]>([]);
const eventsTarget = ref<any>(null);

const takeovers = ref<any[]>([]);
const takeoversLoading = ref(false);
const takeoverBusy = ref('');
const tick = ref(0);
let timer: any = null;

function defaultForm() {
  return {
    name: '',
    site: '',
    mode: 'cookie',
    check_url: '',
    check_type: 'text',
    check_expr: '',
    check_interval: 1800,
    visibility: 'private',
  };
}

const form = reactive<any>(defaultForm());

/* -------------------------------------------------------------------------- */
/* 展示辅助                                                                    */
/* -------------------------------------------------------------------------- */
const statusColor: Record<string, string> = {
  error: 'volcano',
  expired: 'orange',
  invalid: 'red',
  missing: 'default',
  unknown: 'default',
  valid: 'green',
};

const statusLabel: Record<string, string> = {
  error: '检查异常',
  expired: '已过期',
  invalid: '已失效',
  missing: '不存在',
  unknown: '未知',
  valid: '有效',
};

const modeColor: Record<string, string> = {
  cookie: 'gold',
  credentials: 'magenta',
  storage: 'cyan',
  token: 'purple',
};

const visibilityColor: Record<string, string> = {
  private: 'default',
  public: 'green',
  team: 'blue',
};

const visibilityLabel: Record<string, string> = {
  private: '私有',
  public: '公开',
  team: '团队',
};

const modeLabel: Record<string, string> = {
  cookie: 'Cookie',
  credentials: '账号密码',
  storage: 'Storage State',
  token: 'Token',
};

function pad(n: number) {
  return String(n).padStart(2, '0');
}

/** 后端返回的是无时区的 UTC 时间，按 UTC 解析后再本地化展示 */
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

function remainText(expires: any) {
  if (!expires) return '不限时';
  const t = parseTime(expires);
  if (Number.isNaN(t)) return '—';
  const diff = t - Date.now();
  if (diff <= 0) return '已超时';
  const m = Math.floor(diff / 60_000);
  const s = Math.floor((diff % 60_000) / 1000);
  return m > 0 ? `${m} 分 ${s} 秒` : `${s} 秒`;
}

const stats = computed(() => {
  const list = rows.value;
  return {
    total: list.length,
    valid: list.filter((r) => r.status === 'valid').length,
    problem: list.filter((r) => ['expired', 'invalid', 'error'].includes(r.status)).length,
  };
});

const activeTakeovers = computed(() => {
  void tick.value;
  return takeovers.value
    .filter((t) => !['canceled', 'cancelled', 'done', 'expired'].includes(String(t?.status)))
    .map((t) => ({ ...t, remain: remainText(t.expires_at) }));
});

const columns = [
  { dataIndex: 'name', key: 'name', title: '名称', width: 200 },
  { dataIndex: 'site', key: 'site', title: '站点', width: 180 },
  { dataIndex: 'mode', key: 'mode', title: '模式', width: 130 },
  { dataIndex: 'status', key: 'status', title: '状态', width: 100 },
  { dataIndex: 'check_url', key: 'check_url', title: '检查地址', ellipsis: true },
  { dataIndex: 'last_check_at', key: 'last_check_at', title: '上次检查', width: 180 },
  { dataIndex: 'visibility', key: 'visibility', title: '可见性', width: 100 },
  { key: 'action', title: '操作', width: 300, fixed: 'right' as const },
];

const payloadHint = computed(() => {
  if (form.mode === 'cookie') return '格式：name=value; name2=value2（提交前自动解析为 cookies）';
  if (form.mode === 'token') return '直接粘贴 token 字符串，提交为 { token }';
  if (form.mode === 'storage') return '粘贴 Playwright storage_state JSON，提交为 { mode: "storage", storage_state }';
  return '粘贴账号密码 JSON，例如 {"username":"u","password":"p"}';
});

const payloadPlaceholder = computed(() => {
  if (form.mode === 'cookie') return 'sessionid=abc123; uid=10086';
  if (form.mode === 'storage') return '{"cookies": [], "origins": []}';
  if (form.mode === 'credentials') return '{"username": "u", "password": "p"}';
  return 'Bearer token';
});

/* -------------------------------------------------------------------------- */
/* 数据加载                                                                    */
/* -------------------------------------------------------------------------- */
async function load() {
  loading.value = true;
  try {
    const res: any = unwrap(await sessionApi.list());
    rows.value = Array.isArray(res) ? res : (res?.items ?? []);
  } catch {
    rows.value = [];
  } finally {
    loading.value = false;
  }
}

async function loadTakeovers() {
  takeoversLoading.value = true;
  try {
    const res: any = unwrap(await sessionApi.takeovers());
    takeovers.value = Array.isArray(res) ? res : (res?.items ?? []);
  } catch {
    takeovers.value = [];
  } finally {
    takeoversLoading.value = false;
  }
}

/* 该工作区的 RequestClient 没有 patch 方法，这里做一次能力探测后回退到通用 request */
function updateSession(id: string, data: any) {
  const client: any = requestClient;
  if (typeof client.patch === 'function') return sessionApi.update(id, data);
  return client.request(`/sessions/${id}`, { data, method: 'PATCH' });
}

/* -------------------------------------------------------------------------- */
/* 新建 / 编辑                                                                 */
/* -------------------------------------------------------------------------- */
function openCreate() {
  editing.value = null;
  Object.assign(form, defaultForm());
  payloadText.value = '';
  drawerOpen.value = true;
}

function openEdit(row: any) {
  editing.value = row;
  Object.assign(form, {
    name: row.name ?? '',
    site: row.site ?? '',
    mode: row.mode ?? 'cookie',
    check_url: row.check_url ?? '',
    check_type: row.check_type ?? 'text',
    check_expr: row.check_expr ?? '',
    check_interval: row.check_interval ?? 1800,
    visibility: row.visibility ?? 'private',
  });
  payloadText.value = '';
  drawerOpen.value = true;
}

function buildPayload() {
  const raw = (payloadText.value || '').trim();
  if (!raw) return undefined;
  if (form.mode === 'cookie') {
    const cookies: Record<string, string> = {};
    for (const part of raw.split(';')) {
      if (!part.includes('=')) continue;
      const idx = part.indexOf('=');
      const key = part.slice(0, idx).trim();
      const value = part.slice(idx + 1).trim();
      if (key) cookies[key] = value;
    }
    if (Object.keys(cookies).length === 0) {
      throw new Error('Cookie 格式应为 name=value; name2=value2');
    }
    return { cookies, mode: 'cookie' };
  }
  if (form.mode === 'token') {
    return { mode: 'token', token: raw };
  }
  let parsed: any;
  try {
    parsed = JSON.parse(raw);
  } catch {
    throw new Error('JSON 解析失败，请检查格式');
  }
  if (form.mode === 'storage') {
    return { mode: 'storage', storage_state: parsed };
  }
  return { ...(parsed && typeof parsed === 'object' ? parsed : { value: parsed }), mode: 'credentials' };
}

async function submit() {
  if (!form.name) {
    message.warning('请填写名称');
    return;
  }
  let payload: any;
  try {
    payload = buildPayload();
  } catch (error: any) {
    message.error(error?.message ?? 'payload 解析失败');
    return;
  }
  if (!editing.value && !payload) {
    message.warning('新建登录态需要填写 payload');
    return;
  }
  const data: any = { ...form };
  if (payload !== undefined) data.payload = payload;
  saving.value = true;
  try {
    if (editing.value) {
      await updateSession(editing.value.id, data);
      message.success('已更新登录态');
    } else {
      await sessionApi.create(data);
      message.success('已创建登录态');
    }
    drawerOpen.value = false;
    await load();
  } catch {
    /* 错误已由请求拦截器提示 */
  } finally {
    saving.value = false;
  }
}

/* -------------------------------------------------------------------------- */
/* 检查 / 事件 / 删除                                                          */
/* -------------------------------------------------------------------------- */
async function doCheck(row: any) {
  checkingId.value = row.id;
  try {
    const res: any = unwrap(await sessionApi.check(row.id));
    checkResult.value = { name: row.name, ...res };
    checkOpen.value = true;
    await load();
  } catch {
    /* 错误已由请求拦截器提示 */
  } finally {
    checkingId.value = '';
  }
}

async function openEvents(row: any) {
  eventsTarget.value = row;
  eventsOpen.value = true;
  eventsLoading.value = true;
  events.value = [];
  try {
    const res: any = unwrap(await sessionApi.events(row.id));
    events.value = Array.isArray(res) ? res : (res?.items ?? []);
  } catch {
    events.value = [];
  } finally {
    eventsLoading.value = false;
  }
}

async function remove(row: any) {
  try {
    await sessionApi.remove(row.id);
    message.success('已删除');
    await load();
  } catch {
    /* 错误已由请求拦截器提示 */
  }
}

/* -------------------------------------------------------------------------- */
/* 人工接管                                                                    */
/* -------------------------------------------------------------------------- */
async function takeoverAction(item: any, action: string) {
  takeoverBusy.value = `${item.id}:${action}`;
  try {
    await sessionApi.takeoverAction(item.id, action);
    message.success(
      action === 'claim' ? '已认领接管' : action === 'done' ? '已标记完成' : '已取消接管',
    );
    await Promise.all([loadTakeovers(), load()]);
  } catch {
    /* 错误已由请求拦截器提示 */
  } finally {
    takeoverBusy.value = '';
  }
}

function eventColor(status: string) {
  return (
    {
      error: 'red',
      expired: 'orange',
      invalid: 'red',
      valid: 'green',
    }[status] ?? 'gray'
  );
}

onMounted(() => {
  load();
  loadTakeovers();
  timer = setInterval(() => {
    tick.value += 1;
  }, 15_000);
});

onBeforeUnmount(() => {
  if (timer) clearInterval(timer);
});
</script>

<template>
  <div class="sessions spider-page">
    <div class="head">
      <div class="head-left">
        <h1>登录态管理</h1>
        <p>Cookie / Token / Storage State 统一托管 · 定时校验 · 失效人工接管</p>
      </div>
      <div class="head-right">
        <div class="stat">
          <span>登录态</span>
          <b>{{ stats.total }}</b>
        </div>
        <div class="stat">
          <span>可用</span>
          <b class="ok">{{ stats.valid }}</b>
        </div>
        <div class="stat">
          <span>异常</span>
          <b class="bad">{{ stats.problem }}</b>
        </div>
        <Button type="primary" @click="openCreate">新建登录态</Button>
      </div>
    </div>

    <Card class="panel takeover" :bordered="false">
      <template #title>
        <div class="card-title">
          <span>人工接管</span>
          <Tag v-if="activeTakeovers.length" color="orange">{{ activeTakeovers.length }} 待处理</Tag>
          <Button size="small" type="link" :loading="takeoversLoading" @click="loadTakeovers">刷新</Button>
        </div>
      </template>
      <Spin :spinning="takeoversLoading">
        <div v-if="activeTakeovers.length === 0" class="empty-inline">
          暂无待接管任务，Worker 遇到验证码或登录墙时会在这里排队
        </div>
        <div v-for="item in activeTakeovers" :key="item.id" class="takeover-row">
          <div class="takeover-main">
            <Tag color="orange">{{ item.reason || '需要人工' }}</Tag>
            <span class="mono">{{ String(item.id ?? '').slice(0, 8) }}</span>
            <span class="takeover-url" :title="item.url">{{ item.url || '—' }}</span>
          </div>
          <div class="takeover-sub">
            <span>剩余 {{ item.remain }}</span>
            <span>状态 {{ item.status }}</span>
            <a
              v-if="item.screenshot"
              :href="item.screenshot"
              target="_blank"
              rel="noreferrer"
            >查看截图</a>
            <span v-else>无截图</span>
          </div>
          <div class="takeover-actions">
            <Button
              size="small"
              :loading="takeoverBusy === `${item.id}:claim`"
              :disabled="item.status === 'claimed'"
              @click="takeoverAction(item, 'claim')"
            >认领</Button>
            <Button
              size="small"
              type="primary"
              :loading="takeoverBusy === `${item.id}:done`"
              @click="takeoverAction(item, 'done')"
            >完成</Button>
            <Button
              size="small"
              danger
              :loading="takeoverBusy === `${item.id}:cancel`"
              @click="takeoverAction(item, 'cancel')"
            >取消</Button>
          </div>
        </div>
      </Spin>
    </Card>

    <Card class="panel" :bordered="false">
      <template #title>
        <div class="card-title">
          <span>登录态列表</span>
          <Button size="small" type="link" :loading="loading" @click="load">刷新</Button>
        </div>
      </template>
      <Table
        :columns="columns"
        :data-source="rows"
        :loading="loading"
        :pagination="false"
        :scroll="{ x: 1200 }"
        row-key="id"
        size="middle"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'name'">
            <div class="cell-name">{{ record.name }}</div>
            <div class="cell-sub mono">{{ String(record.id ?? '').slice(0, 8) }}</div>
          </template>
          <template v-else-if="column.key === 'site'">
            <span class="mono cell-site" :title="record.site">{{ record.site || '—' }}</span>
          </template>
          <template v-else-if="column.key === 'mode'">
            <Tag :color="modeColor[record.mode] ?? 'default'">
              {{ modeLabel[record.mode] ?? record.mode }}
            </Tag>
          </template>
          <template v-else-if="column.key === 'status'">
            <Tag :color="statusColor[record.status] ?? 'default'">{{ statusLabel[record.status] ?? record.status }}</Tag>
          </template>
          <template v-else-if="column.key === 'check_url'">
            <span class="mono cell-url" :title="record.check_url">{{ record.check_url || '—' }}</span>
          </template>
          <template v-else-if="column.key === 'last_check_at'">
            <span class="cell-sub">{{ formatTime(record.last_check_at) }}</span>
          </template>
          <template v-else-if="column.key === 'visibility'">
            <Tag :color="visibilityColor[record.visibility] ?? 'default'">
              {{ visibilityLabel[record.visibility] ?? record.visibility }}
            </Tag>
          </template>
          <template v-else-if="column.key === 'action'">
            <div class="actions">
              <Button size="small" :loading="checkingId === record.id" @click="doCheck(record)">检查</Button>
              <Button size="small" @click="openEvents(record)">事件</Button>
              <Button size="small" @click="openEdit(record)">编辑</Button>
              <Popconfirm title="确认删除该登录态？" ok-text="删除" cancel-text="取消" @confirm="remove(record)">
                <Button size="small" danger>删除</Button>
              </Popconfirm>
            </div>
          </template>
        </template>
        <template #emptyText>
          <Empty description="还没有登录态配置，点右上角新建一个" />
        </template>
      </Table>
    </Card>

    <Drawer
      v-model:open="drawerOpen"
      :title="editing ? '编辑登录态' : '新建登录态'"
      width="560"
      destroy-on-close
    >
      <Form layout="vertical" :model="form">
        <FormItem label="名称" required>
          <Input v-model:value="form.name" placeholder="例如：知乎主账号 Cookie" />
        </FormItem>
        <FormItem label="站点">
          <Input v-model:value="form.site" placeholder="https://www.example.com" />
        </FormItem>
        <FormItem label="模式">
          <Select v-model:value="form.mode">
            <SelectOption value="cookie">cookie</SelectOption>
            <SelectOption value="token">token</SelectOption>
            <SelectOption value="storage">storage</SelectOption>
            <SelectOption value="credentials">credentials</SelectOption>
          </Select>
        </FormItem>
        <FormItem label="检查 URL">
          <Input v-model:value="form.check_url" placeholder="https://www.example.com/account" />
        </FormItem>
        <FormItem label="检查类型">
          <Select v-model:value="form.check_type">
            <SelectOption value="text">text · 文本包含</SelectOption>
            <SelectOption value="selector">selector · CSS/XPath 命中</SelectOption>
            <SelectOption value="regex">regex · 正则匹配</SelectOption>
            <SelectOption value="status">status · HTTP 200</SelectOption>
          </Select>
        </FormItem>
        <FormItem label="检查表达式">
          <Input
            v-model:value="form.check_expr"
            :placeholder="form.check_type === 'selector' ? '#user-avatar' : form.check_type === 'regex' ? '登录成功|退出登录' : '退出登录'"
          />
        </FormItem>
        <FormItem label="检查间隔（秒）">
          <InputNumber v-model:value="form.check_interval" :min="60" :step="300" style="width: 100%" />
        </FormItem>
        <FormItem label="可见性">
          <Select v-model:value="form.visibility">
            <SelectOption value="private">private · 仅自己</SelectOption>
            <SelectOption value="team">team · 团队可见</SelectOption>
            <SelectOption value="public">public · 公开</SelectOption>
          </Select>
        </FormItem>
        <FormItem :label="editing ? 'Payload（留空表示不修改）' : 'Payload'">
          <Input v-if="form.mode === 'token'" v-model:value="payloadText" placeholder="粘贴 token 字符串" />
          <Textarea
            v-else
            v-model:value="payloadText"
            :rows="form.mode === 'storage' ? 8 : 3"
            :placeholder="payloadPlaceholder"
          />
          <div class="hint">{{ payloadHint }}</div>
          <div v-if="editing" class="hint">已保存的 payload 会被加密存储，不会回显。</div>
        </FormItem>
      </Form>
      <template #footer>
        <div class="drawer-footer">
          <Button @click="drawerOpen = false">取消</Button>
          <Button type="primary" :loading="saving" @click="submit">保存</Button>
        </div>
      </template>
    </Drawer>

    <Drawer v-model:open="eventsOpen" :title="`事件历史 · ${eventsTarget?.name ?? ''}`" width="480">
      <Spin :spinning="eventsLoading">
        <div v-if="events.length === 0 && !eventsLoading" class="empty-inline">暂无检查事件</div>
        <Timeline>
          <TimelineItem v-for="e in events" :key="e.id" :color="eventColor(e.status)">
            <div class="event-head">
              <Tag :color="eventColor(e.status)">{{ e.status }}</Tag>
              <span class="cell-sub">{{ formatTime(e.created_at) }}</span>
            </div>
            <pre class="json">{{ JSON.stringify(e.detail ?? {}, null, 2) }}</pre>
            <a v-if="e.screenshot" :href="e.screenshot" target="_blank" rel="noreferrer">查看截图</a>
          </TimelineItem>
        </Timeline>
      </Spin>
    </Drawer>

    <Modal v-model:open="checkOpen" title="登录态检查结果" :footer="null" width="600">
      <div v-if="checkResult" class="check-result">
        <div class="check-head">
          <Tag :color="checkResult.valid ? 'green' : 'red'">
            {{ checkResult.valid ? 'VALID' : 'INVALID' }}
          </Tag>
          <Tag :color="statusColor[checkResult.status] ?? 'default'">{{ statusLabel[checkResult.status] ?? checkResult.status }}</Tag>
          <span class="cell-sub">{{ checkResult.name }}</span>
        </div>
        <pre class="json">{{ JSON.stringify(checkResult.detail ?? {}, null, 2) }}</pre>
      </div>
    </Modal>
  </div>
</template>

<style scoped>
.sessions {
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
  color: var(--sp-text);
}

.stat b.ok {
  color: var(--sp-status-success);
}

.stat b.bad {
  color: var(--sp-status-error);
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

.card-title {
  display: flex;
  gap: 10px;
  align-items: center;
}

.empty-inline {
  padding: 18px 0;
  font-size: 12px;
  color: var(--sp-muted-2);
  text-align: center;
}

.takeover-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto;
  gap: 12px;
  align-items: center;
  padding: 10px 6px;
  border-bottom: 1px dashed var(--sp-border);
}

.takeover-main {
  display: flex;
  gap: 8px;
  align-items: center;
  min-width: 0;
  font-size: 13px;
  color: var(--sp-text);
}

.takeover-url {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.takeover-sub {
  display: flex;
  gap: 12px;
  align-items: center;
  font-size: 11px;
  color: var(--sp-muted);
}

.takeover-sub a {
  color: var(--sp-accent-2);
}

.takeover-actions {
  display: flex;
  gap: 8px;
}

.actions {
  display: flex;
  gap: 6px;
}

.cell-name {
  font-weight: 600;
  color: var(--sp-text);
}

.cell-sub {
  font-size: 11px;
  color: var(--sp-muted);
}

.cell-site,
.cell-url {
  font-size: 12px;
  color: var(--sp-accent-2);
}

.mono {
  font-family: ui-monospace, monospace;
}

.hint {
  margin-top: 6px;
  font-size: 11px;
  color: var(--sp-muted-2);
}

.drawer-footer {
  display: flex;
  gap: 10px;
  justify-content: flex-end;
}

.event-head {
  display: flex;
  gap: 8px;
  align-items: center;
}

.json {
  max-height: 260px;
  padding: 10px 12px;
  margin: 8px 0;
  overflow: auto;
  font-family: ui-monospace, monospace;
  font-size: 11px;
  line-height: 1.6;
  color: var(--sp-code-text);
  background: var(--sp-code-bg);
  border: 1px solid var(--sp-console-border);
  border-radius: 10px;
  white-space: pre-wrap;
  word-break: break-all;
}

.check-head {
  display: flex;
  gap: 10px;
  align-items: center;
  margin-bottom: 8px;
}

.sessions :deep(.ant-table) {
  background: transparent;
}

.sessions :deep(.ant-table-thead > tr > th) {
  font-size: 12px;
  color: var(--sp-muted);
  background: var(--sp-surface-2);
  border-bottom: 1px solid var(--sp-border);
}

.sessions :deep(.ant-table-tbody > tr > td) {
  font-size: 12px;
  color: var(--sp-text-2);
  border-bottom: 1px dashed var(--sp-border);
}

.sessions :deep(.ant-table-tbody > tr:hover > td) {
  background: var(--sp-accent-soft) !important;
}

.sessions :deep(.ant-empty-description) {
  color: var(--sp-muted);
}
</style>
