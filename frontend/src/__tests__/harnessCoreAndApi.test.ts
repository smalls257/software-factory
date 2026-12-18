import { afterEach, describe, expect, it, vi } from 'vitest';
import { contextApi } from '../api/contextApi';
import { orchestratorApi } from '../api/orchestratorApi';
import { normalizeWireRunStatus } from '../core/harnessTypes';
import { buildHarnessActions } from '../state/storeHarnessActions';
import { createInitialFactoryState, factoryReducer, type StoreAction } from '../state/storeReducer';
import { STARTER_LOOPS } from '../core/starterLibrary';

function jsonResponse(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('harnessTypes pure helpers, API clients, and storeHarnessActions', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('normalizes SignalR and REST run statuses and returns null for unknown strings', () => {
    expect(normalizeWireRunStatus('run.started')).toBe('Running');
    expect(normalizeWireRunStatus('running')).toBe('Running');
    expect(normalizeWireRunStatus('run.completed')).toBe('Completed');
    expect(normalizeWireRunStatus('run.failed')).toBe('Failed');
    expect(normalizeWireRunStatus('run.gate_waiting')).toBe('WaitingGate');
    expect(normalizeWireRunStatus('waiting_gate')).toBe('WaitingGate');
    expect(normalizeWireRunStatus('queued')).toBe('Queued');
    expect(normalizeWireRunStatus('cancelled')).toBe('Cancelled');
    expect(normalizeWireRunStatus('unexpected.event')).toBeNull();
  });

  it('supports paged runs filtering, dry_run pin validation, and harnessApi wire endpoints', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse({
        items: [{ id: 'run-9', taskId: 'task-9', status: 'Completed', attempt: 1, startedAt: '', steps: [] }],
        total: 42,
        page: 2,
        limit: 10,
      }))
      .mockResolvedValueOnce(jsonResponse({
        id: 'pin-preview',
        namespace: 'local',
        loop_version_id: 'lv-1',
        bound_params: {},
        closure: { nodes: [], edges: [] },
        content_hash: 'h1',
      }));

    const paged = await orchestratorApi.listRunsPaged({
      projectId: 'proj-1',
      loopRef: STARTER_LOOPS.buildFeature,
      search: 'idempotency',
      page: 2,
      limit: 10,
    });
    expect(paged.total).toBe(42);
    expect(paged.page).toBe(2);
    expect(fetchSpy.mock.calls[0][0]).toContain('/api/runs?');
    expect(fetchSpy.mock.calls[0][0]).toContain('projectId=proj-1');
    expect(fetchSpy.mock.calls[0][0]).toContain(`loopRef=${encodeURIComponent(STARTER_LOOPS.buildFeature)}`);

    await contextApi.cutPin({ loop: STARTER_LOOPS.buildFeature, params: { stack: 'python' } }, true);
    expect(fetchSpy.mock.calls[1][0]).toBe('/context-api/pins?dry_run=true');
  });

  it('updates reducer state cleanly across storeHarnessActions (dry-run pin errors, platform settings, memories)', async () => {
    let state = createInitialFactoryState('studio');
    const dispatch = (action: StoreAction) => {
      state = factoryReducer(state, action);
    };
    const harnessActions = buildHarnessActions(dispatch);

    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ detail: 'Unpinned slot ${deploy_loop}' }, 422))
      .mockResolvedValueOnce(jsonResponse({
        writebackEnabled: true,
        cloudRegion: 'us-west-2',
        oidcRoleArn: 'arn:aws:iam::123456789012:role/factory',
        defaultSandboxMode: 'Codespaces',
      }))
      .mockResolvedValueOnce(jsonResponse({
        id: 'mem-1',
        content: 'Use decimal types for currency fields',
        memory_type: 'convention',
        scope: 'project',
        confidence: 0.95,
        score: 1.0,
      }))
      .mockResolvedValueOnce(jsonResponse({
        conversationId: 'conv-helper-1',
        assistantMessage: { id: 'msg-2', role: 'assistant', content: 'Verified helper ChatMessageResult wire shape.' },
      }));

    const dryPin = await harnessActions.validatePinDryRun({ loop: STARTER_LOOPS.deliverFeature });
    expect(dryPin).toBeNull();
    expect(state.studioSurface?.dryRunError).toContain('Unpinned slot');
    expect(state.errors.pins?.status).toBe(422);

    const savedSettings = await harnessActions.savePlatformSettings({
      writebackEnabled: true,
      cloudRegion: 'us-west-2',
      oidcRoleArn: 'arn:aws:iam::123456789012:role/factory',
      defaultSandboxMode: 'Codespaces',
    });
    expect(savedSettings).toBe(true);
    expect(state.sandboxMode).toBe('Codespaces');
    expect(state.harness?.platformSettings?.cloudRegion).toBe('us-west-2');

    const createdMem = await harnessActions.createMemory({
      content: 'Use decimal types for currency fields',
      memory_type: 'convention',
      scope: 'project',
      scope_id: 'proj-1',
      confidence: 0.95,
    });
    expect(createdMem).toBe(true);
    expect(state.harness?.memories).toHaveLength(1);
    expect(state.harness?.memories[0].id).toBe('mem-1');

    const helperReply = await harnessActions.askWorkbenchHelper('Explain gates', '{"workspace":"sessions"}');
    expect(helperReply).toBe('Verified helper ChatMessageResult wire shape.');
  });
});
