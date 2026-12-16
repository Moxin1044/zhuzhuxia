<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';

import {
  Button,
  Card,
  Drawer,
  Empty,
  Input,
  message,
  Modal,
  Select,
  Table,
  Tag,
  Tooltip,
} from 'ant-design-vue';

import { preferenceApi, projectApi, recordApi } from '#/api/spider';

defineOptions({ name: 'RecordList' });

const router = useRouter();

/* ------------------------------- 列表状态 ------------------------------- */
const projects = ref<any[]>([]);
const projectId = ref('');
const keyword = ref('');
const changeType = ref('');
const page = ref(1);
const pageSize = ref(20);
const total = ref(0);
const items = ref<any[]>([]);
const loading = ref(false);
const loadError = ref('');

/* ------------------------------- 导出状态 ------------------------------- */
const exportFormat = ref('csv');
const exporting = ref(false);

/* ------------------------------- 详情状态 ------------------------------- */
const drawerOpen = ref(false);
const detailLoading = ref(false);
const detail = ref<any>(null);
const revisions = ref<any[]>([]);
const activeId = ref('');

const changeOptions = [
  { label: '全部变更类型', value: '' },
  { label: '新增 · created', value: 'created' },
  { label: '更新 · updated', value: 'updated' },
  { label: '未变 · unchanged', value: 'unchanged' },
];

const formatOptions = [
  { label: 'CSV', value: 'csv' },
  { label: 'JSON', value: 'json' },
  { label: 'JSONL', value: 'jsonl' },
  { label: 'XLSX', value: 'xlsx' },
  { label: 'SQL 脚本', value: 'sql' },
  { label: 'SQLite 数据库', value: 'sqlite' },
];

const changeColor: Record<string, string> = {
  created: 'green',
  unchanged: 'default',
  updated: 'blue',
};

const changeLabel: Record<string, string> = {
  created: '新增',
  unchanged: '未变',
  updated: '更新',
};

const columns: any[] = [
  { dataIndex: 'source_url', ellipsis: true, key: 'source_url', title: '来源地址', width: 260 },
  { dataIndex: 'change_type', key: 'change_type', title: '变更', width: 92 },
  { dataIndex: 'version', key: 'version', title: '版本', width: 72 },
  { dataIndex: 'collected_at', key: 'collected_at', title: '采集时间', width: 168 },
  { dataIndex: 'data', key: 'data', title: '数据摘要', ellipsis: true },
  { key: 'actions', title: '操作', width: 96, fixed: 'right' },
];

const pagination = computed(() => ({
  current: page.value,
  pageSize: pageSize.value,
  pageSizeOptions: ['10', '20', '50', '100'],
  showSizeChanger: true,
  showTotal: (t: number) => `共 ${t} 条记录`,
  total: total.value,
}));

const projectName = computed(
  () => projects.value.find((p) => p.id === projectId.value)?.name ?? '未选择项目',
);

const detailRecord = computed(() => detail.value?.record ?? null);

const detailJson = computed(() => {
  const data = detailRecord.value?.data ?? {};
  try {
    return JSON.stringify(data, null, 2);
  } catch {
    return String(data);
  }
});

/* ------------------------------- 工具函数 ------------------------------- */
function fmtTime(value: any): string {
  if (!value) return '—';
  let text = String(value).trim();
  if (!text) return '—';
  text = text.replace('T', ' ');
  text = text.replace(/\.\d+/, '');
  text = text.replace(/(Z|[+-]\d{2}:?\d{2})$/, '');
  return text.slice(0, 19);
}

function digest(row: any): string {
  try {
    const text = JSON.stringify(row?.data ?? {});
    if (!text || text === '{}') return '{}';
    return text.length > 120 ? `${text.slice(0, 120)}…` : text;
  } catch {
    return '[无法序列化]';
  }
}

function fieldCount(row: any): number {
  const data = row?.data;
  if (!data || typeof data !== 'object') return 0;
  return Object.keys(data).length;
}

/* ------------------------------- 数据加载 ------------------------------- */
async function loadProjects() {
  try {
    const list = await projectApi.list();
    projects.value = list ?? [];
    if (!projectId.value && projects.value.length > 0) {
      projectId.value = projects.value[0]!.id;
    }
  } catch (error: any) {
    message.error(error?.message ?? '项目列表加载失败');
  }
}

async function load() {
  if (!projectId.value) {
    items.value = [];
    total.value = 0;
    return;
  }
  loading.value = true;
  loadError.value = '';
  try {
    const res = await recordApi.list(projectId.value, {
      change_type: changeType.value,
      keyword: keyword.value,
      page: page.value,
      page_size: pageSize.value,
    });
    items.value = res?.items ?? [];
    total.value = res?.total ?? 0;
  } catch (error: any) {
    items.value = [];
    total.value = 0;
    loadError.value = error?.message ?? '数据加载失败';
    message.error(loadError.value);
  } finally {
    loading.value = false;
  }
}

function search() {
  page.value = 1;
  load();
}

function resetFilters() {
  keyword.value = '';
  changeType.value = '';
  page.value = 1;
  load();
}

function onTableChange(pag: any) {
  page.value = pag?.current ?? 1;
  pageSize.value = pag?.pageSize ?? 20;
  load();
}

function onProjectChange(value: any) {
  projectId.value = String(value ?? '');
  page.value = 1;
  load();
}

/* ------------------------------- 详情抽屉 ------------------------------- */
async function openDrawer(record: any) {
  activeId.value = record?.id ?? '';
  drawerOpen.value = true;
  detailLoading.value = true;
  detail.value = null;
  revisions.value = [];
  try {
    const res = await recordApi.get(activeId.value);
    detail.value = res?.record ? res : res?.data ?? res;
    revisions.value = res?.revisions ?? [];
  } catch (error: any) {
    message.error(error?.message ?? '记录详情加载失败');
  } finally {
    detailLoading.value = false;
  }
}

function closeDrawer() {
  drawerOpen.value = false;
  detail.value = null;
  revisions.value = [];
  activeId.value = '';
}

/* ------------------------------- 删除 / 导出 ------------------------------- */
function removeRecord(record: any) {
  Modal.confirm({
    centered: true,
    content: `来源：${record?.source_url ?? '—'}`,
    okButtonProps: { danger: true },
    okText: '确认删除',
    cancelText: '取消',
    title: '删除这条数据记录？',
    onOk: async () => {
      try {
        await recordApi.remove(record.id);
        message.success('记录已删除');
        if (activeId.value === record.id) closeDrawer();
        // 当前页删空时回退一页
        if (items.value.length === 1 && page.value > 1) page.value -= 1;
        await load();
      } catch (error: any) {
        message.error(error?.message ?? '删除失败');
      }
    },
  });
}

async function doExport() {
  if (!projectId.value) {
    message.warning('请先选择项目');
    return;
  }
  exporting.value = true;
  try {
    const job = await recordApi.export(projectId.value, exportFormat.value);
    message.success(`导出任务已创建（${job?.format ?? exportFormat.value}），请到「导出中心」下载`);
  } catch (error: any) {
    message.error(error?.message ?? '导出失败');
  } finally {
    exporting.value = false;
  }
}

function gotoExports() {
  router.push('/data/exports');
}

function clearAll() {
  if (!projectId.value) {
    message.warning('先选一个采集项目');
    return;
  }
  Modal.confirm({
    title: `清空「${projectName.value}」的全部数据记录？`,
    content: `当前 ${total.value} 条记录会全部删除，删掉就找不回来了。`,
    okText: '清空',
    okType: 'danger',
    cancelText: '取消',
    async onOk() {
      const res: any = await recordApi.purgeAll(projectId.value);
      message.success(`已清空 ${res?.removed ?? 0} 条记录`);
      await load();
    },
  });
}

onMounted(async () => {
  // 账号偏好：表格默认每页条数
  try {
    const prefs: any = await preferenceApi.get();
    const size = Number(prefs?.preferences?.data?.pageSize ?? 0);
    if (size >= 10 && size <= 200) pageSize.value = size;
  } catch {
    /* 未登录时使用默认值 */
  }
  await loadProjects();
  await load();
});
</script>

<template>
  <div class="records spider-page">
    <div class="hero">
      <div class="hero-left">
        <div class="brand">
          <span class="brand-mark">🗂️</span>
          <div>
            <h1>数据记录</h1>
            <p>增量数据资产 · 统一数据模型 · 版本可追溯</p>
          </div>
        </div>
        <div class="chips">
          <span class="chip live"><i></i>{{ projectName }}</span>
          <span class="chip">共 {{ total }} 条</span>
          <span class="chip">当前页 {{ items.length }} 条</span>
        </div>
      </div>
      <div class="hero-right">
        <Button class="ghost-btn" :disabled="!projectId || total === 0" danger @click="clearAll">清空记录</Button>
        <Button class="ghost-btn" @click="gotoExports">导出中心 →</Button>
      </div>
    </div>

    <Card class="panel" :bordered="false">
      <div class="toolbar">
        <div class="toolbar-left">
          <Select
            :options="projects.map((p: any) => ({ label: p.name, value: p.id }))"
            :value="projectId || undefined"
            class="sel-project"
            placeholder="选择采集项目"
            show-search
            option-filter-prop="label"
            @change="onProjectChange"
          />
          <Input
            v-model:value="keyword"
            allow-clear
            class="inp-keyword"
            placeholder="搜索来源地址 / 唯一键"
            @press-enter="search"
          />
          <Select
            :options="changeOptions"
            :value="changeType"
            class="sel-change"
            @change="(v: any) => { changeType = String(v ?? ''); search(); }"
          />
          <Button class="primary-btn" @click="search">搜索</Button>
          <Button class="ghost-btn" @click="resetFilters">重置</Button>
        </div>
        <div class="toolbar-right">
          <Select :options="formatOptions" :value="exportFormat" class="sel-format" @change="(v: any) => (exportFormat = String(v))" />
          <Button class="primary-btn" :loading="exporting" @click="doExport">导出当前项目</Button>
        </div>
      </div>

      <Table
        :columns="columns"
        :data-source="items"
        :loading="loading"
        :pagination="pagination"
        :scroll="{ x: 1080 }"
        row-key="id"
        size="middle"
        class="dark-table"
        :custom-row="(record: any) => ({ onClick: () => openDrawer(record) })"
        @change="onTableChange"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'source_url'">
            <Tooltip :title="record.source_url">
              <span class="url">{{ record.source_url || '—' }}</span>
            </Tooltip>
          </template>
          <template v-else-if="column.key === 'change_type'">
            <Tag :color="changeColor[record.change_type] ?? 'default'">
              {{ changeLabel[record.change_type] ?? record.change_type ?? '—' }}
            </Tag>
          </template>
          <template v-else-if="column.key === 'version'">
            <span class="mono">v{{ record.version ?? 1 }}</span>
          </template>
          <template v-else-if="column.key === 'collected_at'">
            <span class="mono dim">{{ fmtTime(record.collected_at) }}</span>
          </template>
          <template v-else-if="column.key === 'data'">
            <Tooltip :title="digest(record)">
              <span class="digest">{{ digest(record) }}</span>
            </Tooltip>
            <span class="fields">{{ fieldCount(record) }} 字段</span>
          </template>
          <template v-else-if="column.key === 'actions'">
            <div class="row-actions" @click.stop>
              <Button type="link" size="small" @click="openDrawer(record)">详情</Button>
              <Button type="link" size="small" danger @click="removeRecord(record)">删除</Button>
            </div>
          </template>
        </template>

        <template #emptyText>
          <Empty
            :description="loadError || (projectId ? '暂无采集数据，先跑一次工作流吧' : '还没有选择项目')"
            :image="Empty.PRESENTED_IMAGE_SIMPLE"
          />
        </template>
      </Table>
    </Card>

    <Drawer
      :open="drawerOpen"
      :width="760"
      placement="right"
      class="record-drawer"
      title="记录详情 · Record Detail"
      @close="closeDrawer"
    >
      <div v-if="detailLoading" class="drawer-loading">加载中…</div>
      <template v-else-if="detailRecord">
        <div class="meta-grid">
          <div class="meta-item">
            <span class="meta-label">来源地址</span>
            <a class="meta-value link" :href="detailRecord.source_url" target="_blank" rel="noreferrer">
              {{ detailRecord.source_url || '—' }}
            </a>
          </div>
          <div class="meta-item">
            <span class="meta-label">变更类型</span>
            <span class="meta-value">
              <Tag :color="changeColor[detailRecord.change_type] ?? 'default'">
                {{ changeLabel[detailRecord.change_type] ?? detailRecord.change_type ?? '—' }}
              </Tag>
            </span>
          </div>
          <div class="meta-item">
            <span class="meta-label">版本</span>
            <span class="meta-value mono">v{{ detailRecord.version ?? 1 }}</span>
          </div>
          <div class="meta-item">
            <span class="meta-label">采集时间</span>
            <span class="meta-value mono">{{ fmtTime(detailRecord.collected_at) }}</span>
          </div>
          <div class="meta-item wide">
            <span class="meta-label">content_hash</span>
            <span class="meta-value mono hash">{{ detailRecord.content_hash || '—' }}</span>
          </div>
          <div class="meta-item wide">
            <span class="meta-label">unique_key</span>
            <span class="meta-value mono hash">{{ detailRecord.unique_key || '—' }}</span>
          </div>
          <div class="meta-item wide">
            <span class="meta-label">run_id</span>
            <span class="meta-value mono hash">{{ detailRecord.run_id || '—' }}</span>
          </div>
        </div>

        <div class="section-title">
          完整数据 JSON
          <span class="section-hint">data · {{ fieldCount(detailRecord) }} 个字段</span>
        </div>
        <pre class="json-box">{{ detailJson }}</pre>

        <div class="section-title">
          版本时间线
          <span class="section-hint">revisions · {{ revisions.length }} 条</span>
        </div>
        <div v-if="revisions.length === 0" class="timeline-empty">该记录仅有一个版本</div>
        <div v-else class="timeline">
          <div v-for="(rev, index) in revisions" :key="`${rev.version}-${index}`" class="timeline-item">
            <span class="dot" :class="rev.change_type"></span>
            <div class="timeline-body">
              <div class="timeline-head">
                <span class="mono version">v{{ rev.version }}</span>
                <Tag :color="changeColor[rev.change_type] ?? 'default'">
                  {{ changeLabel[rev.change_type] ?? rev.change_type ?? '—' }}
                </Tag>
                <span class="mono dim">{{ fmtTime(rev.collected_at) }}</span>
              </div>
              <div class="timeline-hash mono">hash: {{ (rev.content_hash || '').slice(0, 16) || '—' }}</div>
              <div class="timeline-url">{{ rev.source_url || '—' }}</div>
            </div>
          </div>
        </div>

        <div class="drawer-footer">
          <Button class="ghost-btn" @click="closeDrawer">关闭</Button>
          <Button danger @click="removeRecord(detailRecord)">删除此记录</Button>
        </div>
      </template>
      <Empty v-else description="记录不存在或已被删除" :image="Empty.PRESENTED_IMAGE_SIMPLE" />
    </Drawer>
  </div>
</template>

<style scoped>
.records {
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

.panel {
  background: var(--sp-surface);
  border: 1px solid var(--sp-border);
  border-radius: 16px;
  box-shadow: var(--sp-shadow);
}

.panel :deep(.ant-card-body) {
  padding: 16px 16px 8px;
}

.toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 14px;
}

.toolbar-left,
.toolbar-right {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.sel-project {
  min-width: 190px;
}

.inp-keyword {
  width: 230px;
}

.sel-change {
  min-width: 160px;
}

.sel-format {
  width: 96px;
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

.dark-table :deep(.ant-table-thead > tr > th) {
  font-size: 12px;
  letter-spacing: 0.06em;
}

.dark-table :deep(.ant-table-tbody > tr > td) {
  font-size: 13px;
}

.dark-table :deep(.ant-table-tbody > tr) {
  cursor: pointer;
}

.url {
  display: inline-block;
  max-width: 100%;
  overflow: hidden;
  font-size: 12.5px;
  color: var(--sp-accent-2);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.digest {
  display: inline-block;
  max-width: 100%;
  overflow: hidden;
  font-family: ui-monospace, monospace;
  font-size: 11.5px;
  color: var(--sp-muted);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.fields {
  margin-left: 8px;
  padding: 1px 6px;
  font-size: 10px;
  color: var(--sp-accent);
  background: var(--sp-accent-soft);
  border-radius: 999px;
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

.drawer-loading {
  padding: 40px 0;
  font-size: 13px;
  color: var(--sp-muted);
  text-align: center;
}

.meta-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 18px;
}

.meta-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  background: var(--sp-surface-2);
  border: 1px solid var(--sp-border);
  border-radius: 12px;
}

.meta-item.wide {
  grid-column: span 2;
}

.meta-label {
  font-size: 11px;
  color: var(--sp-muted-2);
  letter-spacing: 0.08em;
}

.meta-value {
  overflow: hidden;
  font-size: 13px;
  color: var(--sp-text);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.meta-value.link {
  color: var(--sp-accent-2);
  text-decoration: none;
}

.meta-value.hash {
  font-size: 12px;
  color: var(--sp-accent);
}

.section-title {
  display: flex;
  gap: 10px;
  align-items: baseline;
  margin: 18px 0 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--sp-text);
}

.section-hint {
  font-size: 11px;
  font-weight: 400;
  color: var(--sp-muted-2);
}

.json-box {
  max-height: 320px;
  padding: 14px 16px;
  overflow: auto;
  font-family: ui-monospace, monospace;
  font-size: 12px;
  line-height: 1.7;
  color: var(--sp-code-text);
  white-space: pre-wrap;
  word-break: break-all;
  background: var(--sp-code-bg);
  border: 1px solid var(--sp-border-strong);
  border-radius: 12px;
}

.timeline {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-left: 4px;
}

.timeline-item {
  position: relative;
  display: flex;
  gap: 12px;
  padding: 8px 0 8px 4px;
}

.timeline-item::before {
  position: absolute;
  top: 20px;
  bottom: -8px;
  left: 8px;
  width: 1px;
  content: '';
  background: var(--sp-border-strong);
}

.timeline-item:last-child::before {
  display: none;
}

.dot {
  z-index: 1;
  width: 9px;
  height: 9px;
  margin-top: 6px;
  background: var(--sp-status-idle);
  border-radius: 50%;
  box-shadow: 0 0 10px var(--sp-border-strong);
}

.dot.created {
  background: var(--sp-status-success);
  box-shadow: 0 0 10px var(--sp-status-success);
}

.dot.updated {
  background: var(--sp-status-running);
  box-shadow: 0 0 10px var(--sp-status-running);
}

.timeline-body {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.timeline-head {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  font-size: 12px;
  color: var(--sp-text);
}

.timeline-head .version {
  color: var(--sp-accent);
}

.timeline-hash,
.timeline-url {
  overflow: hidden;
  font-size: 11px;
  color: var(--sp-muted-2);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.timeline-empty {
  padding: 14px 0;
  font-size: 12px;
  color: var(--sp-muted);
}

.drawer-footer {
  display: flex;
  gap: 10px;
  justify-content: flex-end;
  padding-top: 20px;
  margin-top: 22px;
  border-top: 1px dashed var(--sp-border);
}
</style>
