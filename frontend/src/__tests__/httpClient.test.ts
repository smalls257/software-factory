import { describe, expect, it, vi, afterEach } from 'vitest';
import { ApiError, requestJson } from '../api/httpClient';

describe('httpClient', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('returns parsed JSON on 200', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ ok: true }), { status: 200 })));
    const result = await requestJson<{ ok: boolean }>('/api/health');
    expect(result).toEqual({ ok: true });
  });

  it('returns undefined on 204', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(null, { status: 204 })));
    const result = await requestJson<void>('/api/runs/123');
    expect(result).toBeUndefined();
  });

  it('surfaces structured ApiError with JSON detail on 4xx/5xx', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify({ detail: 'loop ref not found' }), { status: 422 })),
    );
    await expect(requestJson('/context-api/pins', { method: 'POST', body: '{}' })).rejects.toMatchObject({
      name: 'ApiError',
      status: 422,
      endpoint: '/context-api/pins',
      detail: 'loop ref not found',
    });
  });

  it('surfaces status 0 ApiError on network failure instead of falling back', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('Connection refused'); }));
    try {
      await requestJson('/api/projects');
      expect.unreachable('Expected ApiError');
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError);
      const apiErr = err as ApiError;
      expect(apiErr.status).toBe(0);
      expect(apiErr.endpoint).toBe('/api/projects');
      expect(apiErr.detail).toContain('Connection refused');
    }
  });
});
