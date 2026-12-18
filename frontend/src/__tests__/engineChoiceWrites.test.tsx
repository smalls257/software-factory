import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { orchestratorApi } from '../api/orchestratorApi';
import { harnessApi } from '../api/harnessApi';
import { ProjectScopeTab } from '../calm-studio/intake/ProjectScopeTab';
import { SettingsSecurityPanel } from '../calm-studio/settings/SettingsSecurityPanel';
import { createInitialFactoryState } from '../state/storeReducer';
import type { FactoryActions, FactoryContextValue } from '../state/storeTypes';
import { chooseOption } from './chooseOption';

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

// An invented engine id: the options must come from settings, not from source.
const SETTINGS = {
  writebackEnabled: true, cloudRegion: 'us-east-1', oidcRoleArn: '', defaultSandboxMode: 'Docker' as const,
  defaultEngines: { docker: 'alpha', local: 'beta', codespaces: 'beta' },
  engines: [{ id: 'alpha', label: 'Alpha Engine' }, { id: 'beta', label: 'Beta Engine' }, { id: 'zeta', label: 'Zeta Engine' }],
};

function project(defaultEngine: string | null) {
  return {
    id: 'p1', name: 'ops-api', description: '', status: 'Active' as const, settings: '{}', createdAt: '', updatedAt: '',
    defaultLoopRef: null, defaultEngine, repos: [{ projectId: 'p1', repo: 'org/ops-api' }],
  };
}

function context(projectEngine: string | null): FactoryContextValue {
  const base = createInitialFactoryState('intake');
  const state = { ...base, projects: [project(projectEngine)], selection: { ...base.selection, projectId: 'p1' }, harness: { ...base.harness!, platformSettings: SETTINGS } };
  const actions = {
    studioActions: {
      refreshFilteredJiraIssues: vi.fn().mockResolvedValue(null),
      // The real client, so the assertion is on the request that would reach the server.
      updateProjectConfig: (id: string, body: Parameters<typeof orchestratorApi.updateProjectConfig>[1]) => orchestratorApi.updateProjectConfig(id, body),
    },
    harnessActions: { refreshFleetTelemetry: vi.fn().mockResolvedValue(undefined), savePlatformSettings: (body: typeof SETTINGS) => harnessApi.updatePlatformSettings(body).then(() => true) },
    switchSandboxMode: vi.fn(),
  } as unknown as FactoryActions;
  return { state, actions };
}

type FetchSpy = { mock: { calls: Parameters<typeof fetch>[] } };

function putBody(fetchSpy: FetchSpy, urlPart: string): Record<string, unknown> {
  const call = fetchSpy.mock.calls.find(([url, init]) => String(url).includes(urlPart) && init?.method === 'PUT');
  return JSON.parse(String(call?.[1]?.body));
}

describe('Engine defaults reach the server', () => {
  let fetchSpy: FetchSpy;
  beforeEach(() => {
    fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response('[]', { status: 200, headers: { 'Content-Type': 'application/json' } }));
  });
  afterEach(() => vi.restoreAllMocks());

  it('sends the chosen project default engine in the project-config PUT', async () => {
    mockUseFactory.mockReturnValue(context(null));
    render(<ProjectScopeTab />);
    chooseOption('Default Engine', 'Zeta Engine');
    fireEvent.click(screen.getByRole('button', { name: 'Save Project Bindings' }));
    await waitFor(() => expect(putBody(fetchSpy, '/api/projects/p1/config').defaultEngine).toBe('zeta'));
  });

  it('sends null when the project goes back to the platform default', async () => {
    mockUseFactory.mockReturnValue(context('zeta'));
    render(<ProjectScopeTab />);
    chooseOption('Default Engine', 'Platform default');
    fireEvent.click(screen.getByRole('button', { name: 'Save Project Bindings' }));
    await waitFor(() => expect(putBody(fetchSpy, '/api/projects/p1/config').defaultEngine).toBeNull());
  });

  it('puts the edited per-mode defaults in the platform-settings PUT, without the engine catalog', async () => {
    mockUseFactory.mockReturnValue(context(null));
    render(<SettingsSecurityPanel />);
    chooseOption('Default Engine: Local', 'Zeta Engine');
    fireEvent.click(screen.getByRole('button', { name: 'Save Runtime Defaults' }));
    await waitFor(() => expect(putBody(fetchSpy, '/api/settings/platform').defaultEngines).toEqual({ docker: 'alpha', local: 'zeta', codespaces: 'beta' }));
    expect(putBody(fetchSpy, '/api/settings/platform')).not.toHaveProperty('engines');
  });
});
