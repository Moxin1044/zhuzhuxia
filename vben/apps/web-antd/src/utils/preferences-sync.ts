/**
 * 账号级偏好同步：把 Vben 的外观/布局偏好持久化到后端（按用户），
 * 登录后自动应用，任何改动 3 秒后自动保存。
 */
import { watch } from 'vue';

import { preferences, resetPreferences, updatePreferences } from '@vben/preferences';

import { preferenceApi } from '#/api/spider';

const PERSIST_GROUPS = [
  'theme',
  'app',
  'sidebar',
  'tabbar',
  'breadcrumb',
  'footer',
  'navigation',
  'widget',
] as const;

const APP_FIELDS = [
  'layout',
  'locale',
  'defaultHomePath',
  'watermark',
  'watermarkContent',
  'compact',
  'contentCompact',
  'colorWeakMode',
  'colorGrayMode',
  'timezone',
];

const WIDGET_FIELDS = [
  'globalSearch',
  'themeToggle',
  'languageToggle',
  'fullscreen',
  'notification',
  'refresh',
  'lockScreen',
  'sidebarToggle',
];

let applying = false;
let timer: any = null;
let bound = false;

function pick<T extends Record<string, any>>(source: T, keys: string[]): Record<string, any> {
  return Object.fromEntries(keys.filter((k) => k in source).map((k) => [k, source[k]]));
}

/** 从当前 Vben 偏好中提取需要持久化的部分 */
export function snapshotPreferences(): Record<string, any> {
  return {
    ui: {
      theme: { ...preferences.theme },
      app: pick(preferences.app as any, APP_FIELDS),
      sidebar: pick(preferences.sidebar as any, ['collapsed', 'width', 'collapsedButton']),
      tabbar: pick(preferences.tabbar as any, ['enable', 'keepAlive', 'showIcon', 'persist']),
      breadcrumb: pick(preferences.breadcrumb as any, ['enable', 'showIcon']),
      footer: pick(preferences.footer as any, ['enable', 'fixed']),
      navigation: pick(preferences.navigation as any, ['styleType', 'accordion', 'split']),
      widget: pick(preferences.widget as any, WIDGET_FIELDS),
    },
  };
}

/** 把后端偏好应用到 Vben（suppress 自动保存回环） */
export function applyUserPreferences(prefs: Record<string, any>): void {
  const ui = prefs?.ui ?? {};
  const patch: Record<string, any> = {};
  for (const group of PERSIST_GROUPS) {
    const value = ui[group];
    if (value && typeof value === 'object' && Object.keys(value).length > 0) {
      patch[group] = group === 'app' ? pick(value, APP_FIELDS) : group === 'widget' ? pick(value, WIDGET_FIELDS) : value;
    }
  }
  if (Object.keys(patch).length === 0) return;
  applying = true;
  try {
    updatePreferences(patch as any);
  } finally {
    setTimeout(() => {
      applying = false;
    }, 600);
  }
}

export async function loadAndApplyUserPreferences(): Promise<Record<string, any>> {
  try {
    const res: any = await preferenceApi.get();
    const prefs = res?.preferences ?? {};
    applyUserPreferences(prefs);
    return prefs;
  } catch {
    return {};
  }
}

export async function saveUserPreferences(extra: Record<string, any> = {}): Promise<any> {
  const payload = { ...snapshotPreferences(), ...extra };
  return preferenceApi.save(payload);
}

export async function resetUserPreferences(): Promise<void> {
  await preferenceApi.reset();
  await resetPreferences();
}

/** 监听偏好变化，自动保存到账号（登录后调用一次） */
export function bindPreferenceAutoSave(): void {
  if (bound) return;
  bound = true;
  watch(
    preferences,
    () => {
      if (applying) return;
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => {
        saveUserPreferences().catch(() => {
          /* 未登录/离线时静默失败，下次登录会重新拉取 */
        });
      }, 3000);
    },
    { deep: true },
  );
}

export function isApplyingPreferences(): boolean {
  return applying;
}
