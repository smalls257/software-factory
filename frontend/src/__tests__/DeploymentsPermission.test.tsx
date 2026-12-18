import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { GitHubCicdTab } from '../components/shared/GitHubCicdTab';
import { buildRegistryActions } from '../state/storeRegistryActions';
import { createInitialFactoryState, factoryReducer, type StoreAction } from '../state/storeReducer';

const permissionRefusal = () => new Response(
  JSON.stringify({ error: 'Resource not accessible by integration', reason: 'github_permission_missing', permission: 'deployments=read' }),
  { status: 403 },
);

function stubGitHub(deploymentsResponse: () => Response) {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) =>
    String(url).includes('/deployments') ? deploymentsResponse() : new Response('[]', { status: 200 }),
  );
}

function newStore() {
  let state = createInitialFactoryState('intake');
  const dispatch = (action: StoreAction) => { state = factoryReducer(state, action); };
  return { actions: buildRegistryActions(dispatch), read: () => state };
}

function renderPanel(deploymentsUnavailable: string | null) {
  render(
    <GitHubCicdTab
      activeRepo="org/ops-api" runs={[]} workflowRuns={[]} workflowJobs={[]} selectedWorkflowRunId={null}
      deployments={[]} deploymentsUnavailable={deploymentsUnavailable} busy={false}
      onRefreshCicd={vi.fn()} onLoadJobs={vi.fn()} onDispatchWorkflow={vi.fn()} onApproveGate={vi.fn()} onRejectGate={vi.fn()}
    />,
  );
}

describe('deployments read refused by GitHub', () => {
  afterEach(() => vi.restoreAllMocks());

  it('records the missing permission without an error or toast', async () => {
    stubGitHub(permissionRefusal);
    const { actions, read } = newStore();
    expect(await actions.refreshCicd('org/ops-api')).toBe(true);
    expect(read().hubSurface?.deploymentsUnavailable).toBe('deployments=read');
    expect(read().errors.github ?? null).toBeNull();
    expect(read().errors.runDetail ?? null).toBeNull();
    expect(read().toasts).toHaveLength(0);
  });

  it('clears the notice on the next successful load', async () => {
    stubGitHub(permissionRefusal);
    const { actions, read } = newStore();
    await actions.refreshCicd('org/ops-api');
    stubGitHub(() => new Response('[]', { status: 200 }));
    await actions.refreshCicd('org/ops-api');
    expect(read().hubSurface?.deploymentsUnavailable).toBeNull();
  });

  it('still files any other failure under the github error channel', async () => {
    stubGitHub(() => new Response(JSON.stringify({ error: 'boom' }), { status: 502 }));
    const { actions, read } = newStore();
    expect(await actions.refreshCicd('org/ops-api')).toBe(false);
    expect(read().errors.github?.status).toBe(502);
  });

  it('a 403 without the permission reason is still an error', async () => {
    stubGitHub(() => new Response(JSON.stringify({ error: 'forbidden' }), { status: 403 }));
    const { actions, read } = newStore();
    expect(await actions.refreshCicd('org/ops-api')).toBe(false);
    expect(read().errors.github?.status).toBe(403);
  });

  it('a rate-limit 429 is a normal github error, not a permission notice', async () => {
    stubGitHub(() => new Response(JSON.stringify({ error: 'slow down', reason: 'github_rate_limited', retry_after_seconds: 30 }), { status: 429 }));
    const { actions, read } = newStore();
    expect(await actions.refreshCicd('org/ops-api')).toBe(false);
    expect(read().errors.github?.status).toBe(429);
    expect(read().hubSurface?.deploymentsUnavailable).toBeNull();
  });

  it('panel explains the permission instead of claiming there are no deployments', () => {
    renderPanel('deployments=read');
    expect(screen.getByRole('alert').textContent).toContain("Can't read deployments");
    expect(screen.getByRole('alert').textContent).toContain('deployments=read');
    expect(screen.queryByText(/No deployments found/)).toBeNull();
  });

  it('panel keeps the empty message when nothing is wrong', () => {
    renderPanel(null);
    expect(screen.getByText(/No deployments found/)).toBeTruthy();
  });
});
