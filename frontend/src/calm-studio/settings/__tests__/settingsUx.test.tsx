import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { GitHubSettingsCard } from '../GitHubSettingsCard';
import { ProvidersCard } from '../ProvidersCard';
import { SettingsSecurityPanel } from '../SettingsSecurityPanel';
import { findDuplicateUrlPeers } from '../providerUrls';
import { createInitialFactoryState } from '../../../state/storeReducer';
import type { FactoryActions, FactoryContextValue } from '../../../state/storeTypes';

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../../../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

const provider = (id: string, name: string, url: string | null) => ({
  id, display_name: name, agent_provider: id, base_url: url, env_vars: {}, available_models: [], is_default: false, is_active: true,
});

function context(providers = [provider('a', 'Local Alpha', 'http://h:8081/v1'), provider('b', 'Local Beta', 'http://H:8081/v1/')]): FactoryContextValue {
  const base = createInitialFactoryState('settings');
  const state = { ...base, providers, harness: { ...base.harness!, platformSettings: { writebackEnabled: true, cloudRegion: 'us-east-1', oidcRoleArn: '', defaultSandboxMode: 'Docker' as const } } };
  const actions = {
    deleteProvider: vi.fn().mockResolvedValue(true), refreshProviderModels: vi.fn(), upsertProvider: vi.fn(),
    switchSandboxMode: vi.fn(),
    harnessActions: { savePlatformSettings: vi.fn().mockResolvedValue(true), checkProviderAuth: vi.fn(), refreshPlatformSettings: vi.fn(), refreshGitHubAuthSettings: vi.fn() },
    hubActions: { refreshGitHubStatus: vi.fn() },
  } as unknown as FactoryActions;
  return { state, actions };
}

describe('Providers (SG-1, SG-2, SG-6)', () => {
  it('flags providers that share a base URL, ignoring case and trailing slashes', () => {
    const peers = findDuplicateUrlPeers(context().state.providers);
    expect(peers.get('a')).toEqual(['Local Beta']);
    expect(peers.get('b')).toEqual(['Local Alpha']);
  });

  it('shows the duplicate flag and a plain heading, and confirms before delete', () => {
    const ctx = context();
    mockUseFactory.mockReturnValue(ctx);
    render(<ProvidersCard />);
    expect(screen.getByRole('heading', { name: 'Model providers' })).toBeInTheDocument();
    expect(screen.getAllByRole('note')).toHaveLength(2);
    fireEvent.click(screen.getByRole('button', { name: 'More actions for Local Alpha' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete provider…' }));
    expect(ctx.actions.deleteProvider).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('menuitem', { name: 'Yes, delete provider' }));
    expect(ctx.actions.deleteProvider).toHaveBeenCalledWith('a');
  });
});

describe('ProvidersCard secret references', () => {
  it('shows the env key bound to its secret name and never a key input', () => {
    const hosted = { ...provider('hosted', 'Hosted', 'https://api.example.test/v1'), env_vars: { PROVIDER_API_KEY: 'secret://model_api_key' }, secret_refs: [{ env_key: 'PROVIDER_API_KEY', name: 'model_api_key' }] };
    mockUseFactory.mockReturnValue(context([hosted]));
    render(<ProvidersCard />);
    expect(screen.getByText('PROVIDER_API_KEY ← model_api_key')).toBeInTheDocument();
    expect(screen.queryByLabelText(/api key/i)).toBeNull();
    expect(document.querySelector('input[type="password"]')).toBeNull();
  });
});

describe('Settings cards (SG-4, SG-5, SE-7)', () => {
  it('shows GitHub credentials as read-only status with no token or mode input', () => {
    mockUseFactory.mockReturnValue(context());
    render(<GitHubSettingsCard />);
    expect(screen.queryByLabelText('Personal Access Token override')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Apply GitHub Auth' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'GitHub credential mode' })).toBeNull();
    expect(screen.getByText(/set on the worker, not here/i)).toBeInTheDocument();
  });

  it('hides cloud fields until cloud deploys are enabled', async () => {
    mockUseFactory.mockReturnValue(context());
    render(<SettingsSecurityPanel />);
    expect(screen.queryByLabelText('Default AWS Region')).toBeNull();
    fireEvent.click(screen.getByRole('checkbox'));
    expect(screen.getByLabelText('GitHub Actions OIDC IAM Role')).toHaveValue('');
    fireEvent.click(screen.getByRole('button', { name: 'Save Runtime Defaults' }));
    await waitFor(() => expect(screen.getByText('Saved')).toBeInTheDocument());
  });
});
