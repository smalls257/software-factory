import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { GoalSubmitModal } from '../components/shared/GoalSubmitModal';
import { EngineDefaultsFields } from '../calm-studio/settings/EngineDefaultsFields';
import { defaultEngineFor, issueRunPlacement } from '../core/engineChoice';
import { STARTER_LOOPS } from '../core/starterLibrary';
import { createInitialFactoryState } from '../state/storeReducer';
import type { FactoryActions, FactoryContextValue, FactoryState } from '../state/storeTypes';
import { chooseOption, optionLabels } from './chooseOption';

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

// An invented third engine proves the options come from settings, not from a list in the source.
const SETTINGS = {
  writebackEnabled: true, cloudRegion: '', oidcRoleArn: '', defaultSandboxMode: 'Docker' as const,
  defaultEngines: { docker: 'alpha', local: 'beta', codespaces: 'beta' },
  engines: [{ id: 'alpha', label: 'Alpha Engine' }, { id: 'beta', label: 'Beta Engine' }, { id: 'zeta', label: 'Zeta Engine' }],
};

function openDialog(projectDefaultEngine?: string, sandboxMode: 'Docker' | 'Local' = 'Docker') {
  const base = createInitialFactoryState('intake');
  const state: FactoryState = {
    ...base, goalModalOpen: true, sandboxMode,
    harness: { ...base.harness!, platformSettings: SETTINGS },
    projects: [{
      id: 'p1', name: 'ops-api', description: '', status: 'Active', settings: '{}', createdAt: '', updatedAt: '',
      defaultLoopRef: STARTER_LOOPS.deliverFeature, defaultEngine: projectDefaultEngine, repos: [{ projectId: 'p1', repo: 'org/ops-api' }],
    }],
  };
  const submitRun = vi.fn().mockResolvedValue({ run_id: 'r', task_id: 't', dashboard_url: '' });
  const actions = { setGoalModalOpen: vi.fn(), submitRun } as unknown as FactoryActions;
  mockUseFactory.mockReturnValue({ state, actions });
  render(<GoalSubmitModal />);
  return submitRun;
}

async function submitTask(submitRun: ReturnType<typeof vi.fn>) {
  fireEvent.change(screen.getByLabelText('Goal / Task Description'), { target: { value: 'Fix it' } });
  fireEvent.click(screen.getByRole('button', { name: 'Submit Run' }));
  await waitFor(() => expect(submitRun).toHaveBeenCalled());
  return submitRun.mock.calls[0][0];
}

describe('Engine choice in the Submit Run dialog', () => {
  beforeEach(() => vi.clearAllMocks());

  it('offers exactly the engines the platform settings list, including an invented one', () => {
    openDialog();
    expect(optionLabels('Engine')).toEqual(['Alpha Engine', 'Beta Engine', 'Zeta Engine']);
  });

  it('starts on the platform default for the sandbox mode and sends it as engine', async () => {
    const request = await submitTask(openDialog());
    expect(request).toMatchObject({ sandbox_mode: 'Docker', engine: 'alpha' });
  });

  it('prefers the project default over the platform default', async () => {
    const request = await submitTask(openDialog('zeta'));
    expect(request.engine).toBe('zeta');
  });

  it('re-applies the platform default when the sandbox mode changes, until the user picks an engine', async () => {
    const submitRun = openDialog();
    chooseOption('Sandbox Mode', 'Local');
    expect(screen.getByRole('button', { name: 'Engine' })).toHaveTextContent('Beta Engine');
    chooseOption('Engine', 'Zeta Engine');
    chooseOption('Sandbox Mode', 'Docker');
    expect(screen.getByRole('button', { name: 'Engine' })).toHaveTextContent('Zeta Engine');
    expect((await submitTask(submitRun)).engine).toBe('zeta');
  });

  it('no longer shows the hard-coded Docker-runs-pi hint', () => {
    openDialog();
    expect(screen.queryByText(/pi agents only/)).not.toBeInTheDocument();
  });
});

describe('Engine choice helpers and settings', () => {
  it('resolves project default, then platform default, then nothing', () => {
    expect(defaultEngineFor('zeta', SETTINGS, 'Local')).toBe('zeta');
    expect(defaultEngineFor(null, SETTINGS, 'Local')).toBe('beta');
    expect(defaultEngineFor(null, null, 'Local')).toBe('');
  });

  it('carries sandbox_mode and engine on an issue run, and omits an unknown engine', () => {
    expect(issueRunPlacement(null, SETTINGS, 'Codespaces')).toEqual({ sandbox_mode: 'Codespaces', engine: 'beta' });
    expect(issueRunPlacement(null, null, 'Docker')).toEqual({ sandbox_mode: 'Docker' });
  });

  it('edits one default per sandbox mode from the settings catalog', () => {
    const onChange = vi.fn();
    render(<EngineDefaultsFields modes={['Docker', 'Local']} catalog={SETTINGS} value={SETTINGS.defaultEngines} onChange={onChange} />);
    chooseOption('Default Engine: Local', 'Zeta Engine');
    expect(onChange).toHaveBeenCalledWith({ ...SETTINGS.defaultEngines, local: 'zeta' });
  });
});

describe('Platform settings write', () => {
  it('sends the chosen defaults back but never the read-only engine catalog', async () => {
    const { harnessApi } = await import('../api/harnessApi');
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('{}', { status: 200 }));
    await harnessApi.updatePlatformSettings(SETTINGS);
    const sent = JSON.parse(String(fetchSpy.mock.calls[0][1]?.body));
    expect(sent.defaultEngines).toEqual(SETTINGS.defaultEngines);
    expect(sent).not.toHaveProperty('engines');
    fetchSpy.mockRestore();
  });
});
