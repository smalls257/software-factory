import { afterEach, describe, expect, it, vi } from 'vitest';
import type { TriggerOverview } from '../core/triggerTypes';
import { buildExecutionActions } from '../state/storeActions';
import { buildTriggerAndConvActions } from '../state/storeTriggerActions';
import { createHarness, stubFetch } from './storeHarness';

const overview = (id: string, projectId: string, bindings: Record<string, never> | object = {}): TriggerOverview => ({ trigger: {
  id, project_id: projectId, name: id, loop_ref: 'deliver@1', repo: 'org/x', bindings,
  firing: { kind: 'pull_request' }, state: 'active', approval: 'none', concurrency: 'serialize',
} } as TriggerOverview);

const names = (triggers: TriggerOverview[]) => triggers.map((t) => t.trigger.id);

function setup() {
  const harness = createHarness();
  return { harness, actions: buildTriggerAndConvActions(harness.dispatch) };
}

describe('trigger store actions', () => {
  afterEach(() => vi.restoreAllMocks());

  it('loadProjectTriggers replaces the list with the project triggers', async () => {
    stubFetch({ 'GET /api/projects/p1/triggers': { body: [overview('a', 'p1')] } });
    const { harness, actions } = setup();
    expect(await actions.loadProjectTriggers('p1')).toBe(true);
    expect(names(harness.state().triggers)).toEqual(['a']);
  });

  it('loadProjectTriggers surfaces the failure and leaves the list alone', async () => {
    stubFetch({ 'GET /api/projects/p1/triggers': { status: 503, body: { detail: 'orchestrator down' } } });
    const { harness, actions } = setup();
    expect(await actions.loadProjectTriggers('p1')).toBe(false);
    expect(harness.state().errors.triggers?.detail).toBe('orchestrator down');
    expect(harness.state().triggers).toEqual([]);
  });

  it('ignores a slow response for a project that is no longer the one being loaded', async () => {
    let releaseA: () => void = () => undefined;
    const gateA = new Promise<void>((resolve) => { releaseA = resolve; });
    stubFetch({
      'GET /api/projects/pA/triggers': async () => { await gateA; return { body: [overview('from-a', 'pA')] }; },
      'GET /api/projects/pB/triggers': { body: [overview('from-b', 'pB')] },
    });
    const { harness, actions } = setup();
    const slowA = actions.loadProjectTriggers('pA');
    await actions.loadProjectTriggers('pB');
    releaseA();
    await slowA;
    expect(names(harness.state().triggers)).toEqual(['from-b']);
  });

  it('updateTriggerBindings patches then reloads the project list and toasts', async () => {
    const bindings = { sandbox_mode: { kind: 'value', value: 'docker' } };
    const calls = stubFetch({
      'PATCH /api/triggers/t1': { body: overview('t1', 'p1', bindings).trigger },
      'GET /api/projects/p1/triggers': { body: [overview('t1', 'p1', bindings)] },
    });
    const { harness, actions } = setup();
    expect(await actions.updateTriggerBindings('t1', bindings as never)).toBe(true);
    expect(calls).toEqual(['PATCH /api/triggers/t1', 'GET /api/projects/p1/triggers']);
    expect(harness.state().triggers[0].trigger.bindings).toEqual(bindings);
    expect(harness.state().toasts.map((t) => t.message)).toEqual(['Trigger sandbox settings saved']);
  });

  it('updateTriggerBindings reports a refused patch and keeps the old list', async () => {
    stubFetch({ 'PATCH /api/triggers/t1': { status: 422, body: { detail: 'unknown binding' } } });
    const { harness, actions } = setup();
    expect(await actions.updateTriggerBindings('t1', {})).toBe(false);
    expect(harness.state().errors.triggers?.detail).toBe('unknown binding');
    expect(harness.state().toasts).toEqual([]);
  });

  it('keeps the newer load when a slower project-scope refresh for another project resolves last', async () => {
    let releaseA: () => void = () => undefined;
    const gateA = new Promise<void>((resolve) => { releaseA = resolve; });
    stubFetch({
      'GET /api/tasks': { body: [] },
      'GET /api/projects/pA/triggers': async () => { await gateA; return { body: [overview('from-a', 'pA')] }; },
      'GET /api/projects/pB/triggers': { body: [overview('from-b', 'pB')] },
    });
    const harness = createHarness();
    const exec = buildExecutionActions(harness.dispatch);
    const slowScopeA = exec.refreshProjectScope('pA');
    await exec.loadProjectTriggers('pB');
    releaseA();
    await slowScopeA;
    expect(names(harness.state().triggers)).toEqual(['from-b']);
  });
});
