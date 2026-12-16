<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';
import { useRouter } from 'vue-router';

import {
  Button,
  Card,
  Checkbox,
  Empty,
  Input,
  InputNumber,
  Segmented,
  Select,
  Spin,
  Switch,
  Tag,
  message,
} from 'ant-design-vue';

import { accountApi, notificationApi, preferenceApi, systemApi, tenantApi } from '#/api/spider';
import { useAuthStore } from '#/store';
import GeoOriginSettings from '../geo/origin-settings.vue';
import {
  applyUserPreferences,
  resetUserPreferences,
  snapshotPreferences,
} from '#/utils/preferences-sync';

defineOptions({ name: 'SystemSettings' });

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
];

const loading = ref(false);
const settings = ref<Record<string, any>>({});
const ocrInfo = ref<any>({ available: {}, default: 'auto' });
const quota = ref<any>({ limits: {}, usage: {} });
const saving = ref('');
const updatedAt = ref('');

const feishu = reactive<any>({
  webhook: '',
  secret: '',
  enabled: true,
  events: [] as string[],
  testText: '珠珠侠 · 测试消息',
});

const smtp = reactive<any>({
  enabled: false,
  host: '',
  port: 587,
  security: 'starttls',
  username: '',
  password: '',
  passwordSet: false,
  from_addr: '',
  from_name: '珠珠侠',
  to: [] as string[],
  events: [] as string[],
  testText: '珠珠侠 · SMTP 测试邮件',
});
const smtpTesting = ref(false);
const smtpResult = ref<any>(null);

const securityOptions = [
  { label: 'SSL（465）', value: 'ssl' },
  { label: 'STARTTLS（587）', value: 'starttls' },
  { label: '不加密', value: 'none' },
];
const eventOptions = ref<{ label: string; value: string }[]>([...FALLBACK_EVENTS]);
const defaultEvents = ref<string[]>([]);
const ocr = reactive<any>({ engine: 'auto' });
const security = reactive<any>({
  ssrf_block_private: true,
  respect_robots: true,
  max_redirects: 5,
});

const testing = ref(false);
const notifyResult = ref<any>(null);

const fileInput = ref<HTMLInputElement | null>(null);
const ocrImage = ref('');
const ocrImageName = ref('');
const ocrBusy = ref(false);
const ocrResult = ref<any>(null);

const checkUrlInput = ref('https://example.com/');
const checkingUrl = ref(false);
const urlResult = ref<any>(null);

const engineOptions = [
  { label: 'auto', value: 'auto' },
  { label: 'ddddocr', value: 'ddddocr' },
  { label: 'pyocrcaptcha', value: 'pyocrcaptcha' },
];

const engines = computed(() => {
  const available = ocrInfo.value?.available ?? {};
  return Object.entries(available).map(([name, ok]) => ({ name, ok: Boolean(ok) }));
});

const anyEngine = computed(
  () => engines.value.some((e) => e.ok) || Boolean(ocrInfo.value?.any),
);

const allEventValues = computed(() => eventOptions.value.map((e) => e.value));

const allEventsChecked = computed(
  () => allEventValues.value.length > 0 && feishu.events.length === allEventValues.value.length,
);

const webhookConfigured = computed(() => Boolean(String(feishu.webhook ?? '').trim()));

const limitRows = computed(() =>
  [...Object.entries(quota.value?.limits ?? {}), ...(quota.value?.unlimited ?? []).map((key: string) => [key, '不限数量'])].map(([key, value]) => ({
    key,
    label: quotaLabel(key),
    value,
  })),
);

const usageRows = computed(() =>
  Object.entries(quota.value?.usage ?? {}).map(([key, value]) => ({
    key,
    label: quotaLabel(key),
    value,
  })),
);

function quotaLabel(key: string) {
  const map: Record<string, string> = {
    max_projects: '项目数',
    max_records: '数据记录',
    max_runs: '每日运行',
    max_users: '成员数',
    projects: '项目数',
    records: '数据记录',
    runs: '运行数',
    users: '成员数',
    tenants: '租户数',
    tasks: '任务数',
  };
  return map[key] ?? key;
}

async function load() {
  loading.value = true;
  const [eventsRes, settingRes, engineRes, quotaRes] = await Promise.allSettled([
    notificationApi.events(),
    systemApi.settings(),
    systemApi.ocrEngines(),
    tenantApi.quota(),
  ]);
  if (eventsRes.status === 'fulfilled') {
    const data: any = unwrap(eventsRes.value) ?? {};
    const list = Array.isArray(data?.events) ? data.events : [];
    eventOptions.value = list.length ? list : [...FALLBACK_EVENTS];
    defaultEvents.value = Array.isArray(data?.defaults) && data.defaults.length
      ? data.defaults
      : eventOptions.value.map((e: any) => e.value);
  } else {
    eventOptions.value = [...FALLBACK_EVENTS];
    defaultEvents.value = FALLBACK_EVENTS.map((e) => e.value);
  }
  if (settingRes.status === 'fulfilled') {
    settings.value = unwrap(settingRes.value) ?? {};
    applySettings(settings.value);
  }
  if (engineRes.status === 'fulfilled') {
    ocrInfo.value = unwrap(engineRes.value) ?? { available: {}, default: 'auto' };
    if (!ocr.engine || ocr.engine === 'auto') {
      ocr.engine = ocrInfo.value?.default ?? 'auto';
    }
  }
  if (quotaRes.status === 'fulfilled') {
    quota.value = unwrap(quotaRes.value) ?? { limits: {}, usage: {} };
  }
  updatedAt.value = new Date().toLocaleTimeString('zh-CN');
  loading.value = false;
}

function applySettings(data: Record<string, any>) {
  const f = data?.['notify.feishu'] ?? {};
  feishu.webhook = f.webhook ?? '';
  feishu.secret = f.secret ?? '';
  feishu.enabled = f.enabled ?? true;
  // 未配置过订阅事件时默认全选
  feishu.events = Array.isArray(f.events) && f.events.length
    ? [...f.events]
    : [...(defaultEvents.value.length ? defaultEvents.value : allEventValues.value)];
  // 历史配置里可能存在不在选项表中的事件，补一个选项以便展示（test 为测试事件，不展示）
  for (const value of [...feishu.events, ...smtp.events]) {
    if (value === 'test') continue;
    if (!eventOptions.value.some((e) => e.value === value)) {
      eventOptions.value = [...eventOptions.value, { label: value, value }];
    }
  }

  const o = data?.['ocr.engine'] ?? {};
  ocr.engine = o.engine ?? 'auto';

  const m = data?.['notify.smtp'] ?? {};
  smtp.enabled = Boolean(m.enabled);
  smtp.host = m.host ?? '';
  smtp.port = m.port ?? 587;
  smtp.security = m.security ?? 'starttls';
  smtp.username = m.username ?? '';
  smtp.password = '';
  smtp.passwordSet = Boolean(m.password_set);
  smtp.from_addr = m.from_addr ?? '';
  smtp.from_name = m.from_name ?? '珠珠侠';
  smtp.to = Array.isArray(m.to) ? [...m.to] : [];
  smtp.events = Array.isArray(m.events) && m.events.length
    ? [...m.events]
    : [...(defaultEvents.value.length ? defaultEvents.value : allEventValues.value)];

  const s = data?.security ?? {};
  security.ssrf_block_private = s.ssrf_block_private ?? true;
  security.respect_robots = s.respect_robots ?? true;
  security.max_redirects = s.max_redirects ?? 5;
}

async function save(key: string, value: any) {
  saving.value = key;
  try {
    await systemApi.saveSetting(key, value);
    settings.value = { ...settings.value, [key]: value };
    message.success('设置已保存');
  } catch {
    /* 错误已由请求拦截器提示 */
  } finally {
    saving.value = '';
  }
}

function saveFeishu() {
  const current = settings.value?.['notify.feishu'] ?? {};
  save('notify.feishu', {
    ...current,
    webhook: feishu.webhook,
    secret: feishu.secret,
    events: [...feishu.events],
    enabled: feishu.enabled,
  });
}

function checkAllEvents() {
  feishu.events = [...allEventValues.value];
}

function clearEvents() {
  feishu.events = [];
}

function saveSmtp() {
  save('notify.smtp', {
    enabled: smtp.enabled,
    host: smtp.host.trim(),
    port: Number(smtp.port) || (smtp.security === 'ssl' ? 465 : 587),
    security: smtp.security,
    username: smtp.username.trim(),
    password: smtp.password,
    from_addr: smtp.from_addr.trim() || smtp.username.trim(),
    from_name: smtp.from_name.trim() || '珠珠侠',
    to: smtp.to,
    events: [...smtp.events],
  });
}

async function testSmtp() {
  smtpTesting.value = true;
  smtpResult.value = null;
  try {
    const res: any = unwrap(
      await systemApi.notifyTest({
        channel: 'email',
        text: smtp.testText,
        to: smtp.to,
        host: smtp.host,
        port: smtp.port,
        security: smtp.security,
        username: smtp.username,
        password: smtp.password,
        from_addr: smtp.from_addr,
        from_name: smtp.from_name,
      }),
    );
    smtpResult.value = res ?? {};
    message.success('测试邮件已发送');
  } catch {
    /* 错误已由请求拦截器提示 */
  } finally {
    smtpTesting.value = false;
  }
}

function saveOcr() {
  save('ocr.engine', {
    engine: ocr.engine,
    fallback: ['ddddocr', 'pyocrcaptcha'],
  });
}

function saveSecurity() {
  save('security', { ...security });
}

async function testNotify() {
  testing.value = true;
  notifyResult.value = null;
  try {
    const res: any = unwrap(
      await systemApi.notifyTest({
        text: feishu.testText,
        webhook: feishu.webhook,
        secret: feishu.secret,
      }),
    );
    notifyResult.value = res ?? {};
    message.success('测试消息已发送');
  } catch {
    /* 错误已由请求拦截器提示 */
  } finally {
    testing.value = false;
  }
}

function goNotifications() {
  router.push('/system/notifications');
}

function pickImage() {
  fileInput.value?.click();
}

function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    ocrImage.value = String(reader.result ?? '');
    ocrImageName.value = file.name;
    ocrResult.value = null;
  };
  reader.readAsDataURL(file);
  input.value = '';
}

async function runOcr() {
  if (!ocrImage.value) {
    message.warning('请先选择一张验证码 / 图片');
    return;
  }
  ocrBusy.value = true;
  ocrResult.value = null;
  try {
    const res: any = unwrap(await systemApi.ocr({ base64: ocrImage.value, engine: ocr.engine }));
    ocrResult.value = res ?? {};
  } catch {
    /* 错误已由请求拦截器提示 */
  } finally {
    ocrBusy.value = false;
  }
}

async function checkUrl() {
  if (!checkUrlInput.value) {
    message.warning('请输入待校验的 URL');
    return;
  }
  checkingUrl.value = true;
  urlResult.value = null;
  try {
    const res: any = unwrap(await systemApi.checkUrl(checkUrlInput.value));
    urlResult.value = res ?? {};
  } catch {
    /* 错误已由请求拦截器提示 */
  } finally {
    checkingUrl.value = false;
  }
}

// --------------------------------------------------------------------------- //
// 账号级偏好：外观 / 布局 / 数据默认值，保存到后端并按用户生效
// --------------------------------------------------------------------------- //
const COLOR_PRESETS = ['#6d28d9', '#2563eb', '#0f766e', '#c2410c', '#be123c', '#4f46e5'];

const prefForm = reactive<any>({
  themeMode: 'dark',
  colorPrimary: '#6d28d9',
  layout: 'sidebar-nav',
  sidebarCollapsed: false,
  tabbar: true,
  keepAlive: true,
  breadcrumb: true,
  footer: false,
  watermark: false,
  compact: false,
  fullscreenBtn: true,
  pageSize: 20,
  email: '',
  receiveRunResult: true,
});
const prefSaving = ref(false);
const prefUpdatedAt = ref('');

function fillPrefForm(prefs: any) {
  const ui = prefs?.ui ?? {};
  prefForm.themeMode = ui.theme?.mode ?? prefForm.themeMode;
  prefForm.colorPrimary = ui.theme?.colorPrimary ?? prefForm.colorPrimary;
  prefForm.layout = ui.app?.layout ?? prefForm.layout;
  prefForm.sidebarCollapsed = ui.sidebar?.collapsed ?? prefForm.sidebarCollapsed;
  prefForm.tabbar = ui.tabbar?.enable ?? prefForm.tabbar;
  prefForm.keepAlive = ui.tabbar?.keepAlive ?? prefForm.keepAlive;
  prefForm.breadcrumb = ui.breadcrumb?.enable ?? prefForm.breadcrumb;
  prefForm.footer = ui.footer?.enable ?? prefForm.footer;
  prefForm.watermark = ui.app?.watermark ?? prefForm.watermark;
  prefForm.compact = ui.app?.compact ?? prefForm.compact;
  prefForm.fullscreenBtn = ui.widget?.fullscreen ?? prefForm.fullscreenBtn;
  prefForm.pageSize = prefs?.data?.pageSize ?? prefForm.pageSize;
  prefForm.email = prefs?.notify?.email ?? prefForm.email;
  prefForm.receiveRunResult = prefs?.notify?.receiveRunResult ?? prefForm.receiveRunResult;
}

function prefPatch() {
  return {
    ui: {
      theme: { mode: prefForm.themeMode, colorPrimary: prefForm.colorPrimary },
      app: { layout: prefForm.layout, watermark: prefForm.watermark, compact: prefForm.compact },
      sidebar: { collapsed: prefForm.sidebarCollapsed },
      tabbar: { enable: prefForm.tabbar, keepAlive: prefForm.keepAlive },
      breadcrumb: { enable: prefForm.breadcrumb },
      footer: { enable: prefForm.footer },
      widget: { fullscreen: prefForm.fullscreenBtn },
    },
    data: { pageSize: prefForm.pageSize },
    notify: { email: prefForm.email, receiveRunResult: prefForm.receiveRunResult },
  };
}

async function loadPreferences() {
  try {
    const res: any = unwrap(await preferenceApi.get());
    const prefs = res?.preferences ?? {};
    if (Object.keys(prefs).length > 0) {
      applyUserPreferences(prefs);
      fillPrefForm(prefs);
    } else {
      const snap: any = snapshotPreferences();
      fillPrefForm({
        ui: snap.ui,
        data: { pageSize: 20 },
        notify: { email: '', receiveRunResult: true },
      });
    }
    prefUpdatedAt.value = res?.updated_at ?? '';
  } catch {
    /* 未登录或网络异常时保持当前界面偏好 */
  }
}

async function savePrefs() {
  prefSaving.value = true;
  try {
    const patch = prefPatch();
    applyUserPreferences(patch);
    const res: any = await preferenceApi.save(patch);
    prefUpdatedAt.value = res?.updated_at ?? new Date().toLocaleString('zh-CN');
    message.success('外观与偏好已保存到当前账号');
  } catch {
    /* 错误已由请求拦截器提示 */
  } finally {
    prefSaving.value = false;
  }
}

async function resetPrefs() {
  try {
    await resetUserPreferences();
    prefForm.themeMode = 'dark';
    prefForm.colorPrimary = '#6d28d9';
    prefForm.layout = 'sidebar-nav';
    prefForm.sidebarCollapsed = false;
    prefForm.tabbar = true;
    prefForm.keepAlive = true;
    prefForm.breadcrumb = true;
    prefForm.footer = false;
    prefForm.watermark = false;
    prefForm.compact = false;
    prefForm.fullscreenBtn = true;
    prefForm.pageSize = 20;
    prefUpdatedAt.value = '';
    message.success('已恢复默认外观');
  } catch {
    /* ignore */
  }
}

// --------------------------------------------------------------------------- //
// 账号资料：显示名 / 邮箱 / 密码，持久化到用户表
// --------------------------------------------------------------------------- //
const authStore = useAuthStore();
const account = reactive<any>({
  username: '',
  display_name: '',
  email: '',
  role: '',
  tenant_name: '',
  created_at: '',
  last_login_at: '',
});
const accountSaving = ref(false);
const newPassword = ref('');

async function loadProfile() {
  try {
    const res: any = unwrap(await accountApi.getProfile());
    Object.assign(account, res ?? {});
  } catch {
    /* ignore */
  }
}

async function saveProfile() {
  accountSaving.value = true;
  try {
    const payload: any = {
      display_name: account.display_name,
      email: account.email,
    };
    if (newPassword.value) payload.password = newPassword.value;
    await accountApi.updateProfile(payload);
    newPassword.value = '';
    await authStore.fetchUserInfo().catch(() => {});
    message.success('账号资料已保存');
  } catch {
    /* 错误已由请求拦截器提示 */
  } finally {
    accountSaving.value = false;
  }
}

// 个人飞书机器人：只影响自己名下任务的通知投递
const myFeishu = reactive({ webhook: '', secret: '' });
const myFeishuSaving = ref(false);

async function loadMyFeishu() {
  try {
    const res: any = await accountApi.getFeishu();
    const data = unwrap(res) ?? {};
    myFeishu.webhook = data.webhook ?? '';
    myFeishu.secret = data.secret ?? '';
  } catch {
    // 老后端没有这个端点时静默跳过
  }
}

async function saveMyFeishu() {
  const url = myFeishu.webhook.trim();
  if (url && !/^https:\/\//.test(url)) {
    message.warning('Webhook 必须以 https:// 开头');
    return;
  }
  myFeishuSaving.value = true;
  try {
    await accountApi.saveFeishu({ webhook: url, secret: myFeishu.secret.trim() });
    message.success(url ? '已保存，任务通知会发到这个机器人' : '已清空，回到租户默认设置');
  } catch (err: any) {
    message.error(err?.message || '保存失败');
  } finally {
    myFeishuSaving.value = false;
  }
}

onMounted(() => {
  load();
  loadPreferences();
  loadProfile();
  loadMyFeishu();
});
</script>

<template>
  <div class="settings spider-page">
    <div class="head">
      <div class="head-left">
        <h1>平台设置</h1>
        <p>外观偏好 · 账号资料 · 邮件通知 · 飞书通知 · OCR 引擎 · SSRF 安全策略 · 租户配额</p>
      </div>
      <div class="head-right">
        <div class="stat">
          <span>设置项</span>
          <b>{{ Object.keys(settings).length }}</b>
        </div>
        <div class="stat">
          <span>OCR 可用</span>
          <b :class="{ ok: anyEngine }">{{ engines.filter((e) => e.ok).length }}</b>
        </div>
        <div class="chips">
          <span class="chip">{{ updatedAt || '未刷新' }}</span>
        </div>
        <Button size="small" :loading="loading" @click="load">重新加载</Button>
      </div>
    </div>

    <Spin :spinning="loading">
      <div class="grid">
        <Card class="panel" title="地理大屏 · 起点设置" :bordered="false"><GeoOriginSettings /></Card>
        <Card class="panel prefs-panel" :bordered="false">
          <template #title>
            <div class="card-title">
              <span>外观与偏好</span>
              <Tag color="purple">账号级</Tag>
              <span class="cell-sub">{{ prefUpdatedAt ? `已同步 ${prefUpdatedAt}` : '尚未保存到账号' }}</span>
            </div>
          </template>
          <div class="prefs-grid">
            <div class="field">
              <label>主题模式</label>
              <Segmented
                v-model:value="prefForm.themeMode"
                :options="[
                  { label: '浅色', value: 'light' },
                  { label: '深色', value: 'dark' },
                  { label: '跟随系统', value: 'auto' },
                ]"
              />
            </div>
            <div class="field">
              <label>主题色</label>
              <div class="swatches">
                <button
                  v-for="color in COLOR_PRESETS"
                  :key="color"
                  class="swatch"
                  :class="{ active: prefForm.colorPrimary === color }"
                  :style="{ background: color }"
                  @click="prefForm.colorPrimary = color"
                ></button>
                <Input v-model:value="prefForm.colorPrimary" class="mono" style="width: 110px" />
              </div>
            </div>
            <div class="field">
              <label>导航布局</label>
              <Segmented
                v-model:value="prefForm.layout"
                :options="[
                  { label: '侧边', value: 'sidebar-nav' },
                  { label: '顶部', value: 'header-nav' },
                  { label: '混合', value: 'mixed-nav' },
                ]"
              />
            </div>
            <div class="field">
              <label>表格每页条数</label>
              <Segmented v-model:value="prefForm.pageSize" :options="[10, 20, 50, 100]" />
            </div>
            <div class="field switch-field">
              <label>多标签页</label>
              <Switch v-model:checked="prefForm.tabbar" />
            </div>
            <div class="field switch-field">
              <label>标签页缓存</label>
              <Switch v-model:checked="prefForm.keepAlive" />
            </div>
            <div class="field switch-field">
              <label>面包屑</label>
              <Switch v-model:checked="prefForm.breadcrumb" />
            </div>
            <div class="field switch-field">
              <label>页脚</label>
              <Switch v-model:checked="prefForm.footer" />
            </div>
            <div class="field switch-field">
              <label>水印</label>
              <Switch v-model:checked="prefForm.watermark" />
            </div>
            <div class="field switch-field">
              <label>紧凑模式</label>
              <Switch v-model:checked="prefForm.compact" />
            </div>
            <div class="field switch-field">
              <label>侧边栏折叠</label>
              <Switch v-model:checked="prefForm.sidebarCollapsed" />
            </div>
            <div class="field switch-field">
              <label>顶栏全屏按钮</label>
              <Switch v-model:checked="prefForm.fullscreenBtn" />
            </div>
            <div class="field">
              <label>通知邮箱</label>
              <Input v-model:value="prefForm.email" placeholder="用于接收任务摘要（可选）" />
            </div>
            <div class="field switch-field">
              <label>接收运行结果邮件</label>
              <Switch v-model:checked="prefForm.receiveRunResult" />
            </div>
          </div>
          <div class="prefs-actions">
            <Button type="primary" :loading="prefSaving" @click="savePrefs">保存到账号</Button>
            <Button @click="resetPrefs">恢复默认外观</Button>
            <span class="cell-sub">保存后登录其他设备会自动应用</span>
          </div>
        </Card>

        <Card class="panel account-panel" :bordered="false">
          <template #title>
            <div class="card-title">
              <span>账号资料</span>
              <Tag color="blue">{{ account.role || '—' }}</Tag>
              <span class="cell-sub">{{ account.tenant_name }}</span>
            </div>
          </template>
          <div class="prefs-grid">
            <div class="field">
              <label>用户名</label>
              <Input :value="account.username" disabled />
            </div>
            <div class="field">
              <label>显示名</label>
              <Input v-model:value="account.display_name" placeholder="用于界面展示" />
            </div>
            <div class="field">
              <label>邮箱</label>
              <Input v-model:value="account.email" placeholder="用于接收任务摘要" />
            </div>
            <div class="field">
              <label>修改密码</label>
              <Input.Password v-model:value="newPassword" placeholder="留空则不修改" autocomplete="new-password" />
            </div>
          </div>
          <div class="prefs-actions">
            <Button type="primary" :loading="accountSaving" @click="saveProfile">保存资料</Button>
            <span class="cell-sub">显示名、邮箱、密码都会写入账号，下次登录自动读取</span>
          </div>
        </Card>

        <Card class="panel" :bordered="false">
          <template #title>
            <div class="card-title">
              <span>我的飞书机器人</span>
              <Tag color="purple">个人级</Tag>
              <Tag :color="myFeishu.webhook ? 'green' : 'default'">
                {{ myFeishu.webhook ? '已绑定' : '未绑定' }}
              </Tag>
            </div>
          </template>
          <div class="field">
            <label>Webhook 地址</label>
            <Input
              v-model:value="myFeishu.webhook"
              placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/xxx"
            />
          </div>
          <div class="field">
            <label>签名 Secret</label>
            <Input v-model:value="myFeishu.secret" placeholder="可选，机器人开了签名校验才需要" />
          </div>
          <div class="actions">
            <Button type="primary" :loading="myFeishuSaving" @click="saveMyFeishu">保存</Button>
          </div>
          <div class="hint">
            填了这里，你自己名下任务的通知会优先发到这个机器人，不再走下面的租户默认 Webhook；清空则回落到租户设置。
          </div>
        </Card>

        <Card class="panel" :bordered="false">
          <template #title>
            <div class="card-title">
              <span>飞书通知</span>
              <Tag color="blue">notify.feishu</Tag>
              <Tag :color="webhookConfigured ? 'green' : 'red'">
                {{ webhookConfigured ? '已配置' : '未配置' }}
              </Tag>
              <Tag v-if="!feishu.enabled" color="default">已停用</Tag>
            </div>
          </template>
          <div class="field switch-field">
            <label>通知开关</label>
            <div class="switch-inline">
              <Switch v-model:checked="feishu.enabled" />
              <span class="cell-sub">{{ feishu.enabled ? '启用推送' : '暂停推送' }}</span>
            </div>
          </div>
          <div class="field">
            <label>Webhook 地址</label>
            <Input v-model:value="feishu.webhook" placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/xxx" />
          </div>
          <div class="field">
            <label>签名 Secret</label>
            <Input v-model:value="feishu.secret" placeholder="可选，开启签名校验时填写" />
          </div>
          <div class="field">
            <label>订阅事件</label>
            <div class="event-head">
              <span class="cell-sub">已选 {{ feishu.events.length }} / {{ eventOptions.length }}</span>
              <Button size="small" type="link" :disabled="allEventsChecked" @click="checkAllEvents">全选</Button>
              <Button size="small" type="link" :disabled="!feishu.events.length" @click="clearEvents">清空</Button>
            </div>
            <Checkbox.Group
              v-model:value="feishu.events"
              class="event-options"
              :options="eventOptions"
            />
            <div v-if="!feishu.events.length" class="hint">未选择任何事件时，后端按默认事件集推送。</div>
          </div>
          <div class="field">
            <label>测试消息</label>
            <Input v-model:value="feishu.testText" placeholder="测试消息内容" />
          </div>
          <div class="actions">
            <Button type="primary" :loading="saving === 'notify.feishu'" @click="saveFeishu">保存</Button>
            <Button :loading="testing" @click="testNotify">发送测试</Button>
            <Button @click="goNotifications">通知中心</Button>
          </div>
          <pre v-if="notifyResult" class="json">{{ JSON.stringify(notifyResult, null, 2) }}</pre>
          <div class="hint">
            保存后该 Webhook 会按订阅事件推送运行完成 / 失败 / 登录态失效 / 人工接管等通知；推送历史与失败重试在「通知中心」查看。
          </div>
        </Card>

        <Card class="panel" :bordered="false">
          <template #title>
            <div class="card-title">
              <span>邮件通知（SMTP）</span>
              <Tag color="purple">notify.smtp</Tag>
              <Tag :color="smtp.enabled && smtp.to.length ? 'green' : 'red'">
                {{ smtp.enabled && smtp.to.length ? '已启用' : '未启用' }}
              </Tag>
              <Tag v-if="smtp.passwordSet" color="geekblue">密码已保存</Tag>
            </div>
          </template>
          <div class="field switch-field">
            <label>邮件通知</label>
            <div class="switch-inline">
              <Switch v-model:checked="smtp.enabled" />
              <span class="cell-sub">{{ smtp.enabled ? '运行结果按订阅事件发邮件' : '暂停邮件通知' }}</span>
            </div>
          </div>
          <div class="field-row">
            <div class="field">
              <label>SMTP 主机</label>
              <Input v-model:value="smtp.host" placeholder="smtp.example.com" />
            </div>
            <div class="field narrow">
              <label>端口</label>
              <InputNumber v-model:value="smtp.port" :min="1" :max="65535" style="width: 100%" />
            </div>
          </div>
          <div class="field-row">
            <div class="field">
              <label>加密方式</label>
              <Select v-model:value="smtp.security" :options="securityOptions" style="width: 100%" />
            </div>
            <div class="field">
              <label>发件人名称</label>
              <Input v-model:value="smtp.from_name" placeholder="珠珠侠" />
            </div>
          </div>
          <div class="field-row">
            <div class="field">
              <label>用户名</label>
              <Input v-model:value="smtp.username" placeholder="通常与发件人邮箱一致" />
            </div>
            <div class="field">
              <label>密码 / 授权码</label>
              <Input.Password
                v-model:value="smtp.password"
                :placeholder="smtp.passwordSet ? '已保存，留空表示不修改' : 'SMTP 密码或授权码'"
              />
            </div>
          </div>
          <div class="field">
            <label>发件人地址</label>
            <Input v-model:value="smtp.from_addr" placeholder="留空则使用用户名" />
          </div>
          <div class="field">
            <label>收件人</label>
            <Select
              v-model:value="smtp.to"
              mode="tags"
              placeholder="输入邮箱后回车，可填多个"
              style="width: 100%"
              :token-separators="[',', ';', ' ']"
            />
          </div>
          <div class="field">
            <label>订阅事件</label>
            <Checkbox.Group v-model:value="smtp.events" class="event-options" :options="eventOptions" />
          </div>
          <div class="field">
            <label>测试邮件内容</label>
            <Input v-model:value="smtp.testText" placeholder="测试邮件内容" />
          </div>
          <div class="actions">
            <Button type="primary" :loading="saving === 'notify.smtp'" @click="saveSmtp">保存</Button>
            <Button :loading="smtpTesting" @click="testSmtp">发送测试邮件</Button>
            <Button @click="goNotifications">通知中心</Button>
          </div>
          <pre v-if="smtpResult" class="json">{{ JSON.stringify(smtpResult, null, 2) }}</pre>
          <div class="hint">
            支持 SSL（465）/ STARTTLS（587）；密码留空保存表示沿用已存密码。运行完成、部分失败、失败、登录态失效、人工接管会按订阅事件发送邮件。
          </div>
        </Card>

        <Card class="panel" :bordered="false">
          <template #title>
            <div class="card-title">
              <span>OCR 验证码识别</span>
              <Tag color="cyan">ocr.engine</Tag>
            </div>
          </template>
          <div class="field">
            <label>识别引擎</label>
            <Segmented v-model:value="ocr.engine" :options="engineOptions" />
          </div>
          <div class="field">
            <label>可用引擎</label>
            <div class="tags">
              <Tag v-for="e in engines" :key="e.name" :color="e.ok ? 'green' : 'default'">
                {{ e.name }} · {{ e.ok ? '可用' : '未安装' }}
              </Tag>
              <span v-if="!engines.length" class="cell-sub">后端未上报引擎信息</span>
            </div>
          </div>
          <div class="field">
            <label>图片测试</label>
            <div class="upload-row">
              <input ref="fileInput" type="file" accept="image/*" class="file-input" @change="onFileChange" />
              <Button size="small" @click="pickImage">选择图片</Button>
              <Button size="small" type="primary" :loading="ocrBusy" :disabled="!ocrImage" @click="runOcr">识别</Button>
              <span v-if="ocrImageName" class="cell-sub">{{ ocrImageName }}</span>
            </div>
            <div v-if="ocrImage" class="ocr-preview-wrap">
              <img :src="ocrImage" class="ocr-preview" alt="待识别图片" />
            </div>
          </div>
          <div v-if="ocrResult" class="ocr-result">
            <div class="ocr-text">{{ ocrResult.text || '（空结果）' }}</div>
            <div class="tags">
              <Tag color="purple">{{ ocrResult.engine || ocr.engine }}</Tag>
              <Tag>置信度 {{ ocrResult.confidence ?? 0 }}</Tag>
            </div>
          </div>
          <div class="actions">
            <Button type="primary" :loading="saving === 'ocr.engine'" @click="saveOcr">保存引擎</Button>
          </div>
          <div class="hint">auto 会按 ddddocr → pyocrcaptcha 顺序回退，后端未安装时自动降级。</div>
        </Card>

        <Card class="panel" :bordered="false">
          <template #title>
            <div class="card-title">
              <span>安全策略</span>
              <Tag color="orange">SSRF</Tag>
            </div>
          </template>
          <p class="desc">
            所有 URL 在请求前都会经过 SSRF 校验：默认阻断内网 / 回环 / 链路本地地址，仅放行公网主机与白名单。
            选择器探针、OCR 图片 URL、导出目标均受同一策略约束。
          </p>
          <div class="field">
            <label>URL 校验测试</label>
            <div class="upload-row">
              <Input v-model:value="checkUrlInput" placeholder="https://example.com/path" @press-enter="checkUrl" />
              <Button size="small" :loading="checkingUrl" @click="checkUrl">校验</Button>
            </div>
          </div>
          <div v-if="urlResult" class="url-result">
            <Tag :color="urlResult.allowed ? 'green' : 'red'">
              {{ urlResult.allowed ? 'ALLOWED' : 'BLOCKED' }}
            </Tag>
            <span v-if="urlResult.host" class="cell-sub mono">{{ urlResult.host }}{{ urlResult.port ? `:${urlResult.port}` : '' }}</span>
            <pre class="json">{{ JSON.stringify(urlResult, null, 2) }}</pre>
          </div>
          <div class="switches">
            <div class="switch-row">
              <span>阻断内网地址</span>
              <Switch v-model:checked="security.ssrf_block_private" />
            </div>
            <div class="switch-row">
              <span>遵守 robots.txt</span>
              <Switch v-model:checked="security.respect_robots" />
            </div>
          </div>
          <div class="actions">
            <Button type="primary" :loading="saving === 'security'" @click="saveSecurity">保存安全策略</Button>
          </div>
        </Card>

        <Card class="panel" :bordered="false">
          <template #title>
            <div class="card-title">
              <span>租户配额</span>
              <Tag color="green">tenants/quota</Tag>
            </div>
          </template>
          <div v-if="!limitRows.length && !usageRows.length" class="empty-inline">
            <Empty description="该租户没有配置配额限制" />
          </div>
          <div v-else class="quota">
            <div class="quota-col">
              <div class="quota-title">Limits</div>
              <div v-for="row in limitRows" :key="row.key" class="quota-row">
                <span class="quota-label">{{ row.label }}</span>
                <b class="quota-value">{{ row.value }}</b>
              </div>
              <div v-if="!limitRows.length" class="cell-sub">不限</div>
            </div>
            <div class="quota-col">
              <div class="quota-title">Usage</div>
              <div v-for="row in usageRows" :key="row.key" class="quota-row">
                <span class="quota-label">{{ row.label }}</span>
                <b class="quota-value usage">{{ row.value }}</b>
              </div>
              <div v-if="!usageRows.length" class="cell-sub">暂无统计</div>
            </div>
          </div>
          <div class="actions">
            <Button size="small" :loading="loading" @click="load">刷新配额</Button>
          </div>
        </Card>
      </div>
    </Spin>
  </div>
</template>

<style scoped>
.settings {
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
  color: var(--sp-muted);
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

.grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(440px, 1fr));
  gap: 16px;
}

.prefs-panel {
  grid-column: 1 / -1;
}

.account-panel {
  grid-column: 1 / -1;
}

.prefs-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
  gap: 4px 20px;
}

.swatches {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.swatch {
  width: 26px;
  height: 26px;
  cursor: pointer;
  border: 2px solid transparent;
  border-radius: 8px;
  transition: transform 0.15s ease;
}

.swatch:hover {
  transform: scale(1.08);
}

.swatch.active {
  border-color: var(--sp-text);
  box-shadow: 0 0 0 2px var(--sp-accent-soft);
}

.prefs-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  margin-top: 6px;
}

.mono :deep(input) {
  font-family: ui-monospace, monospace;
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
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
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
  gap: 12px;
}

.switch-field label {
  margin-bottom: 0;
}

.field-row {
  display: flex;
  gap: 12px;
}

.field-row .field {
  flex: 1;
  min-width: 0;
}

.field-row .field.narrow {
  flex: 0 0 130px;
}

.switch-inline {
  display: flex;
  gap: 10px;
  align-items: center;
}

.event-head {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 4px;
}

.event-options {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 16px;
  padding: 10px 12px;
  background: var(--sp-surface-2);
  border: 1px solid var(--sp-border);
  border-radius: 12px;
}

.event-options :deep(.ant-checkbox-wrapper) {
  margin-inline-start: 0;
  font-size: 12px;
  color: var(--sp-text-2);
}

.tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}

.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 12px;
}

.hint {
  margin-top: 10px;
  font-size: 11px;
  line-height: 1.6;
  color: var(--sp-muted-2);
}

.desc {
  margin: 0 0 14px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--sp-muted);
}

.json {
  max-height: 220px;
  padding: 10px 12px;
  margin: 12px 0 0;
  overflow: auto;
  font-family: ui-monospace, monospace;
  font-size: 11px;
  line-height: 1.6;
  color: var(--sp-code-text);
  background: var(--sp-code-bg);
  border: 1px solid var(--sp-border);
  border-radius: 10px;
  white-space: pre-wrap;
  word-break: break-all;
}

.file-input {
  display: none;
}

.upload-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.ocr-preview-wrap {
  display: inline-flex;
  padding: 8px;
  margin-top: 10px;
  background: var(--sp-surface-2);
  border: 1px dashed var(--sp-border);
  border-radius: 10px;
}

.ocr-preview {
  max-width: 240px;
  max-height: 120px;
  border-radius: 6px;
}

.ocr-result {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 14px;
  margin-top: 12px;
  background: var(--sp-surface-2);
  border: 1px solid var(--sp-border);
  border-radius: 10px;
}

.ocr-text {
  font-family: ui-monospace, monospace;
  font-size: 18px;
  font-weight: 700;
  color: var(--sp-accent);
  letter-spacing: 0.08em;
  word-break: break-all;
}

.url-result {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.switches {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 6px;
}

.switch-row {
  display: flex;
  gap: 12px;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  color: var(--sp-text-2);
}

.quota {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 16px;
}

.quota-col {
  padding: 12px 14px;
  background: var(--sp-surface-2);
  border: 1px solid var(--sp-border);
  border-radius: 12px;
}

.quota-title {
  margin-bottom: 10px;
  font-size: 11px;
  color: var(--sp-muted);
  letter-spacing: 0.12em;
  text-transform: uppercase;
}

.quota-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  padding: 6px 0;
  border-bottom: 1px dashed var(--sp-border);
}

.quota-label {
  font-size: 12px;
  color: var(--sp-muted);
}

.quota-value {
  font-family: ui-monospace, monospace;
  font-size: 14px;
  color: var(--sp-accent);
}

.quota-value.usage {
  color: var(--sp-status-success);
}

.empty-inline {
  padding: 18px 0;
  font-size: 12px;
  color: var(--sp-muted);
  text-align: center;
}

.cell-sub {
  font-size: 11px;
  color: var(--sp-muted);
}

.mono {
  font-family: ui-monospace, monospace;
}

.settings :deep(.ant-empty-description) {
  color: var(--sp-muted);
}
</style>
