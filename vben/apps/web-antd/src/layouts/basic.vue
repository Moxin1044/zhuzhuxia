<script lang="ts" setup>
import type { NotificationItem } from '@vben/layouts';

import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';

import { AuthenticationLoginExpiredModal } from '@vben/common-ui';
import { useWatermark } from '@vben/hooks';
import { CircleHelp, SvgGithubIcon } from '@vben/icons';
import {
  BasicLayout,
  LockScreen,
  Notification,
  UserDropdown,
} from '@vben/layouts';
import { preferences, usePreferences } from '@vben/preferences';
import { useAccessStore, useUserStore } from '@vben/stores';
import { openWindow } from '@vben/utils';

import { inboxApi } from '#/api/spider';
import { PROJECT_GITHUB_URL, PROJECT_ISSUES_URL } from '#/constants/project';
import { $t } from '#/locales';
import { useAuthStore } from '#/store';
import LoginForm from '#/views/_core/authentication/login.vue';

const router = useRouter();
const userStore = useUserStore();
const authStore = useAuthStore();
const accessStore = useAccessStore();
const { destroyWatermark, updateWatermark } = useWatermark();
const { isDark } = usePreferences();

const notifications = ref<NotificationItem[]>([]);
const notificationLoading = ref(false);

const showDot = computed(() => notifications.value.some((item) => !item.isRead));
const unreadCount = computed(() => notifications.value.filter((item) => !item.isRead).length);

const roleLabel = computed(() => {
  const role: string = userStore.userInfo?.roles?.[0] ?? '';
  return (
    {
      owner: '所有者',
      admin: '管理员',
      operator: '操作员',
      viewer: '只读成员',
    }[role as 'owner' | 'admin' | 'operator' | 'viewer'] ?? ''
  );
});

const menus = computed(() => [
  {
    handler: () => {
      router.push({ name: 'Profile' });
    },
    icon: 'lucide:user',
    text: $t('page.auth.profile'),
  },
  {
    handler: () => {
      openWindow(PROJECT_GITHUB_URL, { target: '_blank' });
    },
    icon: SvgGithubIcon,
    text: 'GitHub',
  },
  {
    handler: () => {
      openWindow(PROJECT_ISSUES_URL, { target: '_blank' });
    },
    icon: CircleHelp,
    text: '问题反馈',
  },
]);

/** 用户头像：优先使用账号头像，否则用显示名首字生成内联 SVG（避免空 src 破图） */
const avatar = computed(() => {
  const info: any = userStore.userInfo;
  if (info?.avatar) return info.avatar;
  const name = String(info?.realName || info?.username || '珠');
  const char = name.slice(0, 1);
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#7c3aed"/><stop offset="1" stop-color="#2563eb"/></linearGradient></defs><circle cx="48" cy="48" r="48" fill="url(#g)"/><text x="48" y="62" font-size="42" text-anchor="middle" fill="#ffffff" font-family="Microsoft YaHei, PingFang SC, sans-serif">${char}</text></svg>`;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
});

function timeAgo(value: string) {
  if (!value) return '';
  const time = new Date(value.endsWith('Z') ? value : `${value}Z`).getTime();
  if (Number.isNaN(time)) return '';
  const diff = Math.max(0, Date.now() - time);
  const minutes = Math.floor(diff / 60000);
  if (minutes < 1) return '刚刚';
  if (minutes < 60) return `${minutes} 分钟前`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} 小时前`;
  return `${Math.floor(hours / 24)} 天前`;
}

/** 通知头像：按事件/状态生成内联 SVG，避免空 src 出现破图 */
function notifAvatar(event: string, status: string) {
  const failed = status === 'failed';
  const color = failed
    ? '#ef4444'
    : event === 'run.partial'
      ? '#f59e0b'
      : ['login.invalid', 'takeover.required'].includes(event)
        ? '#8b5cf6'
        : '#10b981';
  const symbol = failed
    ? '<path d="M20 11v11" stroke="#fff" stroke-width="3.2" stroke-linecap="round"/><circle cx="20" cy="28" r="2.2" fill="#fff"/>'
    : '<path d="M13 20.5l5 5 10-11" stroke="#fff" stroke-width="3.2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>';
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><circle cx="20" cy="20" r="20" fill="${color}"/>${symbol}</svg>`;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

async function loadNotifications() {
  notificationLoading.value = true;
  try {
    // 铃铛只展示站内信，避免和「通知中心」的发送历史重复
    const inboxRes: any = await inboxApi.list({ limit: 8 });
    const rows = inboxRes?.items ?? inboxRes?.data?.items ?? [];
    notifications.value = rows.map((m: any) => ({
      id: `inbox:${m.id}`,
      avatar: notifAvatar(
        m.level === 'error' ? 'run.failed' : 'run.completed',
        m.level === 'error' ? 'failed' : 'sent',
      ),
      date: timeAgo(m.created_at),
      isRead: !!m.read,
      message: m.body || (m.source ? `来源 ${m.source}` : ''),
      title: m.title || '站内信',
      link: m.link && /^https?:\/\//.test(m.link) ? m.link : '/system/inbox',
    }));
  } catch {
    notifications.value = [];
  } finally {
    notificationLoading.value = false;
  }
}

async function handleLogout() {
  await authStore.logout(false);
}

function handleNoticeClear() {
  // 「清空」只把消息标记为已读，不删数据：清空后刷新还能看到，避免误以为丢了
  handleMakeAll();
}

function isInboxId(id: number | string): id is string {
  return typeof id === 'string' && id.startsWith('inbox:');
}

function markRead(id: number | string) {
  const item = notifications.value.find((n) => n.id === id);
  if (item) item.isRead = true;
  if (isInboxId(id)) {
    inboxApi.markRead(id.slice('inbox:'.length)).catch(() => {});
  }
}

function remove(id: number | string) {
  notifications.value = notifications.value.filter((n) => n.id !== id);
  if (isInboxId(id)) {
    inboxApi.remove(id.slice('inbox:'.length)).catch(() => {});
  }
}

function handleMakeAll() {
  const hadInbox = notifications.value.some((item) => isInboxId(item.id) && !item.isRead);
  notifications.value.forEach((item) => (item.isRead = true));
  if (hadInbox) inboxApi.markAllRead().catch(() => {});
}

const viewAll = () => router.push('/system/inbox');

const handleClick = (item: NotificationItem) => {
  if (item.link) {
    navigateTo(item.link, item.query, item.state);
  }
};

function navigateTo(link: string, query?: Record<string, any>, state?: Record<string, any>) {
  if (link.startsWith('http://') || link.startsWith('https://')) {
    window.open(link, '_blank');
  } else {
    router.push({ path: link, query: query || {}, state });
  }
}

watch(
  () => ({
    enable: preferences.app.watermark,
    content: preferences.app.watermarkContent,
    isDark: isDark.value,
  }),
  async ({ enable, content, isDark: isDarkValue }) => {
    if (enable) {
      const watermarkColor = isDarkValue ? 'rgba(255, 255, 255, 0.12)' : 'rgba(0, 0, 0, 0.12)';
      await updateWatermark({
        advancedStyle: {
          colorStops: [
            { color: watermarkColor, offset: 0 },
            { color: watermarkColor, offset: 1 },
          ],
          type: 'linear',
        },
        content: content || `${userStore.userInfo?.username} - ${userStore.userInfo?.realName}`,
      });
    } else {
      destroyWatermark();
    }
  },
  { immediate: true },
);

let notifyTimer: number | undefined;

onMounted(() => {
  loadNotifications();
  // 每分钟刷新一次，红点不用手动刷新
  notifyTimer = window.setInterval(loadNotifications, 60_000);
});

onBeforeUnmount(() => {
  if (notifyTimer) window.clearInterval(notifyTimer);
});
</script>

<template>
  <BasicLayout
    :avatar
    :text="userStore.userInfo?.realName"
    @clear-preferences-and-logout="handleLogout"
    @logout="handleLogout"
  >
    <template #user-dropdown>
      <UserDropdown
        :avatar
        :menus
        :text="userStore.userInfo?.realName"
        :description="(userStore.userInfo as any)?.email || (userStore.userInfo as any)?.tenantName || ''"
        :tag-text="roleLabel"
        @clear-preferences-and-logout="handleLogout"
        @logout="handleLogout"
      />
    </template>
    <template #notification>
      <Notification
        :count="unreadCount"
        :dot="showDot"
        :notifications="notifications"
        @clear="handleNoticeClear"
        @read="(item) => item.id && markRead(item.id)"
        @remove="(item) => item.id && remove(item.id)"
        @make-all="handleMakeAll"
        @on-click="handleClick"
        @view-all="viewAll"
      />
    </template>
    <template #extra>
      <AuthenticationLoginExpiredModal v-model:open="accessStore.loginExpired" :avatar>
        <LoginForm />
      </AuthenticationLoginExpiredModal>
    </template>
    <template #lock-screen>
      <LockScreen :avatar @to-login="handleLogout" />
    </template>
  </BasicLayout>
</template>
