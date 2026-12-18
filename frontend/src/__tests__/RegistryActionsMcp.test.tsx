import { afterEach, describe, expect, it, vi } from 'vitest';
import { buildRegistryActions } from '../state/storeRegistryActions';

afterEach(() => vi.restoreAllMocks());

describe('registry actions for MCP update and namespace', () => {
  it('PUTs the update body to the named MCP server', async () => {
    const dispatch = vi.fn();
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('[]', { status: 200 }));
    const actions = buildRegistryActions(dispatch);
    await actions.updateMcpServer('docs-mcp', { description: 'x', env_vars: { A: 'secret://a_key' } });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/context-api/api/mcp-servers/docs-mcp');
    expect(init).toMatchObject({ method: 'PUT' });
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({ description: 'x', env_vars: { A: 'secret://a_key' } });
  });

  it('refreshes loops and agents in the namespace passed to syncSource', async () => {
    const dispatch = vi.fn();
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response('[]', { status: 200 }));
    await buildRegistryActions(dispatch).syncSource('src', 'team-a');
    const urls = fetchMock.mock.calls.map((c) => String(c[0]));
    expect(urls).toContain('/context-api/loops?namespace=team-a');
    expect(urls).toContain('/context-api/agent-definitions?namespace=team-a');
  });
});
