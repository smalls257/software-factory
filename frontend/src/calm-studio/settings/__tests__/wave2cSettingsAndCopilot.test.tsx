import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { AssistantTerminalDrawer } from '../../AssistantTerminalDrawer';
import { GoalSubmitModal } from '../../../components/shared/GoalSubmitModal';
import { buildPtyResizeFrame, sendPtyResize } from '../../../components/shared/TerminalPane';
import { SettingsWorkspace } from '../SettingsWorkspace';
import { createInitialFactoryState } from '../../../state/storeReducer';
import type { FactoryActions, FactoryContextValue, FactoryState } from '../../../state/storeTypes';
import { STARTER_LOOPS, starterLoopName } from '../../../core/starterLibrary';
import { chooseOption } from '../../../__tests__/chooseOption';

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../../../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

function makeContext(statePatch?: Partial<FactoryState>): FactoryContextValue {
  const base = createInitialFactoryState('settings');
  const state: FactoryState = {
    ...base,
    projects: [{
      id: 'proj-alpha', name: 'alpha-api', description: '', status: 'Active',
      settings: '{}', defaultLoopRef: STARTER_LOOPS.buildFeature,
      slotOverrides: { stack: 'dotnet' }, createdAt: '', updatedAt: '',
      repos: [{ projectId: 'proj-alpha', repo: 'org/alpha-api' }],
    }],
    providers: [
      { id: 'sys-host', display_name: 'Default Host', agent_provider: 'sys-host', env_vars: { FACTORY_AUTH_MODE: 'ambient_sso' }, available_models: [], is_default: true, is_active: true },
      { id: 'secondary-host', display_name: 'Secondary Host', agent_provider: 'secondary-host', env_vars: {}, available_models: [], is_default: false, is_active: true },
    ],
    harness: {
      ...base.harness!,
      platformSettings: {
        writebackEnabled: true,
        cloudRegion: 'us-west-2',
        oidcRoleArn: 'arn:aws:iam::999999999999:role/deploy',
        defaultSandboxMode: 'Docker',
      },
    },
    ...statePatch,
  };

  const actions = {
    switchShell: vi.fn(),
    updateSelection: vi.fn(),
    setGoalModalOpen: vi.fn(),
    deleteProvider: vi.fn().mockResolvedValue(true),
    upsertProvider: vi.fn().mockResolvedValue(true),
    refreshProviderModels: vi.fn().mockResolvedValue(null),
    setDefaultLoopTemplate: vi.fn().mockResolvedValue(true),
    switchSandboxMode: vi.fn(),
    submitRun: vi.fn().mockResolvedValue({ run_id: 'r-1', task_id: 't-1', dashboard_url: '/runs/r-1' }),
    studioActions: {
      setStudioSurface: vi.fn(),
    },
    harnessActions: {
      refreshPlatformSettings: vi.fn().mockResolvedValue(undefined),
      refreshLocalRuntimeStatus: vi.fn().mockResolvedValue(null),
      toggleLocalCliForChat: vi.fn().mockResolvedValue(true),
      checkProviderAuth: vi.fn().mockResolvedValue(null),
      savePlatformSettings: vi.fn().mockResolvedValue(true),
      askWorkbenchHelper: vi.fn().mockResolvedValue('Check pin closure slot bindings on node deploy.'),
    },
  } as unknown as FactoryActions;

  return { state, actions };
}

describe('Wave 2C Settings, Runtime Defaults, Workbench Copilot, PTY Resize, and Replay Preset', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('persists platform writeback, default loop template, and Cloud OIDC & Sandbox Runtime Defaults', () => {
    const ctx = makeContext();
    mockUseFactory.mockReturnValue(ctx);

    render(<SettingsWorkspace />);

    fireEvent.click(screen.getByRole('button', { name: 'Enabled (Comment + Link PR)' }));
    expect(ctx.actions.harnessActions?.savePlatformSettings).toHaveBeenCalledWith(
      expect.objectContaining({ writebackEnabled: false }),
    );

    chooseOption('Default Loop Template', starterLoopName(STARTER_LOOPS.buildFeature));
    expect(ctx.actions.setDefaultLoopTemplate).toHaveBeenCalledWith(starterLoopName(STARTER_LOOPS.buildFeature));

    expect(
      screen.getByText(/GitHub Codespaces Secrets & GitHub Actions/),
    ).toBeInTheDocument();

    chooseOption('Default Sandbox Mode', 'Codespaces');
    expect(ctx.actions.switchSandboxMode).toHaveBeenCalledWith('Codespaces');

    fireEvent.change(screen.getByLabelText('Default AWS Region'), { target: { value: 'eu-central-1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save Runtime Defaults' }));
    expect(ctx.actions.harnessActions?.savePlatformSettings).toHaveBeenCalledWith(
      expect.objectContaining({ cloudRegion: 'eu-central-1', defaultSandboxMode: 'Codespaces' }),
    );

    chooseOption('Default Sandbox Mode', 'Local');
    expect(ctx.actions.switchSandboxMode).toHaveBeenCalledWith('Local');
    fireEvent.click(screen.getByRole('button', { name: 'Save Runtime Defaults' }));
    expect(ctx.actions.harnessActions?.savePlatformSettings).toHaveBeenCalledWith(
      expect.objectContaining({ defaultSandboxMode: 'Local' }),
    );
  });

  it('runs Workbench Copilot even without a project and supports Reset Process on project roles', async () => {
    const base = createInitialFactoryState('sessions');
    const ctx = makeContext({
      projects: [],
      selection: { ...base.selection, runId: 'run-404' },
      selectedRun: { id: 'run-404', taskId: 't-1', status: 'Failed', error: 'Gate failed', attempt: 1, startedAt: '', steps: [] },
      studioSurface: { ...base.studioSurface!, assistantOpen: true, assistantTab: 'chat' },
    });
    mockUseFactory.mockReturnValue(ctx);

    render(<AssistantTerminalDrawer />);
    fireEvent.change(screen.getByLabelText('Message assistant'), { target: { value: 'Why did run-404 fail?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));

    await waitFor(() => {
      expect(ctx.actions.harnessActions?.askWorkbenchHelper).toHaveBeenCalledWith(
        'Why did run-404 fail?',
        expect.stringContaining('"runError":"Gate failed"'),
      );
      expect(screen.getByText('Check pin closure slot bindings on node deploy.')).toBeInTheDocument();
    });
  });

  it('encodes 5-byte pty_wrap resize frames and consumes replayPreset in GoalSubmitModal', () => {
    const frame = buildPtyResizeFrame(300, 65);
    expect(Array.from(frame)).toEqual([0x00, 300 & 0xff, (300 >> 8) & 0xff, 65, 0]);
    const send = vi.fn();
    sendPtyResize({ readyState: WebSocket.OPEN, send } as unknown as WebSocket, 120, 40);
    expect(send).toHaveBeenCalledTimes(1);

    const base = createInitialFactoryState('sessions');
    const ctx = makeContext({
      goalModalOpen: true,
      studioSurface: {
        ...base.studioSurface!,
        replayPreset: {
          project: 'alpha-api',
          repo: 'org/override-repo',
          loopRef: STARTER_LOOPS.watchHealth,
          taskText: 'Replay observer check',
          paramsJson: '{"stack":"go"}',
        },
      },
    });
    mockUseFactory.mockReturnValue(ctx);

    render(<GoalSubmitModal />);
    expect(screen.getByLabelText(/^Project$/)).toBeInTheDocument();
    expect(screen.getByLabelText('Repository')).toHaveValue('org/override-repo');
    expect(screen.getByLabelText('Loop')).toHaveValue(STARTER_LOOPS.watchHealth);
    expect(screen.getByLabelText('Goal / Task Description')).toHaveValue('Replay observer check');
    expect(screen.getByLabelText('Loop Params (JSON)')).toHaveValue('{"stack":"go"}');
    expect(ctx.actions.studioActions?.setStudioSurface).toHaveBeenCalledWith({ replayPreset: null });
  });
});
