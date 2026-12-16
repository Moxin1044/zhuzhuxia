import { baseRequestClient, requestClient } from '#/api/request';

export namespace AuthApi {
  /** 登录接口参数 */
  export interface LoginParams {
    password?: string;
    tenant?: string;
    username?: string;
  }

  /** 登录接口返回值 */
  export interface LoginResult {
    accessToken: string;
    refreshToken?: string;
    tenant?: Record<string, any>;
    user?: Record<string, any>;
  }

  export interface RefreshTokenResult {
    access_token: string;
    refresh_token: string;
  }
}

/**
 * 登录（适配 Python 后端的 snake_case 返回）
 */
export async function loginApi(data: AuthApi.LoginParams) {
  // 登录必须走不带鉴权拦截器的 client：requestClient 的 401 处理会尝试刷新 token
  // 或跳转重新登录，导致密码错误时请求挂起、按钮一直转圈。
  const res: any = await baseRequestClient.post('/auth/login', data);
  const body = res?.data ?? res;
  return {
    accessToken: body?.access_token ?? '',
    refreshToken: body?.refresh_token ?? '',
    tenant: body?.tenant,
    user: body?.user,
  } as AuthApi.LoginResult;
}

/**
 * 刷新 accessToken
 */
export async function refreshTokenApi(refreshToken?: string) {
  const response = await baseRequestClient.post<{ data: AuthApi.RefreshTokenResult }>('/auth/refresh', {
    refresh_token: refreshToken,
  });
  return response.data;
}

/**
 * 退出登录
 */
export async function logoutApi(accessToken?: null | string) {
  return baseRequestClient.post('/auth/logout', undefined, {
    headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
  });
}

/**
 * 获取用户权限码
 */
export async function getAccessCodesApi() {
  return requestClient.get<string[]>('/auth/codes');
}
