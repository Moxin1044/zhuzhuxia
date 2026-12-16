<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue';
import { useRouter } from 'vue-router';

import {
  Button,
  Card,
  Empty,
  Input,
  message,
  Modal,
  Select,
  Switch,
  Table,
  Tag,
} from 'ant-design-vue';

import { projectApi, scheduleApi } from '#/api/spider';

defineOptions({ name: 'ScheduleList' });

const router = useRouter();

const rows = ref<any[]>([]);
const projects = ref<any[]>([]);
const loading = ref(false);
const loadError = ref('');
const lastRefresh = ref('');
const switchingId = ref('');
const runningId = ref('');

const modalOpen = ref(false);
const saving = ref(false);
const editingId = ref('');
const cronHint = reactive<{ state: 'error' | 'ok' | 'idle'; text: string }>({
  state: 'idle',
  text: '',
});

const form = reactive<any>({
  project_id: '',
  name: '',
  cron: '0 3 * * *',
  timezone: 'Asia/Shanghai',
  priority: 5,
});

let timer: any = null;

const cronTemplates = [
  { label: '每小时', value: '0 * * * *', hint: '整点执行' },
  { label: '每天 3 点', value: '0 3 * * *', hint: '凌晨低峰' },
  { label: '每周一 9 点', value: '0 9 * * 1', hint: '周报周期' },
];

const timezones = [
  { label: 'Asia/Shanghai · 北京时间', value: 'Asia/Shanghai' },
  { label: 'Asia/Singapore · 新加坡', value: 'Asia/Singapore' },
  { label: 'Asia/Tokyo · 东京', value: 'Asia/Tokyo' },
  { label: 'UTC · 协调世界时', value: 'UTC' },
  { label: 'Europe/London · 伦敦', value: 'Europe/London' },
  { label: 'America/New_York · 纽约', value: 'America/New_York' },
];

const priorities = [
  { label: 'P1 · 最高', value: 1 },
  { label: 'P3 · 高', value: 3 },
  { label: 'P5 · 普通', value: 5 },
  { label: 'P7 · 低', value: 7 },
  { label: 'P9 · 最低', value: 9 },
];

const statusMap: Record<string, { color: string; label: string }> = {
  completed: { color: 'green', label: '成功' },
  failed: { color: 'red', label: '失败' },
  running: { color: 'processing', label: '执行中' },
  skipped: { color: 'default', label: '已跳过' },
  success: { color: 'green', label: '成功' },
  'triggered-manual': { color: 'blue', label: '手动触发' },
};

const columns: any[] = [
  { dataIndex: 'name', key: 'name', title: '任务名称', ellipsis: true, width: 200 },
  { dataIndex: 'project_id', key: 'project_id', title: '项目', ellipsis: true, width: 160 },
  { dataIndex: 'cron', key: 'cron', title: 'Cron', width: 140 },
  { dataIndex: 'timezone', key: 'timezone', title: '时区', width: 150 },
  { dataIndex: 'enabled', key: 'enabled', title: '启用', width: 86 },
  { dataIndex: 'next_run_at', key: 'next_run_at', title: '下次执行', width: 168 },
  { dataIndex: 'last_run_at', key: 'last_run_at', title: '上次执行', width: 168 },
  { dataIndex: 'last_status', key: 'last_status', title: '状态', width: 104 },
  { dataIndex: 'run_count', key: 'run_count', title: '次数', width: 78, align: 'right' },
  { key: 'actions', title: '操作', width: 178, fixed: 'right' },
];

const projectMap = computed(() => {
  const map: Record<string, string> = {};
  for (const p of projects.value) map[p.id] = p.name;
  return map;
});

const projectOptions = computed(() => projects.value.map((p) => ({ label: p.name, value: p.id })));

const enabledCount = computed(() => rows.value.filter((r) => r.enabled).length);

const modalTitle = computed(() => (editingId.value ? '编辑定时任务' : '新建定时任务'));

function fmtTime(value: any): string {
  if (!value) return '—';
  let text = String(value).trim();
  if (!text) return '—';
  text = text.replace('T', ' ');
  text = text.replace(/\.\d+/, '');
  text = text.replace(/(Z|[+-]\d{2}:?\d{2})$/, '');
  return text.slice(0, 19);
}

function projectLabel(row: any): string {
  const name = projectMap.value[row?.project_id];
  return name || row?.project_id || '—';
}

/* ------------------------------- 数据加载 ------------------------------- */
async function loadProjects() {
  try {
    projects.value = (await projectApi.list()) ?? [];
  } catch (error: any) {
    message.error(error?.message ?? '项目列表加载失败');
  }
}

async function load(silent = false) {
  loading.value = true;
  loadError.value = '';
  try {
    const list = await scheduleApi.list();
    rows.value = Array.isArray(list) ? list : [];
    lastRefresh.value = fmtTime(new Date().toISOString());
  } catch (error: any) {
    loadError.value = error?.message ?? '定时任务加载失败';
    if (!silent) message.error(loadError.value);
  } finally {
    loading.value = false;
  }
}

/* ------------------------------- 启用开关 ------------------------------- */
async function toggleEnabled(row: any, checked: boolean) {
  switchingId.value = row.id;
  const previous = row.enabled;
  row.enabled = checked;
  try {
    const res = await scheduleApi.update(row.id, { enabled: checked });
    row.next_run_at = res?.next_run_at ?? (checked ? row.next_run_at : null);
    message.success(checked ? '已启用定时任务' : '已暂停定时任务');
  } catch (error: any) {
    row.enabled = previous;
    message.error(error?.message ?? '状态切换失败');
  } finally {
    switchingId.value = '';
  }
}

/* ------------------------------- cron 校验 ------------------------------- */
async function validateCron() {
  const cron = String(form.cron ?? '').trim();
  if (!cron) {
    cronHint.state = 'error';
    cronHint.text = 'Cron 表达式不能为空';
    return;
  }
  try {
    const res = await scheduleApi.validateCron(cron, form.timezone || 'Asia/Shanghai');
    if (res?.valid) {
      cronHint.state = 'ok';
      cronHint.text = `下次执行时间：${fmtTime(res.next_run_at)}`;
    } else {
      cronHint.state = 'error';
      cronHint.text = res?.error ? `Cron 无效：${res.error}` : 'Cron 表达式无效，请检查 5 段格式';
    }
  } catch (error: any) {
    cronHint.state = 'error';
    cronHint.text = error?.message ?? 'Cron 校验失败';
  }
}

function applyTemplate(value: string) {
  form.cron = value;
  validateCron();
}

/* ------------------------------- 新建 / 编辑 ------------------------------- */
function openCreate() {
  editingId.value = '';
  form.project_id = projects.value[0]?.id ?? '';
  form.name = '';
  form.cron = '0 3 * * *';
  form.timezone = 'Asia/Shanghai';
  form.priority = 5;
  cronHint.state = 'idle';
  cronHint.text = '';
  modalOpen.value = true;
}

function openEdit(row: any) {
  editingId.value = row.id;
  form.project_id = row.project_id ?? '';
  form.name = row.name ?? '';
  form.cron = row.cron ?? '0 3 * * *';
  form.timezone = row.timezone ?? 'Asia/Shanghai';
  form.priority = row.priority ?? 5;
  cronHint.state = 'idle';
  cronHint.text = '';
  modalOpen.value = true;
  validateCron();
}

async function save() {
  if (!form.project_id) {
    message.warning('请选择采集项目');
    return;
  }
  if (!String(form.cron ?? '').trim()) {
    message.warning('请填写 Cron 表达式');
    return;
  }
  saving.value = true;
  try {
    const payload: any = {
      cron: String(form.cron).trim(),
      name: String(form.name ?? '').trim(),
      priority: Number(form.priority ?? 5),
      timezone: form.timezone,
    };
    if (editingId.value) {
      await scheduleApi.update(editingId.value, payload);
      message.success('定时任务已更新');
    } else {
      await scheduleApi.create({ ...payload, project_id: form.project_id, enabled: true });
      message.success('定时任务已创建');
    }
    modalOpen.value = false;
    await load(true);
  } catch (error: any) {
    message.error(error?.message ?? '保存失败');
  } finally {
    saving.value = false;
  }
}

/* ------------------------------- 立即执行 / 删除 ------------------------------- */
async function runNow(row: any) {
  runningId.value = row.id;
  try {
    const res = await scheduleApi.runNow(row.id);
    message.success(`已触发执行，运行 ID：${res?.run_id ?? '—'}`);
    await load(true);
  } catch (error: any) {
    message.error(error?.message ?? '触发失败');
  } finally {
    runningId.value = '';
  }
}

function removeSchedule(row: any) {
  Modal.confirm({
    centered: true,
    content: `${row?.name ?? '未命名任务'} · ${row?.cron ?? '—'} · ${row?.timezone ?? '—'}`,
    okButtonProps: { danger: true },
    okText: '确认删除',
    cancelText: '取消',
    title: '删除这个定时任务？',
    onOk: async () => {
      try {
        await scheduleApi.remove(row.id);
        message.success('定时任务已删除');
        await load(true);
      } catch (error: any) {
        message.error(error?.message ?? '删除失败');
      }
    },
  });
}

function goRuns() {
  router.push('/spider/runs');
}

onMounted(async () => {
  await loadProjects();
  await load();
  timer = setInterval(() => load(true), 30_000);
});

onBeforeUnmount(() => {
  if (timer) clearInterval(timer);
});
</script>

<template>
  <div class="schedules spider-page">
    <div class="hero">
      <div class="hero-left">
        <div class="brand">
          <span class="brand-mark">⏱️</span>
          <div>
            <h1>定时任务</h1>
            <p>Cron 调度 · 时区感知 · 优先级队列 · 30 秒自动刷新</p>
          </div>
        </div>
        <div class="chips">
          <span class="chip live"><i></i>任务 {{ rows.length }}</span>
          <span class="chip">启用 {{ enabledCount }}</span>
          <span class="chip">暂停 {{ rows.length - enabledCount }}</span>
          <span v-if="lastRefresh" class="chip">刷新于 {{ lastRefresh }}</span>
        </div>
      </div>
      <div class="hero-right">
        <Button class="ghost-btn" @click="goRuns">运行记录 →</Button>
        <Button class="ghost-btn" :loading="loading" @click="load()">刷新</Button>
        <Button class="primary-btn" @click="openCreate">新建定时任务</Button>
      </div>
    </div>

    <Card class="panel" :bordered="false">
      <Table
        :columns="columns"
        :data-source="rows"
        :loading="loading"
        :pagination="{ pageSize: 10, showSizeChanger: false, showTotal: (t: number) => `共 ${t} 个定时任务` }"
        :scroll="{ x: 1420 }"
        row-key="id"
        size="middle"
        class="dark-table"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'name'">
            <div class="name-cell">
              <span class="name">{{ record.name || '未命名任务' }}</span>
              <span class="name-sub mono">P{{ record.priority ?? 5 }} · {{ record.id.slice(0, 8) }}</span>
            </div>
          </template>
          <template v-else-if="column.key === 'project_id'">
            <span class="project">{{ projectLabel(record) }}</span>
          </template>
          <template v-else-if="column.key === 'cron'">
            <span class="cron">{{ record.cron || '—' }}</span>
          </template>
          <template v-else-if="column.key === 'timezone'">
            <span class="mono dim tz">{{ record.timezone || '—' }}</span>
          </template>
          <template v-else-if="column.key === 'enabled'">
            <Switch
              size="small"
              :checked="!!record.enabled"
              :loading="switchingId === record.id"
              @change="(checked: any) => toggleEnabled(record, !!checked)"
            />
          </template>
          <template v-else-if="column.key === 'next_run_at'">
            <span class="mono" :class="record.enabled ? 'next' : 'dim'">
              {{ record.enabled ? fmtTime(record.next_run_at) : '已暂停' }}
            </span>
          </template>
          <template v-else-if="column.key === 'last_run_at'">
            <span class="mono dim">{{ fmtTime(record.last_run_at) }}</span>
          </template>
          <template v-else-if="column.key === 'last_status'">
            <Tag v-if="record.last_status" :color="statusMap[record.last_status]?.color ?? 'default'">
              {{ statusMap[record.last_status]?.label ?? record.last_status }}
            </Tag>
            <span v-else class="dim">—</span>
          </template>
          <template v-else-if="column.key === 'run_count'">
            <span class="mono">{{ record.run_count ?? 0 }}</span>
          </template>
          <template v-else-if="column.key === 'actions'">
            <div class="row-actions">
              <Button
                type="link"
                size="small"
                :loading="runningId === record.id"
                @click="runNow(record)"
              >
                立即执行
              </Button>
              <Button type="link" size="small" @click="openEdit(record)">编辑</Button>
              <Button type="link" size="small" danger @click="removeSchedule(record)">删除</Button>
            </div>
          </template>
        </template>

        <template #emptyText>
          <Empty
            :description="loadError || '还没有定时任务，新建一个按周期采集吧'"
            :image="Empty.PRESENTED_IMAGE_SIMPLE"
          />
        </template>
      </Table>
    </Card>

    <Modal
      v-model:open="modalOpen"
      :title="modalTitle"
      :confirm-loading="saving"
      centered
      destroy-on-close
      ok-text="保存"
      cancel-text="取消"
      width="560px"
      @ok="save"
    >
      <div class="form">
        <div class="form-item">
          <label class="form-label">采集项目</label>
          <Select
            v-model:value="form.project_id"
            :disabled="!!editingId"
            :options="projectOptions"
            placeholder="选择采集项目"
            show-search
            option-filter-prop="label"
          />
          <span v-if="editingId" class="form-tip">项目归属不可修改，如需更换请新建任务</span>
        </div>

        <div class="form-item">
          <label class="form-label">任务名称</label>
          <Input v-model:value="form.name" placeholder="留空则自动使用「项目名 + 定时任务」" />
        </div>

        <div class="form-item">
          <label class="form-label">Cron 表达式</label>
          <Input
            v-model:value="form.cron"
            class="mono"
            placeholder="0 3 * * *"
            @blur="validateCron"
            @press-enter="validateCron"
          />
          <div class="templates">
            <button
              v-for="tpl in cronTemplates"
              :key="tpl.value"
              type="button"
              class="tpl"
              :class="{ active: form.cron === tpl.value }"
              @click="applyTemplate(tpl.value)"
            >
              <span class="tpl-label">{{ tpl.label }}</span>
              <span class="tpl-cron mono">{{ tpl.value }}</span>
            </button>
          </div>
          <div v-if="cronHint.state !== 'idle'" class="cron-hint" :class="cronHint.state">
            <span class="hint-dot"></span>{{ cronHint.text }}
          </div>
        </div>

        <div class="form-row">
          <div class="form-item">
            <label class="form-label">时区</label>
            <Select
              v-model:value="form.timezone"
              :options="timezones"
              @change="validateCron"
            />
          </div>
          <div class="form-item">
            <label class="form-label">优先级</label>
            <Select v-model:value="form.priority" :options="priorities" />
          </div>
        </div>

        <div class="form-note">
          调度器按 Cron 生成下次执行时间；优先级数值越小越先被 Worker 领取（P1 最高）。
        </div>
      </div>
    </Modal>
  </div>
</template>

<style scoped>
.schedules {
  padding: 4px 4px 24px;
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
  font-size: 24px;
  place-items: center;
  background: var(--sp-accent-soft);
  border: 1px solid var(--sp-border-strong);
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
  color: var(--sp-text-2);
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
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
}

.ghost-btn {
  color: var(--sp-text-2);
  background: var(--sp-surface-3);
  border: 1px solid var(--sp-border-strong);
  border-radius: 10px;
}

.ghost-btn:hover {
  color: var(--sp-accent);
  border-color: var(--sp-accent);
}

.primary-btn {
  font-weight: 600;
  color: var(--sp-surface);
  background: linear-gradient(120deg, var(--sp-accent), var(--sp-accent-2));
  border: none;
  border-radius: 10px;
  box-shadow: var(--sp-shadow);
}

.primary-btn:hover {
  color: var(--sp-surface);
  background: linear-gradient(120deg, var(--sp-accent-2), var(--sp-accent));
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

.dark-table :deep(.ant-table) {
  background: transparent;
}

.dark-table :deep(.ant-table-thead > tr > th) {
  font-size: 12px;
  color: var(--sp-muted);
  letter-spacing: 0.06em;
  background: var(--sp-surface-2);
  border-bottom: 1px solid var(--sp-border);
}

.dark-table :deep(.ant-table-tbody > tr > td) {
  font-size: 13px;
  color: var(--sp-text-2);
  background: transparent;
  border-bottom: 1px dashed var(--sp-border);
}

.dark-table :deep(.ant-table-tbody > tr:hover > td) {
  background: var(--sp-accent-soft) !important;
}

.dark-table :deep(.ant-pagination-item a),
.dark-table :deep(.ant-pagination-total-text) {
  color: var(--sp-muted);
}

.name-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.name {
  overflow: hidden;
  font-size: 13px;
  font-weight: 600;
  color: var(--sp-text);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.name-sub {
  font-size: 11px;
  color: var(--sp-muted-2);
}

.project {
  font-size: 12.5px;
  color: var(--sp-accent-2);
}

.cron {
  display: inline-block;
  padding: 2px 8px;
  font-family: ui-monospace, monospace;
  font-size: 12px;
  color: var(--sp-accent);
  background: var(--sp-accent-soft);
  border: 1px solid var(--sp-border-strong);
  border-radius: 8px;
}

.tz {
  font-size: 11.5px;
}

.next {
  color: var(--sp-accent-2);
}

.mono {
  font-family: ui-monospace, monospace;
}

.dim {
  color: var(--sp-muted);
}

.row-actions {
  display: flex;
  gap: 2px;
  align-items: center;
}

.form {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding-top: 6px;
}

.form-item {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.form-label {
  font-size: 12px;
  color: var(--sp-muted);
  letter-spacing: 0.06em;
}

.form-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.form-tip {
  font-size: 11px;
  color: var(--sp-muted-2);
}

.templates {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 2px;
}

.tpl {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 6px 10px;
  text-align: left;
  cursor: pointer;
  background: var(--sp-surface-2);
  border: 1px solid var(--sp-border);
  border-radius: 10px;
  transition: all 0.16s ease;
}

.tpl:hover {
  border-color: var(--sp-accent);
  box-shadow: var(--sp-shadow);
}

.tpl.active {
  background: var(--sp-accent-soft);
  border-color: var(--sp-accent);
}

.tpl-label {
  font-size: 11px;
  color: var(--sp-text-2);
}

.tpl-cron {
  font-size: 11px;
  color: var(--sp-accent-2);
}

.cron-hint {
  display: flex;
  gap: 8px;
  align-items: center;
  padding: 6px 10px;
  font-size: 12px;
  border-radius: 10px;
}

.cron-hint.ok {
  color: var(--sp-status-success);
  background: var(--sp-surface-2);
  border: 1px solid var(--sp-status-success);
}

.cron-hint.error {
  color: var(--sp-status-error);
  background: var(--sp-surface-2);
  border: 1px solid var(--sp-status-error);
}

.hint-dot {
  width: 6px;
  height: 6px;
  background: currentcolor;
  border-radius: 50%;
  box-shadow: 0 0 8px currentcolor;
}

.form-note {
  padding: 10px 12px;
  font-size: 11px;
  line-height: 1.7;
  color: var(--sp-muted-2);
  background: var(--sp-surface-2);
  border: 1px dashed var(--sp-border);
  border-radius: 10px;
}
</style>
