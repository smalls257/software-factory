import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AutomationTriggersTab } from '../calm-studio/intake/AutomationTriggersTab';
import { applySandboxBindings, isSandboxEditable, sandboxChoiceFrom } from '../core/triggerSandbox';
import type { TriggerBinding, TriggerOverview } from '../core/triggerTypes';
import { createInitialFactoryState } from '../state/storeReducer';
import type { FactoryActions, FactoryContextValue } from '../state/storeTypes';
import { chooseOption } from './chooseOption';

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

const STACK: TriggerBinding = { kind: 'value', value: 'typescript' };
const CODESPACES: TriggerBinding = { kind: 'value', value: 'codespaces' };
const KEEP: TriggerBinding = { kind: 'value', value: true };
const KEEP_LABEL = 'Keep the Codespace if the run fails';

describe('applySandboxBindings', () => {
  it('writes lowercase literals and the keep flag for Codespaces', () => {
    expect(applySandboxBindings({}, { mode: 'Codespaces', keep: true })).toEqual({ sandbox_mode: CODESPACES, keep_sandbox_on_failure: KEEP });
  });

  it('writes no keep binding when unchecked', () => {
    expect(applySandboxBindings({}, { mode: 'Codespaces', keep: false })).toEqual({ sandbox_mode: CODESPACES });
  });

  it('drops a keep flag when the mode is not Codespaces', () => {
    expect(applySandboxBindings({}, { mode: 'Docker', keep: true })).toEqual({ sandbox_mode: { kind: 'value', value: 'docker' } });
  });

  it('writes nothing for the project default and removes earlier sandbox bindings', () => {
    const before = { stack: STACK, sandbox_mode: CODESPACES, keep_sandbox_on_failure: KEEP };
    expect(applySandboxBindings(before, { mode: null, keep: true })).toEqual({ stack: STACK });
  });

  it('leaves every other binding untouched', () => {
    const fromEvent: TriggerBinding = { kind: 'from_event', field: 'branch' };
    expect(applySandboxBindings({ stack: STACK, ref: fromEvent }, { mode: 'Codespaces', keep: true })).toMatchObject({ stack: STACK, ref: fromEvent });
  });
});

describe('bindings the sandbox editor cannot represent', () => {
  const FROM_EVENT_MODE: TriggerBinding = { kind: 'from_event', field: 'mode' };
  const UNKNOWN_MODE: TriggerBinding = { kind: 'value', value: 'Bespoke-VM' };
  const KEEP_FROM_EVENT: TriggerBinding = { kind: 'from_event', field: 'keep' };

  it.each([
    ['a from_event sandbox_mode', { stack: STACK, sandbox_mode: FROM_EVENT_MODE }],
    ['an unknown sandbox_mode string', { sandbox_mode: UNKNOWN_MODE }],
    ['a keep binding fed from the event', { sandbox_mode: CODESPACES, keep_sandbox_on_failure: KEEP_FROM_EVENT }],
    ['a keep binding with no mode to attach to', { keep_sandbox_on_failure: KEEP }],
  ])('passes %s through a save unchanged', (_name, bindings) => {
    expect(isSandboxEditable(bindings)).toBe(false);
    expect(applySandboxBindings(bindings, { mode: 'Docker', keep: false })).toEqual(bindings);
  });

  it('treats literal modes and keep flags as editable', () => {
    expect(isSandboxEditable({})).toBe(true);
    expect(isSandboxEditable({ sandbox_mode: CODESPACES, keep_sandbox_on_failure: KEEP })).toBe(true);
  });
});

describe('sandboxChoiceFrom', () => {
  it('reads mode and keep flag back from the bindings', () => {
    expect(sandboxChoiceFrom({ stack: STACK, sandbox_mode: CODESPACES, keep_sandbox_on_failure: KEEP })).toEqual({ mode: 'Codespaces', keep: true });
  });

  it('is the project default when no sandbox_mode is bound', () => {
    expect(sandboxChoiceFrom({ stack: STACK })).toEqual({ mode: null, keep: false });
  });
});

function overview(bindings: Record<string, TriggerBinding>): TriggerOverview {
  return { trigger: {
    id: 'trig-1', project_id: 'p1', name: 'Deploy', loop_ref: 'deliver@1', repo: 'org/ops-api', bindings,
    firing: { kind: 'pull_request' }, state: 'active', approval: 'none', concurrency: 'serialize',
  } };
}

function context(bindings: Record<string, TriggerBinding>) {
  const base = createInitialFactoryState('intake');
  const project = { id: 'p1', name: 'ops-api', description: '', status: 'Active' as const, settings: '{}', createdAt: '', updatedAt: '', repos: [{ projectId: 'p1', repo: 'org/ops-api' }] };
  const actions = { createTrigger: vi.fn().mockResolvedValue(true), updateTriggerBindings: vi.fn().mockResolvedValue(true), loadTriggerFirings: vi.fn(), loadProjectTriggers: vi.fn().mockResolvedValue(true) };
  const state = { ...base, projects: [project], selection: { ...base.selection, projectId: 'p1' }, triggers: [overview(bindings)] };
  mockUseFactory.mockReturnValue({ state, actions: actions as unknown as FactoryActions });
  return actions;
}

describe('trigger create form', () => {
  beforeEach(() => vi.restoreAllMocks());

  it('offers the keep checkbox only once Codespaces is chosen', () => {
    context({});
    render(<AutomationTriggersTab />);
    expect(screen.queryByRole('checkbox', { name: KEEP_LABEL })).toBeNull();
    chooseOption('Sandbox mode', 'Codespaces');
    expect(screen.getByRole('checkbox', { name: KEEP_LABEL })).toBeTruthy();
    chooseOption('Sandbox mode', 'Docker');
    expect(screen.queryByRole('checkbox', { name: KEEP_LABEL })).toBeNull();
  });

  it('creates the trigger with only the chosen literals', async () => {
    const actions = context({});
    render(<AutomationTriggersTab />);
    fireEvent.change(screen.getByLabelText('Trigger Name'), { target: { value: 'ci' } });
    chooseOption('Sandbox mode', 'Codespaces');
    fireEvent.click(screen.getByRole('checkbox', { name: KEEP_LABEL }));
    fireEvent.click(screen.getByRole('button', { name: '+ Create Trigger' }));
    await waitFor(() => expect(actions.createTrigger).toHaveBeenCalled());
    expect(actions.createTrigger.mock.calls[0][1].bindings).toEqual({ sandbox_mode: CODESPACES, keep_sandbox_on_failure: KEEP });
  });

  it('sends no sandbox bindings for the project default', async () => {
    const actions = context({});
    render(<AutomationTriggersTab />);
    fireEvent.change(screen.getByLabelText('Trigger Name'), { target: { value: 'ci' } });
    fireEvent.click(screen.getByRole('button', { name: '+ Create Trigger' }));
    await waitFor(() => expect(actions.createTrigger).toHaveBeenCalled());
    expect(actions.createTrigger.mock.calls[0][1].bindings ?? {}).toEqual({});
  });
});

describe('sandbox edit on an existing trigger', () => {
  const STORED = { stack: STACK, sandbox_mode: CODESPACES, keep_sandbox_on_failure: KEEP };

  function openEditor() {
    fireEvent.click(screen.getByRole('button', { name: 'Sandbox' }));
  }

  it('hydrates the checkbox from the stored bindings', () => {
    context(STORED);
    render(<AutomationTriggersTab />);
    openEditor();
    expect((screen.getByRole('checkbox', { name: KEEP_LABEL }) as HTMLInputElement).checked).toBe(true);
  });

  it('unchecking removes the keep binding and keeps stack', async () => {
    const actions = context(STORED);
    render(<AutomationTriggersTab />);
    openEditor();
    fireEvent.click(screen.getByRole('checkbox', { name: KEEP_LABEL }));
    fireEvent.click(screen.getByRole('button', { name: 'Save Sandbox' }));
    await waitFor(() => expect(actions.updateTriggerBindings).toHaveBeenCalled());
    expect(actions.updateTriggerBindings).toHaveBeenCalledWith('trig-1', { stack: STACK, sandbox_mode: CODESPACES });
  });

  it('switching away from Codespaces removes the keep binding and keeps stack', async () => {
    const actions = context(STORED);
    render(<AutomationTriggersTab />);
    openEditor();
    chooseOption('Sandbox mode of Deploy', 'Docker');
    fireEvent.click(screen.getByRole('button', { name: 'Save Sandbox' }));
    await waitFor(() => expect(actions.updateTriggerBindings).toHaveBeenCalled());
    expect(actions.updateTriggerBindings).toHaveBeenCalledWith('trig-1', { stack: STACK, sandbox_mode: { kind: 'value', value: 'docker' } });
  });
});

describe('sandbox editor on an event-bound trigger', () => {
  it('is read-only with a note, and offers no save that could drop the binding', () => {
    const actions = context({ sandbox_mode: { kind: 'from_event', field: 'mode' } });
    render(<AutomationTriggersTab />);
    fireEvent.click(screen.getByRole('button', { name: 'Sandbox' }));
    expect(screen.getByText('Sandbox mode comes from the event; edit it through the API.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Save Sandbox' })).toBeNull();
    expect(actions.updateTriggerBindings).not.toHaveBeenCalled();
  });
});
