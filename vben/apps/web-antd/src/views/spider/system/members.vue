<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';

import {
  Button,
  Card,
  Empty,
  Form,
  FormItem,
  Input,
  InputPassword,
  Modal,
  Popconfirm,
  Select,
  SelectOption,
  Table,
  Tag,
  message,
} from 'ant-design-vue';

import { userApi } from '#/api/spider';
import { requestClient } from '#/api/request';

defineOptions({ name: 'MemberList' });

/** 兼容后端直出 JSON 与 axios 原始响应两种返回 */
function unwrap(res: any) {
  if (res && typeof res === 'object' && 'config' in res && 'status' in res && 'data' in res) {
    return res.data;
  }
  return res;
}

const rows = ref<any[]>([]);
const loading = ref(false);
const keyword = ref('');

const createOpen = ref(false);
const creating = ref(false);
const roleBusy = ref('');
const form = reactive<any>({
  username: '',
  password: '',
  display_name: '',
  email: '',
  role: 'operator',
});

const roleColor: Record<string, string> = {
  admin: 'blue',
  operator: 'cyan',
  owner: 'purple',
  viewer: 'default',
};

const columns = [
  { dataIndex: 'username', key: 'username', title: '用户名', width: 180 },
  { dataIndex: 'display_name', key: 'display_name', title: '显示名', width: 160 },
  { dataIndex: 'email', key: 'email', title: '邮箱', ellipsis: true },
  { dataIndex: 'role', key: 'role', title: '角色', width: 170 },
  { dataIndex: 'is_active', key: 'is_active', title: '状态', width: 100 },
  { dataIndex: 'created_at', key: 'created_at', title: '创建时间', width: 180 },
  { key: 'action', title: '操作', width: 170, fixed: 'right' as const },
];

const filtered = computed(() => {
  const q = keyword.value.trim().toLowerCase();
  if (!q) return rows.value;
  return rows.value.filter((r) =>
    [r.username, r.display_name, r.email, r.role]
      .filter(Boolean)
      .some((v: string) => String(v).toLowerCase().includes(q)),
  );
});

const activeCount = computed(() => rows.value.filter((r) => r.is_active !== false).length);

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
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

async function load() {
  loading.value = true;
  try {
    const res: any = unwrap(await userApi.list());
    rows.value = res?.items ?? res ?? [];
    if (!Array.isArray(rows.value)) rows.value = [];
  } catch {
    rows.value = [];
  } finally {
    loading.value = false;
  }
}

function openCreate() {
  Object.assign(form, {
    username: '',
    password: '',
    display_name: '',
    email: '',
    role: 'operator',
  });
  createOpen.value = true;
}

async function submit() {
  if (!form.username || String(form.username).trim().length < 3) {
    message.warning('用户名至少 3 个字符');
    return;
  }
  if (!form.password || String(form.password).length < 6) {
    message.warning('密码至少 6 个字符');
    return;
  }
  creating.value = true;
  try {
    await userApi.create({
      username: String(form.username).trim(),
      password: form.password,
      display_name: form.display_name || String(form.username).trim(),
      email: form.email || '',
      role: form.role,
    });
    message.success('成员已创建');
    createOpen.value = false;
    await load();
  } catch {
    /* 错误已由请求拦截器提示 */
  } finally {
    creating.value = false;
  }
}

/* 该工作区的 RequestClient 没有 patch 方法，这里做一次能力探测后回退到通用 request */
function updateUser(id: string, data: any) {
  const client: any = requestClient;
  if (typeof client.patch === 'function') return userApi.update(id, data);
  return client.request(`/users/${id}`, { data, method: 'PATCH' });
}

async function changeRole(record: any, role: any) {
  if (!role || role === record.role) return;
  roleBusy.value = `${record.id}:role`;
  try {
    await updateUser(record.id, { role });
    message.success('角色已更新');
    await load();
  } catch {
    /* 错误已由请求拦截器提示 */
  } finally {
    roleBusy.value = '';
  }
}

async function disable(record: any) {
  try {
    await userApi.disable(record.id);
    message.success('已停用该成员');
    await load();
  } catch {
    /* 错误已由请求拦截器提示 */
  }
}

async function enable(record: any) {
  try {
    await updateUser(record.id, { is_active: true });
    message.success('已启用该成员');
    await load();
  } catch {
    /* 错误已由请求拦截器提示 */
  }
}

onMounted(() => {
  load();
});
</script>

<template>
  <div class="members spider-page">
    <div class="head">
      <div class="head-left">
        <h1>团队成员</h1>
        <p>租户内账号与角色 · admin / operator / viewer · 停用后立即失效</p>
      </div>
      <div class="head-right">
        <div class="stat">
          <span>成员</span>
          <b>{{ rows.length }}</b>
        </div>
        <div class="stat">
          <span>启用中</span>
          <b class="ok">{{ activeCount }}</b>
        </div>
        <Button type="primary" @click="openCreate">新建成员</Button>
      </div>
    </div>

    <Card class="panel" :bordered="false">
      <div class="toolbar">
        <Input v-model:value="keyword" class="filter" placeholder="搜索用户名 / 显示名 / 邮箱" allow-clear />
        <Button size="small" type="link" :loading="loading" @click="load">刷新</Button>
      </div>

      <Table
        :columns="columns"
        :data-source="filtered"
        :loading="loading"
        :pagination="false"
        :scroll="{ x: 1000 }"
        row-key="id"
        size="middle"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'username'">
            <div class="user-cell">
              <span class="avatar">{{ String(record.display_name || record.username || '?').slice(0, 1).toUpperCase() }}</span>
              <span class="user-name">{{ record.username }}</span>
            </div>
          </template>
          <template v-else-if="column.key === 'display_name'">
            <span class="cell-main">{{ record.display_name || '—' }}</span>
          </template>
          <template v-else-if="column.key === 'email'">
            <span class="cell-sub">{{ record.email || '—' }}</span>
          </template>
          <template v-else-if="column.key === 'role'">
            <div class="role-cell">
              <Tag :color="roleColor[record.role] ?? 'default'">{{ record.role }}</Tag>
              <Select
                :value="record.role"
                size="small"
                class="role-select"
                :loading="roleBusy === `${record.id}:role`"
                :disabled="record.role === 'owner'"
                @change="(value) => changeRole(record, value)"
              >
                <SelectOption value="admin">admin</SelectOption>
                <SelectOption value="operator">operator</SelectOption>
                <SelectOption value="viewer">viewer</SelectOption>
              </Select>
            </div>
          </template>
          <template v-else-if="column.key === 'is_active'">
            <Tag :color="record.is_active === false ? 'default' : 'green'">
              {{ record.is_active === false ? '已停用' : '正常' }}
            </Tag>
          </template>
          <template v-else-if="column.key === 'created_at'">
            <span class="cell-sub mono">{{ formatTime(record.created_at) }}</span>
          </template>
          <template v-else-if="column.key === 'action'">
            <div class="actions">
              <Popconfirm
                v-if="record.is_active !== false"
                title="停用后该账号将无法登录，确认停用？"
                ok-text="停用"
                cancel-text="取消"
                @confirm="disable(record)"
              >
                <Button size="small" danger>停用</Button>
              </Popconfirm>
              <Button v-else size="small" @click="enable(record)">启用</Button>
            </div>
          </template>
        </template>
        <template #emptyText>
          <Empty description="还没有团队成员" />
        </template>
      </Table>
    </Card>

    <Modal
      v-model:open="createOpen"
      title="新建成员"
      :confirm-loading="creating"
      ok-text="创建"
      cancel-text="取消"
      @ok="submit"
    >
      <Form layout="vertical" :model="form">
        <FormItem label="用户名" required>
          <Input v-model:value="form.username" placeholder="登录名，至少 3 个字符" />
        </FormItem>
        <FormItem label="密码" required>
          <InputPassword v-model:value="form.password" placeholder="至少 6 个字符" />
        </FormItem>
        <FormItem label="显示名">
          <Input v-model:value="form.display_name" placeholder="可选，默认与用户名一致" />
        </FormItem>
        <FormItem label="邮箱">
          <Input v-model:value="form.email" placeholder="name@example.com" />
        </FormItem>
        <FormItem label="角色">
          <Select v-model:value="form.role">
            <SelectOption value="admin">admin · 管理员</SelectOption>
            <SelectOption value="operator">operator · 操作员</SelectOption>
            <SelectOption value="viewer">viewer · 只读</SelectOption>
          </Select>
        </FormItem>
      </Form>
    </Modal>
  </div>
</template>

<style scoped>
.members {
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

.panel {
  background: var(--sp-surface);
  border: 1px solid var(--sp-border);
  border-radius: 16px;
  box-shadow: var(--sp-shadow);
}

.toolbar {
  display: flex;
  gap: 10px;
  align-items: center;
  margin-bottom: 12px;
}

.filter {
  width: 300px;
}

.user-cell {
  display: flex;
  gap: 10px;
  align-items: center;
}

.avatar {
  display: grid;
  width: 26px;
  height: 26px;
  font-size: 12px;
  font-weight: 700;
  color: var(--sp-accent);
  place-items: center;
  background: var(--sp-accent-soft);
  border: 1px solid var(--sp-border-strong);
  border-radius: 8px;
}

.user-name {
  font-size: 12px;
  font-weight: 600;
  color: var(--sp-text);
}

.role-cell {
  display: flex;
  gap: 8px;
  align-items: center;
}

.role-select {
  width: 108px;
}

.actions {
  display: flex;
  gap: 8px;
}

.cell-main {
  font-size: 12px;
  color: var(--sp-text);
}

.cell-sub {
  font-size: 11px;
  color: var(--sp-muted);
}

.mono {
  font-family: ui-monospace, monospace;
}

.members :deep(.ant-table) {
  background: transparent;
}

.members :deep(.ant-table-thead > tr > th) {
  font-size: 12px;
  color: var(--sp-muted);
  background: var(--sp-surface-2);
  border-bottom: 1px solid var(--sp-border);
}

.members :deep(.ant-table-tbody > tr > td) {
  font-size: 12px;
  color: var(--sp-text-2);
  border-bottom: 1px dashed var(--sp-border);
}

.members :deep(.ant-table-tbody > tr:hover > td) {
  background: var(--sp-accent-soft) !important;
}

.members :deep(.ant-empty-description) {
  color: var(--sp-muted);
}
</style>
