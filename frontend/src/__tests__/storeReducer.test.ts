import { describe, expect, it } from 'vitest';
import { createInitialFactoryState, factoryReducer } from '../state/storeReducer';
import { STARTER_LOOPS, starterLoopName } from '../core/starterLibrary';

describe('storeReducer', () => {
  it('defaults to sessions and preserves active selection when switching Calm Studio workspaces', () => {
    let state = createInitialFactoryState();
    expect(state.activeShell).toBe('sessions');

    state = factoryReducer(state, {
      type: 'SET_SELECTION',
      patch: { projectId: 'proj-1', runId: 'run-42', loopName: starterLoopName(STARTER_LOOPS.deliverFeature), loopVersion: 1 },
    });

    state = factoryReducer(state, { type: 'SET_SHELL', shellId: 'intake' });
    expect(state.activeShell).toBe('intake');
    expect(state.selection.projectId).toBe('proj-1');
    expect(state.selection.runId).toBe('run-42');
    expect(state.selection.loopName).toBe(starterLoopName(STARTER_LOOPS.deliverFeature));
    expect(state.selection.loopVersion).toBe(1);
  });

  it('surfaces ApiError per resource without mutating data with fake fallbacks', () => {
    let state = createInitialFactoryState('sessions');
    state = factoryReducer(state, {
      type: 'SET_ERROR',
      resource: 'runs',
      error: {
        status: 503,
        endpoint: '/api/runs',
        detail: 'Orchestrator unavailable',
        occurredAt: '2026-12-12T00:00:00Z',
      },
    });

    expect(state.errors.runs?.status).toBe(503);
    expect(state.errors.runs?.detail).toBe('Orchestrator unavailable');
    expect(state.runs).toEqual([]);
  });

  it('removes a deleted trigger immediately via REMOVE_TRIGGER', () => {
    const mk = (id: string) => ({
      trigger: {
        id, project_id: 'p-1', name: `trig-${id}`, loop_ref: 'single_pass@2', repo: 'o/r',
        bindings: {}, firing: { kind: 'manual' }, state: 'active', approval: 'none', concurrency: 'serialize',
      },
      last_firing: null,
      last_event_received: null,
      update_available: false,
      latest_version: 2,
    });
    let state = factoryReducer(createInitialFactoryState('intake'), {
      type: 'MERGE_STATE',
      patch: { triggers: [mk('t-1'), mk('t-2')] },
    });
    state = factoryReducer(state, { type: 'REMOVE_TRIGGER', id: 't-1' });
    expect(state.triggers.map((t) => t.trigger.id)).toEqual(['t-2']);
  });

  it('normalizes wire run statuses on APPLY_RUN_STATUS and preserves WaitingGate when status is omitted on PrUrlSaved', () => {
    const initialRun = {
      id: 'run-77',
      taskId: 'task-77',
      status: 'Queued' as const,
      attempt: 1,
      startedAt: '2026-12-13T00:00:00Z',
      steps: [],
    };
    let state = factoryReducer(createInitialFactoryState('sessions'), {
      type: 'MERGE_STATE',
      patch: { runs: [initialRun], selectedRun: initialRun },
    });

    state = factoryReducer(state, { type: 'APPLY_RUN_STATUS', runId: 'run-77', status: 'run.started' });
    expect(state.runs[0].status).toBe('Running');
    expect(state.selectedRun?.status).toBe('Running');

    state = factoryReducer(state, { type: 'APPLY_RUN_STATUS', runId: 'run-77', status: 'run.gate_waiting' });
    expect(state.runs[0].status).toBe('WaitingGate');
    expect(state.selectedRun?.status).toBe('WaitingGate');

    // Simulates SignalR onPrUrlSaved: must attach prUrl WITHOUT clobbering WaitingGate back to Running
    state = factoryReducer(state, {
      type: 'APPLY_RUN_STATUS',
      runId: 'run-77',
      prUrl: 'https://github.com/org/repo/pull/99',
    });
    expect(state.runs[0].status).toBe('WaitingGate');
    expect(state.runs[0].prUrl).toBe('https://github.com/org/repo/pull/99');
    expect(state.selectedRun?.status).toBe('WaitingGate');
    expect(state.selectedRun?.prUrl).toBe('https://github.com/org/repo/pull/99');

    state = factoryReducer(state, { type: 'APPLY_RUN_STATUS', runId: 'run-77', status: 'run.completed' });
    expect(state.runs[0].status).toBe('Completed');

    state = factoryReducer(state, { type: 'APPLY_RUN_STATUS', runId: 'run-77', status: 'run.failed', error: 'Test suite failed' });
    expect(state.runs[0].status).toBe('Failed');
    expect(state.runs[0].error).toBe('Test suite failed');
  });

  it('merges SET_TRIGGER_FIRINGS per trigger without wiping sibling triggers', () => {
    const firingA = {
      id: 'f-a1', trigger_id: 'trig-a', status: 'completed', event_fields: {}, created_at: '2026-12-13T00:00:00Z',
    } as never;
    const firingB = {
      id: 'f-b1', trigger_id: 'trig-b', status: 'pending_approval', event_fields: {}, created_at: '2026-12-13T00:01:00Z',
    } as never;

    let state = createInitialFactoryState('intake');
    state = factoryReducer(state, { type: 'SET_TRIGGER_FIRINGS', triggerId: 'trig-a', firings: [firingA] });
    state = factoryReducer(state, { type: 'SET_TRIGGER_FIRINGS', triggerId: 'trig-b', firings: [firingB] });

    expect(state.triggerFirings['trig-a']).toEqual([firingA]);
    expect(state.triggerFirings['trig-b']).toEqual([firingB]);
  });
});
