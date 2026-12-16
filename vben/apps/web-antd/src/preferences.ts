import {
  defineOverridesPreferences,
  definePreferencesExtension,
} from '@vben/preferences';

interface WebAntdPreferencesExtension {
  defaultTableSize: number;
  enableFormFullscreen: boolean;
  reportTitle: string;
  tenantMode: 'multi' | 'single';
}

/**
 * @description 项目配置文件
 * 只需要覆盖项目中的一部分配置，不需要的配置不用覆盖，会自动使用默认配置
 * !!! 更改配置后请清空缓存，否则可能不生效
 */
export const overridesPreferences = defineOverridesPreferences({
  // overrides
  app: {
    // 关闭内置 refresh token 流程，改用后端 /auth/refresh + 重新登录
    enableRefreshToken: false,
    defaultHomePath: '/dashboard/overview',
    // 固定品牌名，避免旧缓存或 env 缺失导致显示旧名称
    name: '珠珠侠',
  },
  theme: {
    colorPrimary: '#6d28d9',
    mode: 'dark',
    radius: '0.6',
  },
  widget: {
    // 退出登录只放在头像下拉菜单里，不在顶栏单独占位
    logoutButtonPosition: 'user-dropdown',
  },
  logo: {
    logoMode: 'icon',
    showText: true,
    source: '/logo-zhuzhuxia.svg',
    sourceDark: '/logo-zhuzhuxia.svg',
  },
  copyright: {
    companyName: '珠珠侠',
    companySiteLink: 'https://github.com/Moxin1044/zhuzhuxia',
    date: '2025',
    enable: true,
    icp: '',
    icpLink: '',
  },
});

export const preferencesExtension =
  definePreferencesExtension<WebAntdPreferencesExtension>({
    tabLabel: 'preferences.antd.tabLabel',
    title: 'preferences.antd.title',
    fields: [
      {
        component: 'switch',
        defaultValue: true,
        key: 'enableFormFullscreen',
        label: 'preferences.antd.fields.enableFormFullscreen.label',
        tip: 'preferences.antd.fields.enableFormFullscreen.tip',
      },
      {
        component: 'select',
        defaultValue: 'single',
        key: 'tenantMode',
        label: 'preferences.antd.fields.tenantMode.label',
        options: [
          {
            label: 'preferences.antd.fields.tenantMode.options.single.label',
            value: 'single',
          },
          {
            label: 'preferences.antd.fields.tenantMode.options.multi.label',
            value: 'multi',
          },
        ],
      },
      {
        component: 'number',
        componentProps: {
          max: 200,
          min: 10,
          step: 10,
        },
        defaultValue: 20,
        key: 'defaultTableSize',
        label: 'preferences.antd.fields.defaultTableSize.label',
      },
      {
        component: 'input',
        defaultValue: '',
        key: 'reportTitle',
        label: 'preferences.antd.fields.reportTitle.label',
        placeholder: 'preferences.antd.fields.reportTitle.placeholder',
      },
    ],
  });
