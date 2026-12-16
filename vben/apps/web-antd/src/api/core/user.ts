import type { UserInfo } from '@vben/types';

import { requestClient } from '#/api/request';

/**
 * 获取用户信息（Python 后端 /api/auth/user-info）
 */
export async function getUserInfoApi() {
  return requestClient.get<UserInfo>('/auth/user-info');
}
