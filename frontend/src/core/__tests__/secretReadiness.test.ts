import { describe, expect, it } from 'vitest';
import { readinessMatrix, type SecretRequirement, type WorkerReadiness } from '../secretReadiness';

const NOW = Date.parse('2026-12-18T10:00:00Z');
const minutesAgo = (m: number) => new Date(NOW - m * 60_000).toISOString();

const requirements: SecretRequirement[] = [
  { name: 'model_api_key', declared_by: [{ kind: 'provider', id: 'hosted', env_key: 'PROVIDER_API_KEY' }] },
];
const worker = (workerId: string, secretNames: string[], reportedAt: string, stale = false): WorkerReadiness =>
  ({ workerId, secretNames, githubMode: 'app', reportedAt, stale });

describe('readinessMatrix', () => {
  it('marks a name present where a worker holds it and missing where it does not', () => {
    const rows = readinessMatrix(requirements, [
      worker('factory-worker-1', ['model_api_key'], minutesAgo(1)),
      worker('factory-worker-2', [], minutesAgo(1)),
    ], NOW);
    expect(rows[0].cells).toEqual([
      { workerId: 'factory-worker-1', state: 'present' },
      { workerId: 'factory-worker-2', state: 'missing' },
    ]);
  });

  it('marks a report older than three minutes stale, even when the name was listed', () => {
    const rows = readinessMatrix(requirements, [worker('factory-worker-1', ['model_api_key'], minutesAgo(4))], NOW);
    expect(rows[0].cells[0].state).toBe('stale');
  });

  it('trusts the server stale flag', () => {
    const rows = readinessMatrix(requirements, [worker('w', ['model_api_key'], minutesAgo(0), true)], NOW);
    expect(rows[0].cells[0].state).toBe('stale');
  });

  it('describes who declared the name', () => {
    const rows = readinessMatrix(requirements, [], NOW);
    expect(rows[0].declaredBy).toEqual(['provider hosted (PROVIDER_API_KEY)']);
    expect(rows[0].cells).toEqual([]);
  });

  it('describes a declaration without an env key by kind and id alone', () => {
    const rows = readinessMatrix([{ name: 'ssh_deploy_key', declared_by: [{ kind: 'agent', id: 'coder' }] }], [], NOW);
    expect(rows[0].declaredBy).toEqual(['agent coder']);
  });
});
