import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { WorkerSecretsCard } from '../WorkerSecretsCard';
import { createInitialFactoryState } from '../../../state/storeReducer';
import type { FactoryActions, FactoryContextValue } from '../../../state/storeTypes';
import type { SecretReadinessSurface } from '../../../core/secretReadiness';

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../../../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

const requirements = [{ name: 'model_api_key', declared_by: [{ kind: 'provider', id: 'hosted', env_key: 'PROVIDER_API_KEY' }] }];
const fresh = new Date().toISOString();
const worker = (workerId: string, secretNames: string[]) => ({ workerId, secretNames, githubMode: 'app', reportedAt: fresh, stale: false });

function mount(secretReadiness: SecretReadinessSurface | null) {
  const base = createInitialFactoryState('settings');
  const refresh = vi.fn();
  mockUseFactory.mockReturnValue({
    state: { ...base, harness: { ...base.harness!, secretReadiness } },
    actions: { harnessActions: { refreshSecretReadiness: refresh } } as unknown as FactoryActions,
  });
  render(<WorkerSecretsCard />);
  return refresh;
}

describe('WorkerSecretsCard', () => {
  it('shows each name present on one worker and missing on another, with who declared it', () => {
    mount({ requirements, workers: [worker('factory-worker-1', ['model_api_key']), worker('factory-worker-2', [])] });
    expect(screen.getByText('model_api_key')).toBeInTheDocument();
    expect(screen.getByText('✓ factory-worker-1')).toBeInTheDocument();
    expect(screen.getByText('✗ missing · factory-worker-2')).toBeInTheDocument();
    expect(screen.getByText('declared by provider hosted (PROVIDER_API_KEY)')).toBeInTheDocument();
    expect(screen.getByText(/add MODEL_API_KEY=… to the worker secrets file/)).toBeInTheDocument();
  });

  it('shows no fix line when every worker holds the name', () => {
    mount({ requirements, workers: [worker('factory-worker-1', ['model_api_key'])] });
    expect(screen.queryByText(/to the worker secrets file/)).toBeNull();
  });

  it('explains the empty state when no worker has reported', () => {
    mount({ requirements, workers: [] });
    expect(screen.getByText('No worker has reported yet. Start the worker; it reports at startup.')).toBeInTheDocument();
  });

  it('loads readiness on mount', () => {
    expect(mount(null)).toHaveBeenCalled();
  });
});
