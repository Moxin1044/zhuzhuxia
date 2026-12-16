import { beforeEach, describe, expect, it, vi } from 'vitest';

const { post, authenticatedPost } = vi.hoisted(() => ({
  post: vi.fn(),
  authenticatedPost: vi.fn(),
}));

vi.mock('#/api/request', () => ({
  baseRequestClient: { post },
  requestClient: { post: authenticatedPost },
}));

import { loginApi, logoutApi, refreshTokenApi } from './auth';

describe('authentication API', () => {
  beforeEach(() => vi.clearAllMocks());

  it('maps both login tokens from the backend response', async () => {
    post.mockResolvedValue({ data: { access_token: 'access', refresh_token: 'refresh' } });
    await expect(loginApi({ username: 'test', password: 'test' })).resolves.toMatchObject({
      accessToken: 'access', refreshToken: 'refresh',
    });
  });

  it('sends the refresh token and unwraps the new token pair', async () => {
    post.mockResolvedValue({ data: { access_token: 'new-access', refresh_token: 'new-refresh' } });
    await expect(refreshTokenApi('old-refresh')).resolves.toEqual({
      access_token: 'new-access', refresh_token: 'new-refresh',
    });
    expect(post).toHaveBeenCalledWith('/auth/refresh', { refresh_token: 'old-refresh' });
  });

  it('logs out without re-entering the authentication interceptor', async () => {
    post.mockRejectedValue(new Error('expired'));
    await expect(logoutApi('expired-access')).rejects.toThrow('expired');
    expect(post).toHaveBeenCalledWith('/auth/logout', undefined, {
      headers: { Authorization: 'Bearer expired-access' },
    });
    expect(authenticatedPost).not.toHaveBeenCalled();
  });
});
