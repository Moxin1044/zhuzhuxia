<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';
import { useRouter } from 'vue-router';

import {
  Button,
  Card,
  Col,
  Empty,
  Form,
  Input,
  message,
  Modal,
  Popconfirm,
  Row,
  Select,
  Spin,
  Tag,
  Textarea,
} from 'ant-design-vue';

import { projectApi, runApi } from '#/api/spider';

defineOptions({ name: 'ProjectList' });

const router = useRouter();

const projects = ref<any[]>([]);
const loading = ref(false);
const saving = ref(false);
const runningId = ref('');
const removingId = ref('');
const keyword = ref('');

const createOpen = ref(false);
const editOpen = ref(false);

const createRef = ref<any>();
const editRef = ref<any>();

const createForm = reactive({
  name: '',
  description: '',
  engine: 'http',
  start_url: '',
});

const editForm = reactive({
  id: '',
  name: '',
  description: '',
});

const rules = {
  name: [{ type: 'string' as const, required: true, message: '请填写项目名称', trigger: 'blur' as const }],
};

const ENGINES = [
  { value: 'http', label: 'HTTP 引擎（httpx + 解析）', color: 'blue' },
  { value: 'browser', label: '浏览器引擎（Playwright）', color: 'purple' },
  { value: 'scrapy', label: 'Scrapy 引擎（分布式爬虫）', color: 'cyan' },
  { value: 'plugin', label: '插件引擎（自定义脚本）', color: 'gold' },
];

const engineOptions = ENGINES.map((e) => ({ value: e.value, label: e.label }));

const statusColor: Record<string, string> = {
  active: 'green',
  archived: 'default',
  draft: 'blue',
  paused: 'orange',
};

const statusLabel: Record<string, string> = {
  active: '进行中',
  archived: '已归档',
  draft: '草稿',
  paused: '已暂停',
};

const filteredProjects = computed(() => {
  const key = keyword.value.trim().toLowerCase();
  if (!key) return projects.value;
  return projects.value.filter((p) => {
    return (
      String(p.name ?? '').toLowerCase().includes(key) ||
      String(p.description ?? '').toLowerCase().includes(key) ||
      String(p.engine ?? '').toLowerCase().includes(key)
    );
  });
});

const activeCount = computed(() => projects.value.filter((p) => p.status === 'active').length);

function engineMeta(engine: string) {
  return ENGINES.find((e) => e.value === engine) ?? { value: engine, label: engine || '未指定', color: 'default' };
}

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

function fmtAgo(value?: string) {
  const date = toDate(value);
  if (!date) return '-';
  const diff = Date.now() - date.getTime();
  if (diff < 60_000) return '刚刚';
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`;
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} 小时前`;
  if (diff < 2_592_000_000) return `${Math.floor(diff / 86_400_000)} 天前`;
  return date.toLocaleDateString('zh-CN');
}

async function load() {
  loading.value = true;
  try {
    const list = await projectApi.list();
    projects.value = Array.isArray(list) ? list : (list as any)?.items ?? [];
  } catch (error: any) {
    projects.value = [];
    message.error(error?.message ?? '加载项目列表失败');
  } finally {
    loading.value = false;
  }
}

function resetCreate() {
  createForm.name = '';
  createForm.description = '';
  createForm.engine = 'http';
  createForm.start_url = '';
  createRef.value?.clearValidate?.();
}

function openCreate() {
  resetCreate();
  createOpen.value = true;
}

async function submitCreate() {
  try {
    await createRef.value?.validate();
  } catch {
    return;
  }
  if (!createForm.name.trim()) {
    message.warning('请填写项目名称');
    return;
  }
  saving.value = true;
  try {
    const payload: any = {
      name: createForm.name.trim(),
      description: createForm.description.trim(),
      engine: createForm.engine,
    };
    if (createForm.start_url.trim()) {
      payload.config = { start_url: createForm.start_url.trim() };
    }
    await projectApi.create(payload);
    message.success('项目已创建');
    createOpen.value = false;
    resetCreate();
    await load();
  } catch (error: any) {
    message.error(error?.message ?? '创建项目失败');
  } finally {
    saving.value = false;
  }
}

function openEdit(project: any) {
  editForm.id = project.id;
  editForm.name = project.name ?? '';
  editForm.description = project.description ?? '';
  editOpen.value = true;
}

async function submitEdit() {
  try {
    await editRef.value?.validate();
  } catch {
    return;
  }
  if (!editForm.name.trim()) {
    message.warning('请填写项目名称');
    return;
  }
  saving.value = true;
  try {
    await projectApi.update(editForm.id, {
      name: editForm.name.trim(),
      description: editForm.description.trim(),
    });
    message.success('项目已更新');
    editOpen.value = false;
    await load();
  } catch (error: any) {
    message.error(error?.message ?? '更新项目失败');
  } finally {
    saving.value = false;
  }
}

async function removeProject(project: any) {
  removingId.value = project.id;
  try {
    await projectApi.remove(project.id);
    message.success(`已删除项目「${project.name}」`);
    await load();
  } catch (error: any) {
    message.error(error?.message ?? '删除项目失败');
  } finally {
    removingId.value = '';
  }
}

const runModalOpen = ref(false);
const runParamsText = ref('');
const runTarget = ref<any>(null);

function openRunParams(project: any) {
  runTarget.value = project;
  runParamsText.value = '';
  runModalOpen.value = true;
}

async function confirmRun() {
  let params: any = {};
  const text = runParamsText.value.trim();
  if (text) {
    try {
      params = JSON.parse(text);
    } catch {
      message.error('参数不是合法 JSON');
      return;
    }
  }
  runModalOpen.value = false;
  await runNow({ ...runTarget.value, __params: params });
}

async function runNow(project: any) {
  runningId.value = project.id;
  const params = project?.__params || {};
  try {
    const run: any = await runApi.create(project.id, { params: Object.keys(params).length ? params : undefined });
    const runId = run?.id ? String(run.id).slice(0, 8) : '';
    message.success(runId ? `已提交运行，任务 ${runId}` : '已提交运行');
  } catch (error: any) {
    message.error(error?.message ?? '触发运行失败');
  } finally {
    runningId.value = '';
  }
}

function openWorkflow(project: any) {
  router.push(`/spider/projects/${project.id}`);
}

onMounted(() => {
  load();
});
</script>

<template>
  <div class="projects-page spider-page">
    <div class="hero">
      <div class="hero-left">
        <div class="brand">
          <span class="brand-mark">🗂️</span>
          <div>
            <h1>采集项目</h1>
            <p>项目是采集的基本单元 · 引擎选择 · 工作流编排 · 运行与数据资产都挂在项目下</p>
          </div>
        </div>
        <div class="chips">
          <span class="chip">共 {{ projects.length }} 个项目</span>
          <span class="chip live">{{ activeCount }} 个进行中</span>
          <span class="chip" v-if="keyword.trim()">筛出 {{ filteredProjects.length }} 个</span>
        </div>
      </div>
      <div class="hero-right">
        <Input
          v-model:value="keyword"
          class="search"
          allow-clear
          placeholder="按名称 / 描述 / 引擎搜索"
        />
        <button class="cta" @click="openCreate">+ 新建项目</button>
      </div>
    </div>

    <Spin :spinning="loading">
      <div v-if="!loading && filteredProjects.length === 0" class="empty-panel">
        <Empty :description="keyword.trim() ? '没有匹配的项目，换个关键词试试' : '还没有采集项目，先新建一个吧'">
          <Button type="primary" @click="openCreate">新建项目</Button>
        </Empty>
      </div>

      <Row v-else :gutter="[16, 16]">
        <Col v-for="project in filteredProjects" :key="project.id" :xs="24" :sm="12" :xl="8" :xxl="6">
          <Card class="project-card" :bordered="false">
            <div class="card-top">
              <div class="card-title">
                <span class="name" :title="project.name">{{ project.name }}</span>
                <span class="pid" :title="project.id">{{ shortId(project.id) }}</span>
              </div>
              <div class="card-tags">
                <Tag :color="statusColor[project.status] ?? 'default'">{{ statusLabel[project.status] ?? project.status ?? '未知' }}</Tag>
                <Tag :color="engineMeta(project.engine).color">{{ project.engine || 'http' }}</Tag>
              </div>
            </div>

            <p class="desc">{{ project.description || '暂无描述' }}</p>

            <div class="card-meta">
              <span :title="fmtTime(project.updated_at)">更新 {{ fmtAgo(project.updated_at) }}</span>
              <span v-if="project.config?.start_url" class="url" :title="project.config.start_url">
                {{ project.config.start_url }}
              </span>
            </div>

            <div class="card-actions">
              <Button type="primary" size="small" @click="openWorkflow(project)">进入编排</Button>
              <Button
                size="small"
                :loading="runningId === project.id"
                @click="openRunParams(project)"
              >
                立即运行
              </Button>
              <Button size="small" @click="openEdit(project)">编辑</Button>
              <Popconfirm
                title="删除该采集项目？"
                description="项目的运行记录与工作流会一并移除，该操作不可撤销。"
                ok-text="删除"
                cancel-text="再想想"
                @confirm="removeProject(project)"
              >
                <Button size="small" danger :loading="removingId === project.id">删除</Button>
              </Popconfirm>
            </div>
          </Card>
        </Col>
      </Row>
    </Spin>

    <Modal
      v-model:open="createOpen"
      title="新建采集项目"
      :width="560"
      :confirm-loading="saving"
      ok-text="创建项目"
      cancel-text="取消"
      destroy-on-close
      @ok="submitCreate"
    >
      <Form ref="createRef" class="modal-form" :model="createForm" :rules="rules" layout="vertical">
        <Form.Item label="项目名称" name="name">
          <Input v-model:value="createForm.name" placeholder="例如：豆瓣图书 Top250" allow-clear />
        </Form.Item>
        <Form.Item label="项目描述" name="description">
          <Input.TextArea
            v-model:value="createForm.description"
            :rows="3"
            placeholder="这个项目采集什么数据、给谁用"
            allow-clear
          />
        </Form.Item>
        <Form.Item label="采集引擎" name="engine">
          <Select v-model:value="createForm.engine" :options="engineOptions" />
        </Form.Item>
        <Form.Item label="起始 URL（可选）" name="start_url">
          <Input v-model:value="createForm.start_url" placeholder="https://books.toscrape.com/" allow-clear />
        </Form.Item>
      </Form>
    </Modal>

    <Modal
      v-model:open="editOpen"
      title="编辑项目信息"
      :width="520"
      :confirm-loading="saving"
      ok-text="保存"
      cancel-text="取消"
      destroy-on-close
      @ok="submitEdit"
    >
      <Form ref="editRef" class="modal-form" :model="editForm" :rules="rules" layout="vertical">
        <Form.Item label="项目名称" name="name">
          <Input v-model:value="editForm.name" allow-clear />
        </Form.Item>
        <Form.Item label="项目描述" name="description">
          <Input.TextArea v-model:value="editForm.description" :rows="4" allow-clear />
        </Form.Item>
        <div class="edit-hint">项目 ID：{{ shortId(editForm.id) }} · 引擎与起始 URL 请在编排页调整</div>
      </Form>
    </Modal>
  </div>

    <Modal
      v-model:open="runModalOpen"
      title="运行参数"
      ok-text="运行"
      cancel-text="取消"
      @ok="confirmRun"
    >
      <p style="color: #888; font-size: 12px; margin-bottom: 8px">
        传给工作流的 params（JSON，可留空）。例如 {&quot;urls&quot;: &quot;https://example.com/d/12345&quot;}
      </p>
      <Textarea v-model:value="runParamsText" :rows="6" placeholder='{"urls": "https://example.com/d/12345"}' />
    </Modal>
</template>

<style scoped>
.projects-page {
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

.hero-right {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
}

.search {
  width: 210px;
  background: var(--sp-chip-bg);
  border-radius: 10px;
}

.cta {
  padding: 10px 20px;
  font-size: 13px;
  font-weight: 600;
  color: var(--sp-bg);
  cursor: pointer;
  background: linear-gradient(120deg, var(--sp-accent), var(--sp-accent-2));
  border: none;
  border-radius: 12px;
  box-shadow: var(--sp-shadow);
  transition: transform 0.18s ease;
}

.cta:hover {
  transform: translateY(-2px);
}

.empty-panel {
  padding: 64px 0;
  background: var(--sp-surface);
  border: 1px dashed var(--sp-border-strong);
  border-radius: 16px;
}

.project-card {
  height: 100%;
  overflow: hidden;
  background: var(--sp-surface);
  border: 1px solid var(--sp-border);
  border-radius: 16px;
  box-shadow: var(--sp-shadow);
  transition:
    transform 0.18s ease,
    border-color 0.18s ease,
    box-shadow 0.18s ease;
}

.project-card:hover {
  border-color: var(--sp-border-strong);
  box-shadow: var(--sp-shadow-strong);
  transform: translateY(-3px);
}

.project-card :deep(.ant-card-body) {
  display: flex;
  flex-direction: column;
  gap: 10px;
  height: 100%;
  padding: 18px 18px 14px;
}

.card-top {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.card-title {
  display: flex;
  gap: 8px;
  align-items: baseline;
  justify-content: space-between;
}

.name {
  overflow: hidden;
  font-size: 15px;
  font-weight: 650;
  color: var(--sp-text);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pid {
  flex: none;
  font-family: ui-monospace, monospace;
  font-size: 11px;
  color: var(--sp-accent);
}

.card-tags {
  display: flex;
  gap: 6px;
  align-items: center;
}

.desc {
  display: -webkit-box;
  min-height: 34px;
  margin: 0;
  overflow: hidden;
  font-size: 12px;
  line-height: 18px;
  color: var(--sp-muted);
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}

.card-meta {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 11px;
  color: var(--sp-muted-2);
  border-top: 1px dashed var(--sp-border);
  padding-top: 10px;
}

.card-meta .url {
  overflow: hidden;
  color: var(--sp-accent-2);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.card-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: auto;
  padding-top: 4px;
}

.modal-form :deep(.ant-form-item) {
  margin-bottom: 14px;
}

.edit-hint {
  font-size: 11px;
  color: var(--sp-muted);
}

:deep(.ant-empty-description) {
  color: var(--sp-muted);
}
</style>
