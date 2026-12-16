import type { RouteRecordRaw } from 'vue-router';

const routes: RouteRecordRaw[] = [
  {
    name: 'GeoScreenRoot', path: '/dashboard/geo',
    meta: { title: '地理大屏', icon: 'lucide:globe-2', order: -9 },
    children: [{ name: 'GeoScreen', path: '', component: () => import('#/views/spider/geo/index.vue'),
      meta: { title: '地理大屏', icon: 'lucide:globe-2' } }],
  },
  {
    meta: {
      hideInMenu: true,
      icon: 'lucide:user',
      order: -20,
      title: '我的账号',
    },
    name: 'AccountRoot',
    path: '/account',
    children: [
      {
        name: 'Profile',
        path: 'profile',
        component: () => import('#/views/_core/profile/index.vue'),
        meta: { hideInMenu: true, icon: 'lucide:user', title: '个人中心' },
      },
    ],
  },
  {
    meta: {
      icon: 'lucide:waypoints',
      order: -10,
      title: '蛛网总览',
    },
    name: 'SpiderOverview',
    path: '/dashboard/overview',
    children: [
      {
        name: 'OverviewScreen',
        path: '',
        component: () => import('#/views/spider/overview/index.vue'),
        meta: {
          affixTab: true,
          icon: 'lucide:waypoints',
          title: '蛛网总览',
          hideInMenu: false,
        },
      },
    ],
  },
  {
    meta: {
      icon: 'lucide:boxes',
      order: 1,
      title: '采集项目',
    },
    name: 'SpiderProjects',
    path: '/spider',
    children: [
      {
        name: 'ProjectList',
        path: 'projects',
        component: () => import('#/views/spider/projects/index.vue'),
        meta: { icon: 'lucide:folder-kanban', title: '项目管理' },
      },
      {
        name: 'ProjectWorkflow',
        path: 'projects/:id',
        component: () => import('#/views/spider/workflow/index.vue'),
        meta: { hideInMenu: true, title: '工作流编排' },
      },
      {
        name: 'RunList',
        path: 'runs',
        component: () => import('#/views/spider/runs/index.vue'),
        meta: { icon: 'lucide:activity', title: '运行记录' },
      },
    ],
  },
  {
    meta: {
      icon: 'lucide:wrench',
      order: 1,
      title: '工具',
    },
    name: 'SpiderTools',
    path: '/tools',
    children: [
      {
        name: 'ToolList',
        path: '',
        component: () => import('#/views/spider/tools/index.vue'),
        meta: { icon: 'lucide:wrench', title: '工具' },
      },
      {
        name: 'ToolDetail',
        path: ':id',
        component: () => import('#/views/spider/tools/detail.vue'),
        meta: { hideInMenu: true, title: '工具详情' },
      },
    ],
  },
  {
    meta: {
      icon: 'lucide:database',
      order: 2,
      title: '数据资产',
    },
    name: 'SpiderData',
    path: '/data',
    children: [
      {
        name: 'RecordList',
        path: 'records',
        component: () => import('#/views/spider/records/index.vue'),
        meta: { icon: 'lucide:table-2', title: '数据记录' },
      },
      {
        name: 'ExportList',
        path: 'exports',
        component: () => import('#/views/spider/records/exports.vue'),
        meta: { icon: 'lucide:download', title: '导出中心' },
      },
    ],
  },
  {
    meta: {
      icon: 'lucide:calendar-clock',
      order: 3,
      title: '调度与登录',
    },
    name: 'SpiderSchedule',
    path: '/schedule',
    children: [
      {
        name: 'ScheduleList',
        path: 'schedules',
        component: () => import('#/views/spider/schedules/index.vue'),
        meta: { icon: 'lucide:calendar-check', title: '定时任务' },
      },
      {
        name: 'SessionList',
        path: 'sessions',
        component: () => import('#/views/spider/sessions/index.vue'),
        meta: { icon: 'lucide:key-round', title: '登录态管理' },
      },
    ],
  },
  {
    meta: {
      icon: 'lucide:settings-2',
      order: 4,
      title: '系统',
    },
    name: 'SpiderSystem',
    path: '/system',
    children: [
      {
        name: 'ApiDocs',
        path: 'api-docs',
        component: () => import('#/views/spider/system/api-docs.vue'),
        meta: { icon: 'lucide:book-open', title: 'API 文档' },
      },
      {
        name: 'WorkerList',
        path: 'workers',
        component: () => import('#/views/spider/system/workers.vue'),
        meta: { icon: 'lucide:cpu', title: '执行节点' },
      },
      {
        name: 'AuditList',
        path: 'audit',
        component: () => import('#/views/spider/system/audit.vue'),
        meta: { icon: 'lucide:scroll-text', title: '操作审计' },
      },
      {
        name: 'MemberList',
        path: 'members',
        component: () => import('#/views/spider/system/members.vue'),
        meta: { icon: 'lucide:users', title: '团队成员' },
      },
      {
        name: 'InboxCenter',
        path: 'inbox',
        component: () => import('#/views/spider/system/inbox.vue'),
        meta: { icon: 'lucide:inbox', title: '站内信' },
      },
      {
        name: 'NotificationCenter',
        path: 'notifications',
        component: () => import('#/views/spider/system/notifications.vue'),
        meta: { icon: 'lucide:bell-ring', title: '通知中心' },
      },
      {
        name: 'PluginManager',
        path: 'plugins',
        component: () => import('#/views/spider/system/plugins.vue'),
        meta: { icon: 'lucide:file-code-2', title: '插件管理' },
      },
      {
        name: 'SystemSettings',
        path: 'settings',
        component: () => import('#/views/spider/system/settings.vue'),
        meta: { icon: 'lucide:sliders-horizontal', title: '平台设置' },
      },
    ],
  },
];

export default routes;
