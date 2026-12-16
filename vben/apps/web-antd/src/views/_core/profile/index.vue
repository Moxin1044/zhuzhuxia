<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';

import { useRouter } from 'vue-router';

import {
  Button,
  Card,
  Descriptions,
  Empty,
  Input,
  message,
  Modal,
  Popconfirm,
  Select,
  Switch,
  Tabs,
  Tag,
} from 'ant-design-vue';

import { accountApi, preferenceApi } from '#/api/spider';
import { useAuthStore } from '#/store';

defineOptions({ name: 'Profile' });

const router = useRouter();
const authStore = useAuthStore();

const activeTab = ref('basic');

const profile = reactive<any>({
  username: '',
  display_name: '',
  email: '',
  role: '',
  tenant_name: '',
  created_at: '',
  last_login_at: '',
  quota: {},
});

const basic = reactive({ display_name: '', email: '' });
const savingBasic = ref(false);

const pwd = reactive({ old: '', next: '', confirm: '' });
const savingPwd = ref(false);

const tokens = ref<any[]>([]);
const tokenModal = ref(false);
const tokenName = ref('API Token');
const tokenDays = ref(90);
const tokenScopes = ref<string[]>(['projects:read', 'runs:read', 'schedules:read', 'data:read', 'tools:read']);
const tokenScopeOptions = [
  { label: '全部（不提升用户角色）', value: '*' },
  ...['projects', 'runs', 'schedules', 'data', 'tools', 'system'].flatMap(resource =>
    ['read', 'write'].map(action => ({ label: `${resource}:${action}`, value: `${resource}:${action}` }))),
];
const createdToken = ref('');
const creatingToken = ref(false);

const notify = reactive({ email: '', receiveRunResult: true });
const savingNotify = ref(false);

const roleLabel = computed(
  () =>
    ({
      owner: '所有者',
      admin: '管理员',
      operator: '操作员',
      viewer: '只读成员',
    })[profile.role as string] ?? profile.role,
);
const initial = computed(() => (profile.display_name || profile.username || 'U').slice(0, 1).toUpperCase());
const createdText = computed(() => fmt(profile.created_at));
const loginText = computed(() => fmt(profile.last_login_at));

function fmt(value: any) {
  if (!value) return '—';
  const text = String(value).replace('T', ' ').replace(/\.\d+/, '');
  return text.length > 19 ? text.slice(0, 19) : text;
}

async function loadProfile() {
  try {
    const res: any = await accountApi.getProfile();
    Object.assign(profile, res ?? {});
    basic.display_name = profile.display_name || profile.username;
    basic.email = profile.email || '';
    notify.email = profile.email || '';
  } catch {
    /* 拦截器已提示 */
  }
}

async function loadPreferences() {
  try {
    const res: any = await preferenceApi.get();
    const data = res?.preferences ?? {};
    notify.email = data.notify?.email ?? notify.email;
    notify.receiveRunResult = data.notify?.receiveRunResult ?? true;
  } catch {
    /* ignore */
  }
}

async function loadTokens() {
  try {
    const res: any = await accountApi.tokens();
    tokens.value = Array.isArray(res) ? res : (res?.items ?? []);
  } catch {
    tokens.value = [];
  }
}

async function saveBasic() {
  if (!basic.display_name.trim()) {
    message.warning('显示名不能为空');
    return;
  }
  savingBasic.value = true;
  try {
    await accountApi.updateProfile({
      display_name: basic.display_name.trim(),
      email: basic.email.trim(),
    });
    await loadProfile();
    await authStore.fetchUserInfo().catch(() => {});
    message.success('基本资料已保存');
  } catch {
    /* ignore */
  } finally {
    savingBasic.value = false;
  }
}

async function savePassword() {
  if (!pwd.old || !pwd.next) {
    message.warning('请填写旧密码与新密码');
    return;
  }
  if (pwd.next.length < 6) {
    message.warning('新密码至少 6 位');
    return;
  }
  if (pwd.next !== pwd.confirm) {
    message.warning('两次输入的新密码不一致');
    return;
  }
  savingPwd.value = true;
  try {
    await accountApi.changePassword(pwd.old, pwd.next);
    pwd.old = '';
    pwd.next = '';
    pwd.confirm = '';
    message.success('密码已更新，其他设备需重新登录');
  } catch {
    /* ignore */
  } finally {
    savingPwd.value = false;
  }
}

async function createToken() {
  if (!tokenScopes.value.length) {
    message.warning('请至少选择一项 API 权限');
    return;
  }
  if (!tokenName.value.trim()) {
    message.warning('请输入 Token 名称');
    return;
  }
  creatingToken.value = true;
  try {
    const res: any = await accountApi.createToken({
      name: tokenName.value.trim(),
      scopes: tokenScopes.value.includes('*') ? ['*'] : tokenScopes.value,
      expires_in_days: Number(tokenDays.value) || 90,
    });
    createdToken.value = res?.token ?? '';
    await loadTokens();
    message.success('Token 已创建，请立即复制保存');
  } catch {
    /* ignore */
  } finally {
    creatingToken.value = false;
  }
}

async function removeToken(id: string) {
  try {
    await accountApi.deleteToken(id);
    await loadTokens();
    message.success('Token 已删除');
  } catch {
    /* ignore */
  }
}

async function saveNotify() {
  savingNotify.value = true;
  try {
    await preferenceApi.save({
      notify: { email: notify.email.trim(), receiveRunResult: notify.receiveRunResult },
    });
    message.success('通知偏好已保存');
  } catch {
    /* ignore */
  } finally {
    savingNotify.value = false;
  }
}

function copyToken() {
  if (!createdToken.value) return;
  navigator.clipboard?.writeText(createdToken.value).then(
    () => message.success('已复制到剪贴板'),
    () => message.warning('复制失败，请手动选择'),
  );
}

onMounted(() => {
  loadProfile();
  loadPreferences();
  loadTokens();
});
</script>

<template>
  <div class="profile-page spider-page">
    <div class="hero">
      <div class="avatar">{{ initial }}</div>
      <div class="hero-main">
        <div class="name-line">
          <h1>{{ profile.display_name || profile.username || '账号' }}</h1>
          <Tag color="purple">{{ roleLabel }}</Tag>
          <Tag v-if="profile.tenant_name" color="blue">{{ profile.tenant_name }}</Tag>
        </div>
        <div class="meta">
          <span>@{{ profile.username }}</span>
          <span>注册于 {{ createdText }}</span>
          <span>最近登录 {{ loginText }}</span>
        </div>
      </div>
      <div class="hero-actions">
        <Button @click="router.push('/system/settings')">平台设置</Button>
        <Button @click="router.push('/system/notifications')">通知中心</Button>
      </div>
    </div>

    <Tabs v-model:active-key="activeTab" class="tabs">
      <Tabs.TabPane key="basic" tab="基本资料">
        <Card :bordered="false" class="panel" title="账号信息">
          <div class="form-grid">
            <div class="field">
              <label>用户名</label>
              <Input :value="profile.username" disabled />
            </div>
            <div class="field">
              <label>显示名</label>
              <Input v-model:value="basic.display_name" placeholder="界面与通知中展示的名字" />
            </div>
            <div class="field">
              <label>邮箱</label>
              <Input v-model:value="basic.email" placeholder="用于接收任务摘要" />
            </div>
            <div class="field">
              <label>角色</label>
              <Input :value="roleLabel" disabled />
            </div>
            <div class="field">
              <label>所属租户</label>
              <Input :value="profile.tenant_name" disabled />
            </div>
            <div class="field">
              <label>最近登录</label>
              <Input :value="loginText" disabled />
            </div>
          </div>
          <div class="actions">
            <Button type="primary" :loading="savingBasic" @click="saveBasic">保存资料</Button>
            <span class="hint">修改后立即生效，并同步到当前会话</span>
          </div>
        </Card>
      </Tabs.TabPane>

      <Tabs.TabPane key="security" tab="账号安全">
        <Card :bordered="false" class="panel" title="安全概览">
          <Descriptions :column="2" size="small" bordered>
            <Descriptions.Item label="登录密码"><Tag color="green">已设置</Tag></Descriptions.Item>
            <Descriptions.Item label="绑定邮箱">{{ profile.email || '未绑定' }}</Descriptions.Item>
            <Descriptions.Item label="账号角色">{{ roleLabel }}</Descriptions.Item>
            <Descriptions.Item label="租户">{{ profile.tenant_name }}</Descriptions.Item>
          </Descriptions>
          <div class="actions">
            <Button @click="router.push('/system/audit')">查看登录与操作审计</Button>
          </div>
        </Card>

        <Card :bordered="false" class="panel token-panel" title="API Token">
          <template #extra>
            <Button size="small" type="primary" @click="tokenModal = true">新建 Token</Button>
          </template>
          <div v-if="tokens.length === 0" class="empty">
            <Empty description="还没有 API Token，创建后可用于脚本与 CI 调用" />
          </div>
          <div v-for="item in tokens" :key="item.id" class="token-row">
            <div class="token-main">
              <span class="token-name">{{ item.name }}</span>
              <Tag>{{ item.prefix }}…</Tag>
              <span class="hint">过期：{{ fmt(item.expires_at) }}</span>
            </div>
            <div class="token-meta">
              <span class="hint">最近使用：{{ fmt(item.last_used_at) }}</span>
              <Popconfirm title="删除后使用该 Token 的脚本将失效，确认？" @confirm="removeToken(item.id)">
                <Button size="small" danger type="link">删除</Button>
              </Popconfirm>
            </div>
          </div>
        </Card>
      </Tabs.TabPane>

      <Tabs.TabPane key="password" tab="修改密码">
        <Card :bordered="false" class="panel" title="修改登录密码">
          <div class="form-grid narrow">
            <div class="field">
              <label>旧密码</label>
              <Input.Password v-model:value="pwd.old" autocomplete="current-password" placeholder="请输入当前密码" />
            </div>
            <div class="field">
              <label>新密码</label>
              <Input.Password v-model:value="pwd.next" autocomplete="new-password" placeholder="至少 6 位" />
            </div>
            <div class="field">
              <label>确认新密码</label>
              <Input.Password v-model:value="pwd.confirm" autocomplete="new-password" placeholder="再次输入新密码" />
            </div>
          </div>
          <div class="actions">
            <Button type="primary" :loading="savingPwd" @click="savePassword">更新密码</Button>
            <span class="hint">密码使用 scrypt 散列存储，修改后其他设备需重新登录</span>
          </div>
        </Card>
      </Tabs.TabPane>

      <Tabs.TabPane key="notice" tab="通知偏好">
        <Card :bordered="false" class="panel" title="任务通知">
          <div class="form-grid narrow">
            <div class="field">
              <label>通知邮箱</label>
              <Input v-model:value="notify.email" placeholder="接收任务摘要的邮箱" />
            </div>
            <div class="field switch-field">
              <label>接收运行结果邮件</label>
              <Switch v-model:checked="notify.receiveRunResult" />
            </div>
          </div>
          <div class="actions">
            <Button type="primary" :loading="savingNotify" @click="saveNotify">保存通知偏好</Button>
            <Button @click="router.push('/system/notifications')">打开通知中心</Button>
            <Button @click="router.push('/system/settings')">配置飞书机器人</Button>
          </div>
          <p class="hint block">
            飞书机器人的 Webhook 与订阅事件在「平台设置」中维护；这里只控制与当前账号绑定的邮箱通知偏好。
          </p>
        </Card>
      </Tabs.TabPane>
    </Tabs>

    <Modal
      v-model:open="tokenModal"
      title="新建 API Token"
      :footer="null"
      :mask-closable="false"
      @after-close="createdToken = ''"
    >
      <div class="field">
        <label>名称</label>
        <Input v-model:value="tokenName" placeholder="例如 CI 采集任务" />
      </div>
      <div class="field">
        <label>有效期（天）</label>
        <Input v-model:value="tokenDays" type="number" />
      </div>
      <div class="field">
        <label>API 权限范围</label>
        <Select v-model:value="tokenScopes" mode="multiple" :options="tokenScopeOptions" style="width: 100%" />
        <p class="hint">默认只读。触发运行选择 runs:write，调用工具选择 tools:write；权限仍受当前用户角色限制。</p>
      </div>
      <div class="actions">
        <Button type="primary" :loading="creatingToken" @click="createToken">创建</Button>
        <Button @click="tokenModal = false">关闭</Button>
      </div>
      <div v-if="createdToken" class="token-created">
        <p class="hint">Token 只显示一次，请立即复制：</p>
        <Input.TextArea :value="createdToken" :rows="2" readonly />
        <Button size="small" type="link" @click="copyToken">复制 Token</Button>
      </div>
    </Modal>
  </div>
</template>

<style scoped>
.profile-page {
  padding: 4px 4px 24px;
}

.hero {
  display: flex;
  flex-wrap: wrap;
  gap: 18px;
  align-items: center;
  padding: 22px 26px;
  margin-bottom: 16px;
  background: var(--sp-hero-bg);
  border: 1px solid var(--sp-hero-border);
  border-radius: 20px;
  box-shadow: var(--sp-shadow);
}

.avatar {
  display: grid;
  width: 64px;
  height: 64px;
  font-size: 26px;
  font-weight: 700;
  color: #fff;
  place-items: center;
  background: linear-gradient(140deg, var(--sp-accent), var(--sp-accent-2));
  border-radius: 50%;
  box-shadow: var(--sp-shadow);
}

.hero-main {
  flex: 1;
  min-width: 220px;
}

.name-line {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
}

.name-line h1 {
  margin: 0;
  font-size: 22px;
  color: var(--sp-text);
}

.meta {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  margin-top: 8px;
  font-size: 12px;
  color: var(--sp-muted);
}

.hero-actions {
  display: flex;
  gap: 8px;
}

.tabs {
  padding: 4px 2px;
}

.panel {
  background: var(--sp-surface);
  border: 1px solid var(--sp-border);
  border-radius: 16px;
  box-shadow: var(--sp-shadow);
}

.panel + .panel {
  margin-top: 14px;
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 4px 20px;
}

.form-grid.narrow {
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  max-width: 760px;
}

.field {
  margin-bottom: 14px;
}

.field label {
  display: block;
  margin-bottom: 6px;
  font-size: 12px;
  color: var(--sp-muted);
  letter-spacing: 0.04em;
}

.switch-field {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-right: 8px;
}

.switch-field label {
  margin-bottom: 0;
}

.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  margin-top: 4px;
}

.hint {
  font-size: 11px;
  color: var(--sp-muted);
}

.hint.block {
  display: block;
  margin-top: 14px;
  line-height: 1.7;
}

.empty {
  padding: 12px 0;
}

.token-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
  padding: 10px 6px;
  border-bottom: 1px dashed var(--sp-border);
}

.token-main {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
}

.token-name {
  font-weight: 600;
  color: var(--sp-text);
}

.token-meta {
  display: flex;
  gap: 10px;
  align-items: center;
}

.token-created {
  padding: 10px;
  margin-top: 14px;
  background: var(--sp-surface-2);
  border: 1px dashed var(--sp-border);
  border-radius: 10px;
}

:deep(.ant-tabs-tab) {
  color: var(--sp-muted);
}

:deep(.ant-tabs-tab-active .ant-tabs-tab-btn) {
  color: var(--sp-accent);
}

:deep(.ant-descriptions-item-label) {
  color: var(--sp-muted);
}

:deep(.ant-descriptions-item-content) {
  color: var(--sp-text);
}
</style>
