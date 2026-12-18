import { afterEach, describe, expect, it, vi } from 'vitest';
import { contextApi } from '../api/contextApi';

const okResponse = () => new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } });
const sentBody = (spy: { mock: { calls: unknown[][] } }) => JSON.parse((spy.mock.calls[0][1] as RequestInit).body as string);

describe('contextApi.upsertAgentDefinition', () => {
  afterEach(() => vi.restoreAllMocks());

  it('omits version when the caller gave none, so the server assigns the next one', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(okResponse());
    await contextApi.upsertAgentDefinition({ name: 'coder' });
    expect(sentBody(spy)).not.toHaveProperty('version');
  });

  it('forwards an explicit version untouched', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(okResponse());
    await contextApi.upsertAgentDefinition({ name: 'coder', version: 4 });
    expect(sentBody(spy).version).toBe(4);
  });
});
