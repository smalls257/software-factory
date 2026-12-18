import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AutomationTriggersTab } from '../calm-studio/intake/AutomationTriggersTab';
import type { TriggerOverview } from '../core/triggerTypes';
import { createInitialFactoryState } from '../state/storeReducer';
import type { FactoryActions, FactoryContextValue } from '../state/storeTypes';

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

function project(id: string, name: string) {
  return { id, name, description: '', status: 'Active' as const, settings: '{}', createdAt: '', updatedAt: '', repos: [{ projectId: id, repo: `org/${name}` }] };
}

function overview(id: string, projectId: string, name: string): TriggerOverview {
  return { trigger: {
    id, project_id: projectId, name, loop_ref: 'deliver@1', repo: 'org/x', bindings: {},
    firing: { kind: 'pull_request' }, state: 'active', approval: 'none', concurrency: 'serialize',
  } };
}

function allProjectsContext() {
  const base = createInitialFactoryState('intake');
  const state = {
    ...base, projects: [project('p1', 'todo-app'), project('p2', 'other')], selection: { ...base.selection, projectId: null },
    triggers: [overview('t1', 'p1', 'factory-label'), overview('t2', 'p2', 'foreign-trigger')],
  };
  const actions = { loadProjectTriggers: vi.fn().mockResolvedValue(true), loadTriggerFirings: vi.fn() };
  mockUseFactory.mockReturnValue({ state, actions: actions as unknown as FactoryActions });
  return actions;
}

describe('triggers tab under All Projects', () => {
  it('loads the triggers of the project its create form targets and lists them', () => {
    const actions = allProjectsContext();
    render(<AutomationTriggersTab />);
    expect(actions.loadProjectTriggers).toHaveBeenCalledWith('p1');
    const row = screen.getByText('factory-label').closest('tr') as HTMLElement;
    expect(within(row).getByRole('button', { name: 'Sandbox' })).toBeTruthy();
  });

  it('does not list a trigger that belongs to another project', () => {
    allProjectsContext();
    render(<AutomationTriggersTab />);
    expect(screen.queryByText('foreign-trigger')).toBeNull();
  });
});
