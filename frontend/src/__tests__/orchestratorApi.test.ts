import { afterEach, describe, expect, it, vi } from 'vitest';
import { orchestratorApi } from '../api/orchestratorApi';

describe('orchestratorApi.listRuns', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('unwraps paginated { items } responses from GET /api/runs', async () => {
    const mockRun = { id: 'run-1', status: 'Completed', taskId: 'task-1' };
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ items: [mockRun], total: 1, page: 1, limit: 25 }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );

    const runs = await orchestratorApi.listRuns();
    expect(runs).toEqual([mockRun]);
  });

  it('accepts bare Run[] responses from GET /api/runs', async () => {
    const mockRun = { id: 'run-2', status: 'Running', taskId: 'task-2' };
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify([mockRun]), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );

    const runs = await orchestratorApi.listRuns();
    expect(runs).toEqual([mockRun]);
  });
});

describe('orchestratorApi.releaseKeptSandbox', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('POSTs to the release endpoint and returns the outcome', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ outcome: 'released', name: 'octo-abc' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    const result = await orchestratorApi.releaseKeptSandbox('run-1');
    expect(result).toEqual({ outcome: 'released', name: 'octo-abc' });
    expect(String(spy.mock.calls[0][0])).toContain('/api/runs/run-1/release-kept-sandbox');
    expect((spy.mock.calls[0][1] as RequestInit).method).toBe('POST');
  });
});

describe('orchestratorApi.listWorkerReadiness', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('reads names-only readiness from GET /api/workers/readiness', async () => {
    const body = [{ workerId: 'factory-worker-1', secretNames: ['model_api_key'], githubMode: 'app', reportedAt: '2026-12-18T10:00:00+00:00', stale: false }];
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } }),
    );
    expect(await orchestratorApi.listWorkerReadiness()).toEqual(body);
    expect(fetchSpy.mock.calls[0][0]).toBe('/api/workers/readiness');
  });
});
