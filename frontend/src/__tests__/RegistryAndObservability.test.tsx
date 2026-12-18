import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { AllIssuesTab } from '../calm-studio/intake/AllIssuesTab';
import { OrgRegistryWorkspace } from '../calm-studio/registry/OrgRegistryWorkspace';
import { SettingsWorkspace } from '../calm-studio/settings/SettingsWorkspace';
import { PinRecipeCard } from '../components/shared/PinRecipeCard';
import { createInitialHubSurfaceState } from '../core/registrySourceTypes';
import { buildRegistryActions } from '../state/storeRegistryActions';
import { createInitialFactoryState, factoryReducer, type StoreAction } from '../state/storeReducer';
import type { FactoryActions, FactoryContextValue, FactoryState } from '../state/storeTypes';
import { STARTER_LOOPS } from '../core/starterLibrary';
import { chooseOption } from './chooseOption';

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

function makeHubActions(overrides?: Partial<ReturnType<typeof buildRegistryActions>>) {
  const base = {
    refreshRegistry: vi.fn().mockResolvedValue(undefined),
    createSource: vi.fn().mockResolvedValue(true),
    deleteSource: vi.fn().mockResolvedValue(true),
    syncSource: vi.fn().mockResolvedValue(true),
    createSkill: vi.fn().mockResolvedValue(true),
    deleteSkill: vi.fn().mockResolvedValue(true),
    createPrompt: vi.fn().mockResolvedValue(true),
    deletePrompt: vi.fn().mockResolvedValue(true),
    createPlugin: vi.fn().mockResolvedValue(true),
    deletePlugin: vi.fn().mockResolvedValue(true),
    togglePlugin: vi.fn().mockResolvedValue(true),
    discoverMcpServer: vi.fn().mockResolvedValue(true),
    createMcpServer: vi.fn().mockResolvedValue(true),
    updateMcpServer: vi.fn().mockResolvedValue(true),
    refreshObservability: vi.fn().mockResolvedValue(true),
    updateObservability: vi.fn().mockResolvedValue(true),
    testLangfuse: vi.fn().mockResolvedValue(null),
    refreshGitHubStatus: vi.fn().mockResolvedValue(true),
    refreshGitHubRepos: vi.fn().mockResolvedValue(true),
    refreshGitHubIssues: vi.fn().mockResolvedValue(true),
    openGitHubIssue: vi.fn().mockResolvedValue(true),
    runGitHubIssue: vi.fn().mockResolvedValue({ run_id: 'run-99', task_id: 'task-99', dashboard_url: '/runs/run-99', issue_number: 42 }),
    attachRepoToProject: vi.fn().mockResolvedValue(true),
    refreshCicd: vi.fn().mockResolvedValue(true),
    refreshWorkflowJobs: vi.fn().mockResolvedValue(true),
    dispatchWorkflow: vi.fn().mockResolvedValue(true),
    refreshJiraIssues: vi.fn().mockResolvedValue(true),
  };
  return { ...base, ...overrides };
}

function makeContext(statePatch?: Partial<FactoryState>, hubActionsOverride?: ReturnType<typeof makeHubActions>): FactoryContextValue {
  const state: FactoryState = {
    ...createInitialFactoryState('registry'),
    ...statePatch,
  };
  const actions = {
    switchShell: vi.fn(),
    updateSelection: vi.fn(),
    setCommandPaletteOpen: vi.fn(),
    setGoalModalOpen: vi.fn(),
    dismissToast: vi.fn(),
    clearError: vi.fn(),
    createMcpServer: vi.fn().mockResolvedValue(true),
    upsertProvider: vi.fn().mockResolvedValue(true),
    refreshProviderModels: vi.fn().mockResolvedValue(null),
    switchSandboxMode: vi.fn(),
    hubActions: hubActionsOverride ?? makeHubActions(),
  } as unknown as FactoryActions;
  return { state, actions };
}

describe('Calm Studio OrgRegistryWorkspace, SettingsWorkspace, and AllIssuesTab', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders git provenance, sync errors, plugin toggle, and MCP discovery results in OrgRegistryWorkspace', () => {
    const hubActions = makeHubActions();
    const hub = {
      ...createInitialHubSurfaceState(),
      sources: [{
        id: 'src-1', name: 'org-registry', kind: 'git_repo' as const,
        repo_url: 'https://git.example.test/org/registry.git', branch: 'main', path_prefix: 'catalog',
        auth_mode: 'github_token' as const, enabled: true, last_commit_sha: 'abcdef1234567890',
        last_sync_status: 'error', last_sync_error: 'Authentication failed for repo',
      }],
      registrySkills: [{
        id: 'sk-1', name: 'lint-check', version: 2, description: 'Run linter',
        instructions: 'Execute lint script', tools: [], tags: ['ci'],
        source_path: 'skills/lint-check/SKILL.md', source_commit_sha: 'deadbeef1234', is_active: true,
      }],
      registryPlugins: [{
        id: 'pl-1', name: 'bundle-core', version: '1.0.0', kind: 'git_bundle' as const,
        description: 'Core bundle', manifest: {}, source_path: 'plugins/core/plugin.json',
        source_commit_sha: 'cafe001122', enabled: true,
      }],
      lastMcpDiscovery: {
        serverName: 'docs-mcp',
        result: { created: ['search_docs'], updated: ['read_page'], removed: [] },
        discoveredAt: '2026-12-12T00:00:00Z',
      },
    };
    mockUseFactory.mockReturnValue(makeContext({
      hubSurface: hub,
      mcpServers: [{
        id: 'mcp-1', name: 'docs-mcp', description: 'Docs server', transport: 'stdio',
        command: 'npx', args: [], env_vars: {}, url: null, headers: {}, is_system: false,
        default_permissions: {}, is_active: true, created_at: '', updated_at: '',
      }],
    }, hubActions));

    render(<OrgRegistryWorkspace />);
    expect(screen.getByText('org-registry')).toBeInTheDocument();
    expect(screen.getByText('sha:abcdef1')).toBeInTheDocument();
    expect(screen.getByText(/Sync error: Authentication failed/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Sync' }));
    expect(hubActions.syncSource).toHaveBeenCalledWith('org-registry', 'local');

    fireEvent.click(screen.getByRole('tab', { name: /Skills \(1\)/ }));
    expect(screen.getByText('path:skills/lint-check/SKILL.md')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: /Plugins \(1\)/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Disable' }));
    expect(hubActions.togglePlugin).toHaveBeenCalledWith('bundle-core');

    fireEvent.click(screen.getByRole('tab', { name: /MCP Tools \(1\)/ }));
    expect(screen.getByLabelText('MCP discovery result')).toHaveTextContent('search_docs');
    fireEvent.click(screen.getByRole('button', { name: 'Discover Tools' }));
    expect(hubActions.discoverMcpServer).toHaveBeenCalledWith('docs-mcp');
  });

  it('saves logging/Langfuse config and displays test result in SettingsWorkspace', async () => {
    const hubActions = makeHubActions();
    mockUseFactory.mockReturnValue(makeContext({
      hubSurface: {
        ...createInitialHubSurfaceState(),
        observability: {
          log_level: 'INFO', log_format: 'text', log_to_file: false, log_file_path: '/tmp/factory-worker.log',
          log_retention_days: 14, langfuse_enabled: false, langfuse_base_url: 'http://langfuse:3000',
          langfuse_public_key_secret: 'LANGFUSE_PUBLIC_KEY', langfuse_secret_key_secret: 'LANGFUSE_SECRET_KEY',
        },
        langfuseTest: { ok: true, status_code: 200, detail: 'Langfuse healthy', checked_url: 'http://langfuse:3000/api/public/health' },
      },
    }, hubActions));

    render(<SettingsWorkspace />);
    expect(screen.getByText('Connected')).toBeInTheDocument();

    chooseOption('Log Format', 'json');
    fireEvent.click(screen.getByRole('button', { name: 'Test Langfuse' }));
    expect(hubActions.testLangfuse).toHaveBeenCalledWith('http://langfuse:3000');

    fireEvent.click(screen.getByRole('button', { name: 'Save Settings' }));
    await waitFor(() => {
      expect(hubActions.updateObservability).toHaveBeenCalledWith(expect.objectContaining({ log_format: 'json' }));
    });
  });

  it('triggers 1-click Loop runs on GitHub issues in AllIssuesTab using project defaultLoopRef', () => {
    const hubActions = makeHubActions();
    mockUseFactory.mockReturnValue(makeContext({
      projects: [{
        id: 'proj-1', name: 'payments-api', description: '', status: 'Active',
        settings: '{}', defaultLoopRef: STARTER_LOOPS.deliverFeature, defaultEngine: 'zeta', createdAt: '', updatedAt: '',
        repos: [{ projectId: 'proj-1', repo: 'org/payments' }],
      }],
      hubSurface: {
        ...createInitialHubSurfaceState(),
        selectedGitHubRepo: 'org/payments',
        githubIssues: [{
          number: 42, title: 'Fix webhook signature', state: 'open', labels: [{ name: 'bug' }],
          html_url: 'https://github.com/org/payments/issues/42', created_at: '', updated_at: '',
        }],
      },
    }, hubActions));

    render(<AllIssuesTab />);
    fireEvent.click(screen.getByRole('button', { name: 'Start session for org/payments#42' }));
    expect(hubActions.runGitHubIssue).toHaveBeenCalledWith('org/payments', 42, {
      project: 'payments-api',
      loop: STARTER_LOOPS.deliverFeature,
      sandbox_mode: 'Docker',
      engine: 'zeta',
      post_comment: true,
    });
  });

  it('surfaces MCP discovery errors loudly in store.errors without fake fallback', async () => {
    let state = createInitialFactoryState('registry');
    const dispatch = (action: StoreAction) => { state = factoryReducer(state, action); };
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ detail: 'MCP stdio handshake timed out' }), { status: 504 }),
    );

    const actions = buildRegistryActions(dispatch);
    const ok = await actions.discoverMcpServer('broken-mcp');

    expect(fetchMock).toHaveBeenCalledWith('/context-api/api/mcp-servers/broken-mcp/discover', expect.objectContaining({ method: 'POST' }));
    expect(ok).toBe(false);
    expect(state.errors.tools?.status).toBe(504);
    expect(state.errors.tools?.detail).toContain('MCP stdio handshake timed out');
    expect(state.hubSurface?.lastMcpDiscovery).toBeNull();
  });

  it('names the pinned loop from nested pin.loop metadata and opens that version in Studio', () => {
    const onOpenInStudio = vi.fn();
    render(
      <PinRecipeCard
        loopRef="single_pass@1"
        onOpenInStudio={onOpenInStudio}
        pin={{
          id: 'pin-1',
          namespace: 'local',
          loop_version_id: 'lv-1',
          loop: { name: 'single_pass', version: 2 },
          bound_params: {},
          closure: { entry_node: 'coder', nodes: [], edges: [] },
          content_hash: 'cab245929f91abcd',
        }}
      />,
    );
    expect(screen.getByText('single_pass')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Open in Studio' }));
    expect(onOpenInStudio).toHaveBeenCalledWith('single_pass', 2);
  });

  it('falls back to the task loop ref while the pin is still loading', () => {
    const onOpenInStudio = vi.fn();
    render(<PinRecipeCard pin={null} loopRef="single_pass@3" onOpenInStudio={onOpenInStudio} />);
    fireEvent.click(screen.getByRole('button', { name: 'Open in Studio' }));
    expect(onOpenInStudio).toHaveBeenCalledWith('single_pass', 3);
  });
});

describe('MCP server forms in OrgRegistryWorkspace', () => {
  const server = (patch: Record<string, unknown> = {}) => ({
    id: 'mcp-1', name: 'docs-mcp', description: 'Docs server', transport: 'stdio' as const,
    command: 'npx', args: ['-y', 'docs'], env_vars: { API_KEY: 'secret://docs_key' }, url: null,
    headers: {}, is_system: false, default_permissions: {}, is_active: true, created_at: '', updated_at: '',
    ...patch,
  });

  function openMcpTab(hubActions: ReturnType<typeof makeHubActions>, servers = [server()]) {
    mockUseFactory.mockReturnValue(makeContext({ mcpServers: servers }, hubActions));
    render(<OrgRegistryWorkspace />);
    fireEvent.click(screen.getByRole('tab', { name: /MCP Tools/ }));
  }

  it('splits a typed command line into command and args on create', async () => {
    const hubActions = makeHubActions();
    openMcpTab(hubActions, []);
    fireEvent.click(screen.getByRole('button', { name: '+ Add MCP server' }));
    fireEvent.change(screen.getByLabelText('MCP Server Name'), { target: { value: 'some' } });
    chooseOption('Transport', 'stdio');
    fireEvent.change(screen.getByLabelText('Command'), { target: { value: 'npx -y some-server --flag' } });
    fireEvent.change(screen.getByLabelText('Environment (KEY=value per line)'), { target: { value: 'TOKEN=secret://docs_token' } });
    fireEvent.click(screen.getByRole('button', { name: '+ Add MCP' }));
    await waitFor(() => expect(hubActions.createMcpServer).toHaveBeenCalled());
    expect(hubActions.createMcpServer).toHaveBeenCalledWith(expect.objectContaining({
      name: 'some', transport: 'stdio', command: 'npx', args: ['-y', 'some-server', '--flag'], env_vars: { TOKEN: 'secret://docs_token' },
    }));
  });

  it('keeps stored secret references when only the description is edited', async () => {
    const hubActions = makeHubActions();
    openMcpTab(hubActions);
    fireEvent.click(screen.getByRole('button', { name: 'Edit docs-mcp' }));
    fireEvent.change(screen.getByLabelText('Description'), { target: { value: 'New text' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save MCP' }));
    await waitFor(() => expect(hubActions.updateMcpServer).toHaveBeenCalled());
    const [name, body] = vi.mocked(hubActions.updateMcpServer).mock.calls[0];
    expect(name).toBe('docs-mcp');
    expect(body).toMatchObject({ description: 'New text', env_vars: { API_KEY: 'secret://docs_key' }, command: 'npx', args: ['-y', 'docs'] });
  });

  it('refuses a literal secret inline and never calls the API', async () => {
    const hubActions = makeHubActions();
    openMcpTab(hubActions);
    fireEvent.click(screen.getByRole('button', { name: 'Edit docs-mcp' }));
    fireEvent.change(screen.getByLabelText('Environment (KEY=value per line)'), { target: { value: 'API_KEY=fresh' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save MCP' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Env API_KEY: use secret://<name>');
    expect(hubActions.updateMcpServer).not.toHaveBeenCalled();
  });

  it('sends an edited secret reference and offers no edit for system servers', async () => {
    const hubActions = makeHubActions();
    openMcpTab(hubActions, [server(), server({ id: 'mcp-2', name: 'sys-mcp', is_system: true })]);
    expect(screen.queryByRole('button', { name: 'Edit sys-mcp' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Edit docs-mcp' }));
    fireEvent.change(screen.getByLabelText('Environment (KEY=value per line)'), { target: { value: 'API_KEY=secret://fresh_key' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save MCP' }));
    await waitFor(() => expect(hubActions.updateMcpServer).toHaveBeenCalled());
    expect(vi.mocked(hubActions.updateMcpServer).mock.calls[0][1]).toMatchObject({ env_vars: { API_KEY: 'secret://fresh_key' } });
  });
});
