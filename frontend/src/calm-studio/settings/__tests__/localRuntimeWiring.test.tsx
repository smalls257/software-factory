import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { harnessApi } from '../../../api/harnessApi';
import { AssistantTerminalDrawer } from '../../AssistantTerminalDrawer';
import { AgentBuilderView } from '../../studio/AgentBuilderView';
import { buildTerminalWsUrl, TerminalPane } from '../../../components/shared/TerminalPane';
import { LocalRuntimeCard } from '../LocalRuntimeCard';
import { GitHubSettingsCard } from '../GitHubSettingsCard';
import { SettingsWorkspace } from '../SettingsWorkspace';
import { buildHarnessActions } from '../../../state/storeHarnessActions';
import { createInitialFactoryState, factoryReducer, type StoreAction } from '../../../state/storeReducer';
import type { FactoryActions, FactoryContextValue, FactoryState } from '../../../state/storeTypes';
import { STARTER_LOOPS } from '../../../core/starterLibrary';
import { chooseOption } from '../../../__tests__/chooseOption';

vi.mock('@xterm/xterm', () => ({
  Terminal: class MockXTerm {
    cols = 100;
    rows = 30;
    loadAddon() {}
    open() {}
    focus() {}
    write() {}
    onData() { return { dispose: () => {} }; }
    dispose() {}
  },
}));

vi.mock('@xterm/addon-fit', () => ({
  FitAddon: class MockFitAddon {
    fit() {}
  },
}));

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../../../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

function makeContext(statePatch?: Partial<FactoryState>): FactoryContextValue {
  const base = createInitialFactoryState('settings');
  const state: FactoryState = {
    ...base,
    projects: [{
      id: 'proj-alpha', name: 'alpha-api', description: '', status: 'Active',
      settings: '{}', defaultLoopRef: STARTER_LOOPS.buildFeature,
      slotOverrides: {}, createdAt: '', updatedAt: '',
      repos: [{ projectId: 'proj-alpha', repo: 'org/alpha-api' }],
    }],
    providers: [
      {
        id: 'sso-cli-host', display_name: 'Local Host CLI (Enterprise SSO)', agent_provider: 'sso-cli-host',
        env_vars: { FACTORY_AUTH_MODE: 'ambient_sso' }, available_models: [], is_default: true, is_active: true,
      },
      {
        id: 'remote-api-host', display_name: 'Remote Endpoint', agent_provider: 'remote-api-host',
        env_vars: {}, available_models: [], is_default: false, is_active: true,
      },
    ],
    ...statePatch,
  };
  const actions = {
    switchShell: vi.fn(),
    updateSelection: vi.fn(),
    deleteProvider: vi.fn().mockResolvedValue(true),
    upsertProvider: vi.fn().mockResolvedValue(true),
    refreshProviderModels: vi.fn().mockResolvedValue(null),
    setDefaultLoopTemplate: vi.fn().mockResolvedValue(true),
    studioActions: { setStudioSurface: vi.fn() },
    harnessActions: {
      refreshPlatformSettings: vi.fn().mockResolvedValue(undefined),
      refreshLocalRuntimeStatus: vi.fn().mockResolvedValue(null),
      refreshGitHubAuthSettings: vi.fn().mockResolvedValue(null),
      toggleLocalCliForChat: vi.fn().mockResolvedValue(true),
      checkProviderAuth: vi.fn().mockResolvedValue(null),
      savePlatformSettings: vi.fn().mockResolvedValue(true),
      askWorkbenchHelper: vi.fn().mockResolvedValue('ok'),
    },
  } as unknown as FactoryActions;
  return { state, actions };
}

describe('Local Host CLI Runtime Card, Provider Ambient SSO Auth, and Terminal Runtime Switcher', () => {
  const openedSockets: Array<{ url: string; close: ReturnType<typeof vi.fn> }> = [];
  const OriginalWebSocket = globalThis.WebSocket;

  beforeEach(() => {
    openedSockets.length = 0;
    class StubWebSocket {
      static readonly OPEN = 1;
      readyState = 1;
      binaryType = 'blob';
      onopen: (() => void) | null = null;
      onmessage: ((e: unknown) => void) | null = null;
      onerror: (() => void) | null = null;
      onclose: ((e: { code: number; reason: string }) => void) | null = null;
      close = vi.fn();
      send = vi.fn();
      constructor(public url: string) {
        openedSockets.push({ url, close: this.close });
      }
    }
    globalThis.WebSocket = StubWebSocket as unknown as typeof WebSocket;
  });

  afterEach(() => {
    globalThis.WebSocket = OriginalWebSocket;
    vi.restoreAllMocks();
  });

  it('renders Connected vs Bridge Offline in LocalRuntimeCard and toggles toggleLocalCliForChat', () => {
    const base = createInitialFactoryState('settings');
    const offlineCtx = makeContext({
      harness: {
        ...base.harness!,
        localRuntime: {
          bridgeReachable: false,
          cliInstalled: false,
          version: null,
          bridgeUrl: 'http://host.docker.internal:4319',
          useLocalCliForChat: false,
        },
      },
    });
    mockUseFactory.mockReturnValue(offlineCtx);

    const { rerender } = render(<LocalRuntimeCard />);
    expect(screen.getByText('Bridge Offline (run ./scripts/studio-up.sh)')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Check Host CLI' }));
    expect(offlineCtx.actions.harnessActions?.refreshLocalRuntimeStatus).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: 'Local Host CLI' }));
    expect(offlineCtx.actions.harnessActions?.toggleLocalCliForChat).toHaveBeenCalledWith(true);

    const connectedCtx = makeContext({
      harness: {
        ...base.harness!,
        localRuntime: {
          bridgeReachable: true,
          cliInstalled: true,
          version: 'v1.9.4',
          bridgeUrl: 'http://host.docker.internal:4319',
          useLocalCliForChat: true,
        },
      },
    });
    mockUseFactory.mockReturnValue(connectedCtx);
    rerender(<LocalRuntimeCard />);

    expect(screen.getByText('Connected · v1.9.4')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Container' }));
    expect(connectedCtx.actions.harnessActions?.toggleLocalCliForChat).toHaveBeenCalledWith(false);
  });

  it('renders Ambient SSO (No API Key) badge only on ambient_sso providers and invokes checkProviderAuth', () => {
    const ctx = makeContext();
    mockUseFactory.mockReturnValue(ctx);

    render(<SettingsWorkspace />);
    expect(screen.getAllByText('Ambient SSO (No API Key)')).toHaveLength(1);

    const verifyButtons = screen.getAllByRole('button', { name: 'Verify Auth' });
    fireEvent.click(verifyButtons[0]);
    expect(ctx.actions.harnessActions?.checkProviderAuth).toHaveBeenCalledWith('sso-cli-host');

    const agentCtx = makeContext({
      providers: [
        {
          id: 'remote-api-host', display_name: 'Remote Endpoint', agent_provider: 'remote-api-host',
          env_vars: {}, available_models: [{ id: 'remote-model-a', context_window: 32000 }], is_default: true, is_active: true,
        },
        {
          id: 'sso-cli-host', display_name: 'Local Host CLI (Enterprise SSO)', agent_provider: 'sso-cli-host',
          env_vars: { FACTORY_AUTH_MODE: 'ambient_sso' },
          available_models: [{ id: 'tier-balanced', context_window: 200000 }, { id: 'tier-fast', context_window: 200000 }],
          is_default: false, is_active: true,
        },
      ],
    });
    mockUseFactory.mockReturnValue(agentCtx);
    render(<AgentBuilderView />);
    expect(screen.getByRole('button', { name: 'Model Binding' })).toHaveTextContent('remote-model-a');
    chooseOption('Provider', /\(sso-cli-host\)/);
    expect(screen.getByRole('button', { name: 'Model Binding' })).toHaveTextContent('tier-balanced');
  });

  it('switches AssistantTerminalDrawer chat badge & TerminalPane WebSocket URL between local_cli and container', () => {
    expect(buildTerminalWsUrl({ protocol: 'http:', host: 'localhost:5173' }, 'proj-alpha', 'helper', 100, 30, 'local_cli'))
      .toBe('ws://localhost:5173/api/projects/proj-alpha/terminal?role=helper&cols=100&rows=30&runtime=local_cli');

    const base = createInitialFactoryState('sessions');
    const chatCtx = makeContext({
      studioSurface: { ...base.studioSurface!, assistantOpen: true, assistantTab: 'chat' },
      harness: {
        ...base.harness!,
        localRuntime: { bridgeReachable: true, cliInstalled: true, version: 'v1.9.4', bridgeUrl: '', useLocalCliForChat: false },
      },
    });
    mockUseFactory.mockReturnValue(chatCtx);

    const { unmount } = render(<AssistantTerminalDrawer />);
    expect(screen.getByRole('button', { name: 'Container' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(screen.getByRole('button', { name: 'Local Host CLI' }));
    expect(chatCtx.actions.harnessActions?.toggleLocalCliForChat).toHaveBeenCalledWith(true);
    unmount();

    render(<TerminalPane projectId="proj-alpha" role="helper" runtimeMode="local_cli" />);
    expect(openedSockets).toHaveLength(1);
    expect(openedSockets[0].url).toContain('/api/projects/proj-alpha/terminal?role=helper&cols=100&rows=30&runtime=local_cli');

    fireEvent.click(screen.getByRole('button', { name: 'Container' }));
    expect(openedSockets).toHaveLength(2);
    expect(openedSockets[1].url).toContain('runtime=container');

    fireEvent.click(screen.getByRole('button', { name: 'Local Host CLI' }));
    expect(openedSockets).toHaveLength(3);
    expect(openedSockets[2].url).toContain('runtime=local_cli');
  });

  it('wires harnessApi and storeHarnessActions for local-runtime (with 404 grace) and provider auth-status', async () => {
    let state = createInitialFactoryState('settings');
    const dispatch = (action: StoreAction) => { state = factoryReducer(state, action); };
    const actions = buildHarnessActions(dispatch);

    const fetchSpy = vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(new Response('Not Found', { status: 404 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        bridgeReachable: true, cliInstalled: true, version: 'v2.0.1', bridgeUrl: 'http://127.0.0.1:4319',
      }), { status: 200, headers: { 'Content-Type': 'application/json' } }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        provider_id: 'sso-cli-host', auth_mode: 'ambient_sso', bridge_reachable: true, cli_installed: true, version: 'v2.0.1', codespaces_sso_ready: true,
      }), { status: 200, headers: { 'Content-Type': 'application/json' } }));

    const ignored404 = await actions.refreshLocalRuntimeStatus();
    expect(ignored404).toBeNull();
    expect(state.errors.settings).toBeUndefined();

    const loaded = await actions.refreshLocalRuntimeStatus();
    expect(loaded?.useLocalCliForChat).toBe(false);
    expect(state.harness?.localRuntime?.version).toBe('v2.0.1');

    const toggled = await actions.toggleLocalCliForChat(true);
    expect(toggled).toBe(true);
    expect(state.harness?.localRuntime?.useLocalCliForChat).toBe(true);
    expect(fetchSpy.mock.calls[2][0]).toBe('/api/settings/local-runtime');

    const auth = await actions.checkProviderAuth('sso-cli-host');
    expect(auth?.codespaces_sso_ready).toBe(true);
    expect(state.harness?.providerAuth?.['sso-cli-host']?.auth_mode).toBe('ambient_sso');
    expect(fetchSpy.mock.calls[3][0]).toBe('/context-api/providers/sso-cli-host/auth-status');
    expect(typeof harnessApi.getProviderAuthStatus).toBe('function');
  });

  it('renders GitHubSettingsCard as read-only readiness pills with the @login in PAT mode', () => {
    const base = createInitialFactoryState('settings');
    mockUseFactory.mockReturnValue(makeContext({
      hubSurface: { ...base.hubSurface!, githubStatus: { connected: true, mode: 'pat', login: 'octo-operator', repo_count: 14 } },
      harness: { ...base.harness!, githubAuth: { activeMode: 'pat', hasEnvPat: true, hasAppCredentials: true } },
    }));

    render(<GitHubSettingsCard />);
    expect(screen.getByText('App Key Ready')).toBeInTheDocument();
    expect(screen.getByText('Env Token Ready')).toBeInTheDocument();
    expect(screen.getByText('@octo-operator')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Clear Custom PAT' })).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Personal Access Token override')).not.toBeInTheDocument();
  });

  it('wires refreshGitHubAuthSettings (404 grace + 5xx sensor error) and has no save path', async () => {
    let state = createInitialFactoryState('settings');
    const dispatch = (action: StoreAction) => { state = factoryReducer(state, action); };
    const actions = buildHarnessActions(dispatch);

    const fetchSpy = vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(new Response('Not Found', { status: 404 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: 'Settings store unavailable' }), { status: 503 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        activeMode: 'pat', hasEnvPat: false, hasAppCredentials: true,
      }), { status: 200, headers: { 'Content-Type': 'application/json' } }));

    expect(await actions.refreshGitHubAuthSettings()).toBeNull();
    expect(state.errors.github).toBeUndefined();

    expect(await actions.refreshGitHubAuthSettings()).toBeNull();
    expect(state.errors.github?.status).toBe(503);
    expect(state.errors.github?.detail).toContain('Settings store unavailable');

    expect(await actions.refreshGitHubAuthSettings()).not.toBeNull();
    expect(state.harness?.githubAuth?.activeMode).toBe('pat');
    expect(fetchSpy.mock.calls[2][0]).toBe('/api/settings/github-auth');
    expect('saveGitHubAuthSettings' in actions).toBe(false);
  });
});
