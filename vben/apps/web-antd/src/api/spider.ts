import { requestClient } from '#/api/request';

/* -------------------------------------------------------------------------- */
/* 类型                                                                        */
/* -------------------------------------------------------------------------- */
export interface Project {
  config?: Record<string, any>;
  created_at: string;
  description: string;
  engine: string;
  id: string;
  name: string;
  status: string;
  updated_at: string;
  workflow_id?: null | string;
}

export interface Workflow {
  graph: { edges: any[]; nodes: any[] };
  id: string;
  name: string;
  project_id: string;
  updated_at: string;
  version: number;
}

export interface RunRecord {
  created_at: string;
  duration_ms: number;
  error: string;
  finished_at?: null | string;
  id: string;
  priority: number;
  project_id: string;
  started_at?: null | string;
  stats: Record<string, any>;
  status: string;
  trigger: string;
}

export interface DataRecord {
  change_type: string;
  collected_at: string;
  content_hash: string;
  data: Record<string, any>;
  id: string;
  run_id?: null | string;
  source_url: string;
  unique_key: string;
  version: number;
}

export interface Schedule {
  cron: string;
  enabled: boolean;
  id: string;
  last_run_at?: null | string;
  last_status: string;
  name: string;
  next_run_at?: null | string;
  project_id: string;
  run_count: number;
  timezone: string;
}

export interface LoginProfile {
  check_expr: string;
  check_interval: number;
  check_type: string;
  check_url: string;
  created_at: string;
  id: string;
  last_check_at?: null | string;
  last_check_result: Record<string, any>;
  mode: string;
  name: string;
  site: string;
  status: string;
  visibility: string;
}

/* -------------------------------------------------------------------------- */
/* 项目                                                                        */
/* -------------------------------------------------------------------------- */
export const projectApi = {
  list: () => requestClient.get<Project[]>('/projects'),
  get: (id: string) => requestClient.get<Project>(`/projects/${id}`),
  create: (data: Partial<Project>) => requestClient.post<Project>('/projects', data),
  update: (id: string, data: Partial<Project>) => requestClient.patch<Project>(`/projects/${id}`, data),
  remove: (id: string) => requestClient.delete(`/projects/${id}`),
  stats: (id: string) => requestClient.get<any>(`/projects/${id}/stats`),
};

/* -------------------------------------------------------------------------- */
/* 工作流                                                                      */
/* -------------------------------------------------------------------------- */
export const workflowApi = {
  get: (projectId: string) => requestClient.get<Workflow>(`/projects/${projectId}/workflow`),
  save: (projectId: string, data: { graph: any; name?: string; note?: string }) =>
    requestClient.put<Workflow>(`/projects/${projectId}/workflow`, data),
  validate: (projectId: string, graph: any) =>
    requestClient.post<{ errors: string[]; valid: boolean }>(`/projects/${projectId}/workflow/validate`, { graph }),
  revisions: (projectId: string) => requestClient.get<any[]>(`/projects/${projectId}/workflow/revisions`),
  nodeCatalog: () => requestClient.get<any[]>('/system/nodes'),
};

/* -------------------------------------------------------------------------- */
/* 运行                                                                        */
/* -------------------------------------------------------------------------- */
export const runApi = {
  create: (projectId: string, data: { params?: any; priority?: number } = {}) =>
    requestClient.post<RunRecord>(`/projects/${projectId}/runs`, { ...data, trigger: 'manual' }),
  listByProject: (projectId: string, limit = 50) =>
    requestClient.get<RunRecord[]>(`/projects/${projectId}/runs?limit=${limit}`),
  list: (limit = 50) => requestClient.get<RunRecord[]>(`/runs?limit=${limit}`),
  get: (runId: string) => requestClient.get<any>(`/runs/${runId}`),
  cancel: (runId: string) => requestClient.post(`/runs/${runId}/cancel`),
  remove: (runId: string) => requestClient.delete(`/runs/${runId}`),
  retry: (runId: string) => requestClient.post<RunRecord>(`/runs/${runId}/retry`),
  tasks: (status?: string) => requestClient.get<any[]>(`/tasks${status ? `?status=${status}` : ''}`),
  queueStats: () => requestClient.get<any>('/queue/stats'),
};

/* -------------------------------------------------------------------------- */
/* 数据                                                                        */
/* -------------------------------------------------------------------------- */
export const exportApi = {
  list: () => requestClient.get<any[]>('/exports'),
  remove: (id: string) => requestClient.delete(`/exports/${id}`),
  cleanup: (data: { days?: number; ids?: string[]; status?: string } = {}) =>
    requestClient.post<{ files_removed: number; freed_bytes: number; ok: boolean; removed: number }>(
      '/exports/cleanup',
      data,
    ),
  download: (id: string) => requestClient.get<Blob>(`/exports/${encodeURIComponent(id)}/download`, { responseType: 'blob' }),
};

export const recordApi = {  list: (projectId: string, params: Record<string, any> = {}) => {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== null && v !== '') qs.set(k, String(v));
    }
    return requestClient.get<{ items: DataRecord[]; page: number; pageSize: number; total: number }>(
      `/projects/${projectId}/records?${qs.toString()}`,
    );
  },
  get: (id: string) => requestClient.get<any>(`/records/${id}`),
  remove: (id: string) => requestClient.delete(`/records/${id}`),
  export: (projectId: string, format: string) =>
    requestClient.post<any>('/records/export', { project_id: projectId, format }),
  exports: () => requestClient.get<any[]>('/exports'),
  download: (jobId: string) => requestClient.get<Blob>(`/exports/${encodeURIComponent(jobId)}/download`, { responseType: 'blob' }),
  purge: (projectId: string, days = 90) => requestClient.post(`/projects/${projectId}/records/purge?days=${days}`),
  purgeAll: (projectId: string) => requestClient.post(`/projects/${projectId}/records/purge?all=true`),
};

/* -------------------------------------------------------------------------- */
/* 定时                                                                        */
/* -------------------------------------------------------------------------- */
export const scheduleApi = {
  list: () => requestClient.get<Schedule[]>('/schedules'),
  create: (data: Partial<Schedule> & { project_id: string }) => requestClient.post<Schedule>('/schedules', data),
  update: (id: string, data: Partial<Schedule>) => requestClient.patch<Schedule>(`/schedules/${id}`, data),
  remove: (id: string) => requestClient.delete(`/schedules/${id}`),
  runNow: (id: string) => requestClient.post<{ run_id: string }>(`/schedules/${id}/run-now`),
  validateCron: (cron: string, timezone = 'Asia/Shanghai') =>
    requestClient.get<any>(`/schedules/validate/cron?cron=${encodeURIComponent(cron)}&timezone=${encodeURIComponent(timezone)}`),
};

/* -------------------------------------------------------------------------- */
/* 登录态                                                                      */
/* -------------------------------------------------------------------------- */
export const sessionApi = {
  list: () => requestClient.get<LoginProfile[]>('/sessions'),
  create: (data: any) => requestClient.post<LoginProfile>('/sessions', data),
  update: (id: string, data: any) => requestClient.patch<LoginProfile>(`/sessions/${id}`, data),
  remove: (id: string) => requestClient.delete(`/sessions/${id}`),
  check: (id: string) => requestClient.post<any>(`/sessions/${id}/check`),
  events: (id: string) => requestClient.get<any[]>(`/sessions/${id}/events`),
  capture: (id: string, data: any) => requestClient.post(`/sessions/${id}/capture`, data),
  mask: (id: string) => requestClient.get<any>(`/sessions/${id}/payload-mask`),
  takeovers: () => requestClient.get<any[]>('/takeovers'),
  takeoverAction: (id: string, action: string, extra: any = {}) =>
    requestClient.post(`/takeovers/${id}/action`, { action, ...extra }),
};

/* -------------------------------------------------------------------------- */
/* 系统                                                                        */
/* -------------------------------------------------------------------------- */
export const systemApi = {
  stats: () => requestClient.get<any>('/system/stats'),
  health: () => requestClient.get<any>('/system/health'),
  workers: () => requestClient.get<any[]>('/system/workers'),
  audit: (params: { action?: string; page?: number; page_size?: number } = {}) => {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) if (v) qs.set(k, String(v));
    return requestClient.get<any>(`/system/audit?${qs.toString()}`);
  },
  settings: () => requestClient.get<Record<string, any>>('/system/settings'),
  saveSetting: (key: string, value: any) => requestClient.put('/system/settings', { key, value }),
  notifyTest: (data: {
    text?: string; webhook?: string; secret?: string; channel?: string;
    to?: string[]; host?: string; port?: number; security?: string;
    username?: string; password?: string; from_addr?: string; from_name?: string;
  }) =>
    requestClient.post<any>('/system/notify/test', data),
  ocrEngines: () => requestClient.get<any>('/system/ocr/engines'),
  ocr: (data: { base64?: string; engine?: string; image_url?: string }) =>
    requestClient.post<any>('/system/ocr/recognize', data),
  probe: (data: { all_matches?: boolean; attr?: string; html?: string; kind?: string; selector?: string; url: string }) =>
    requestClient.post<any>('/system/selector/probe', data),
  detectList: (data: { selector: string; url: string }) => requestClient.post<any>('/system/selector/list', data),
  detectPagination: (data: { selector?: string; url: string }) =>
    requestClient.post<any>('/system/selector/pagination', data),
  autoSelector: (data: any) => requestClient.post<any>('/system/selector/auto', data),
  debugNode: (data: { node: any; graph?: { nodes: any[]; edges: any[] }; input?: unknown; preview_input?: boolean; project_id?: string; vars?: any }) =>
    requestClient.post<any>('/system/debug/node', data),
  checkUrl: (url: string) => requestClient.get<any>(`/system/security/check-url?url=${encodeURIComponent(url)}`),
  codes: () => requestClient.get<string[]>('/auth/codes'),
  userInfo: () => requestClient.get<any>('/auth/user-info'),
};

export const tenantApi = {
  current: () => requestClient.get<any>('/tenants/current'),
  quota: () => requestClient.get<any>('/tenants/quota'),
  update: (data: any) => requestClient.patch('/tenants/current', data),
};

export const userApi = {
  list: () => requestClient.get<any[]>('/users'),
  create: (data: any) => requestClient.post('/users', data),
  update: (id: string, data: any) => requestClient.patch(`/users/${id}`, data),
  disable: (id: string) => requestClient.delete(`/users/${id}`),
};

/* -------------------------------------------------------------------------- */
/* 通知中心                                                                    */
/* -------------------------------------------------------------------------- */
export interface NotificationRecord {
  channel: string;
  created_at: string;
  error: string;
  event: string;
  id: string;
  payload: Record<string, any>;
  response: string;
  run_id: string;
  status: string;
  target: string;
}

export interface NotificationEventOption {
  label: string;
  value: string;
}

export const notificationApi = {
  list: (params: { event?: string; page?: number; page_size?: number; status?: string } = {}) => {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== null && v !== '') qs.set(k, String(v));
    }
    return requestClient.get<{
      items: NotificationRecord[];
      page: number;
      pageSize: number;
      total: number;
    }>(`/notifications?${qs.toString()}`);
  },
  retry: (id: string) => requestClient.post(`/notifications/${id}/retry`),
  events: () =>
    requestClient.get<{
      defaults: string[];
      events: NotificationEventOption[];
    }>('/notifications/events'),
};

/* -------------------------------------------------------------------------- */
/* 账号级偏好（跨设备持久化）                                                  */
/* -------------------------------------------------------------------------- */
export const preferenceApi = {
  get: () =>
    requestClient.get<{
      defaults: any;
      preferences: Record<string, any>;
      updated_at?: null | string;
    }>('/users/me/preferences'),
  save: (preferences: Record<string, any>) =>
    requestClient.put<{ preferences: Record<string, any>; updated_at: string }>('/users/me/preferences', {
      preferences,
    }),
  reset: () => requestClient.delete('/users/me/preferences'),
};

export const accountApi = {
  getProfile: () => requestClient.get<any>('/users/me/profile'),
  updateProfile: (data: { display_name?: string; email?: string; password?: string }) =>
    requestClient.patch<{ changed: string[]; ok: boolean }>('/users/me/profile', data),
  changePassword: (old_password: string, new_password: string) =>
    requestClient.post('/auth/change-password', { old_password, new_password }),
  tokens: () => requestClient.get<any[]>('/auth/api-tokens'),
  createToken: (data: { name?: string; scopes?: string[]; expires_in_days?: number }) =>
    requestClient.post<any>('/auth/api-tokens', data),
  deleteToken: (id: string) => requestClient.delete(`/auth/api-tokens/${id}`),
  // 个人飞书机器人：任务通知发到自己的群
  getFeishu: () =>
    requestClient.get<{ webhook: string; secret: string; configured: boolean }>('/users/me/feishu'),
  saveFeishu: (data: { webhook: string; secret?: string }) =>
    requestClient.put<{ ok: boolean; webhook: string; configured: boolean }>('/users/me/feishu', data),
};

export const pluginApi = {
  list: () => requestClient.get<{ items: any[] }>('/plugins'),
  get: (name: string) => requestClient.get<any>(`/plugins/${encodeURIComponent(name)}`),
  save: (name: string, code: string) =>
    requestClient.put<any>(`/plugins/${encodeURIComponent(name)}`, { code }),
  remove: (name: string) => requestClient.delete(`/plugins/${encodeURIComponent(name)}`),
  download: (name: string) =>
    requestClient.get<Blob>(`/plugins/${encodeURIComponent(name)}/download`, {
      responseType: 'blob',
    }),
  upload: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return requestClient.post<any>('/plugins/upload', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
  },
};

export interface InboxMessage {
  id: string;
  level: 'error' | 'info' | 'success' | 'warning';
  title: string;
  body: string;
  link: string;
  source: string;
  payload: Record<string, any>;
  read: boolean;
  read_at: null | string;
  created_at: string;
  user_id: string;
}

export const inboxApi = {
  list: (params: { unread?: boolean; source?: string; limit?: number; offset?: number } = {}) => {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== null && v !== '') qs.set(k, String(v));
    }
    return requestClient.get<{ items: InboxMessage[]; unread: number }>(`/inbox?${qs.toString()}`);
  },
  unreadCount: () => requestClient.get<{ unread: number }>('/inbox/unread-count'),
  markRead: (id: string) => requestClient.post<{ ok: boolean }>(`/inbox/${id}/read`),
  markAllRead: () => requestClient.post<{ marked: number; ok: boolean }>('/inbox/read-all'),
  remove: (id: string) => requestClient.delete<{ ok: boolean }>(`/inbox/${id}`),
};
