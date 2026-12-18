import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Run } from '../core/executionTypes';
import { buildExecutionActions } from '../state/storeActions';
import { createInitialFactoryState } from '../state/storeReducer';
import { createHarness, stubFetch } from './storeHarness';

const KEPT = { id: 'run-1', taskId: 't1', status: 'Failed', attempt: 1, startedAt: '2026-12-17T09:00:00Z', keptSandboxName: 'octo-abc', keptSandboxExpiresAt: '2026-12-18T09:12:00+00:00' } as Run;
const CLEARED = { ...KEPT, keptSandboxName: null, keptSandboxExpiresAt: null } as Run;
const RELEASE = 'POST /api/runs/run-1/release-kept-sandbox';

const refreshRoutes = (run: Run) => ({
  'GET /api/runs/run-1': { body: run },
  'GET /api/runs/run-1/steps': { body: [] },
  'GET /api/runs/run-1/cycles': { body: [] },
  'GET /api/runs/run-1/tree': { body: { id: 'run-1', children: [] } },
  'GET /api/runs/run-1/pr-summary': { body: null },
  'GET /api/runs/run-1/output': { body: { chunks: [], lastSeq: 0, total: 0 } },
});

function setup() {
  const harness = createHarness({ ...createInitialFactoryState('sessions'), selectedRun: KEPT });
  return { harness, actions: buildExecutionActions(harness.dispatch) };
}

describe('releaseKeptSandbox', () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it('refreshes the run after a release so the card disappears, and says the Codespace was deleted', async () => {
    stubFetch({ [RELEASE]: { body: { outcome: 'released', name: 'octo-abc' } }, ...refreshRoutes(CLEARED) });
    const { harness, actions } = setup();
    expect(await actions.releaseKeptSandbox('run-1')).toBe(true);
    expect(harness.state().selectedRun?.keptSandboxName).toBeNull();
    expect(harness.state().toasts.map((t) => t.message)).toEqual(['Codespace deleted']);
    expect(harness.state().errors.runDetail).toBeUndefined();
  });

  it('explains an already-gone Codespace and still clears the card', async () => {
    stubFetch({ [RELEASE]: { body: { outcome: 'already_gone', name: 'octo-abc' } }, ...refreshRoutes(CLEARED) });
    const { harness, actions } = setup();
    await actions.releaseKeptSandbox('run-1');
    expect(harness.state().selectedRun?.keptSandboxName).toBeNull();
    expect(harness.state().toasts[0].message).toMatch(/no longer has it/);
  });

  it('keeps the card and quotes the server detail on a 409', async () => {
    stubFetch({ [RELEASE]: { status: 409, body: { detail: 'run run-1 has no kept sandbox' } } });
    const { harness, actions } = setup();
    expect(await actions.releaseKeptSandbox('run-1')).toBe(false);
    expect(harness.state().selectedRun?.keptSandboxName).toBe('octo-abc');
    expect(harness.state().errors.runDetail?.status).toBe(409);
    expect(harness.state().toasts).toMatchObject([{ tone: 'error', message: 'Could not release the Codespace: run run-1 has no kept sandbox' }]);
  });

  it('keeps the card and quotes the token or account explanation on a 502', async () => {
    const detail = 'GitHub refused the delete: the token lacks the codespace scope';
    stubFetch({ [RELEASE]: { status: 502, body: { detail } } });
    const { harness, actions } = setup();
    expect(await actions.releaseKeptSandbox('run-1')).toBe(false);
    expect(harness.state().selectedRun?.keptSandboxName).toBe('octo-abc');
    expect(harness.state().errors.runDetail?.detail).toBe(detail);
    expect(harness.state().toasts).toMatchObject([{ tone: 'error', message: `Could not release the Codespace: ${detail}` }]);
  });
});
