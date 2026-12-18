import { beforeEach, describe, expect, it, vi } from 'vitest';

const connections: FakeConnection[] = [];

class FakeConnection {
  state = 'Connected';
  handlers = new Map<string, unknown>();
  invoke = vi.fn(async (_method: string, ..._args: unknown[]) => undefined);
  on(name: string, fn: unknown) { this.handlers.set(name, fn); }
  onreconnecting() {}
  onreconnected() {}
  onclose() {}
  async start() {}
  async stop() {}
}

vi.mock('@microsoft/signalr', () => ({
  HubConnectionState: { Connected: 'Connected' },
  LogLevel: { Warning: 1 },
  HubConnectionBuilder: class {
    withUrl() { return this; }
    withAutomaticReconnect() { return this; }
    configureLogging() { return this; }
    build() { const c = new FakeConnection(); connections.push(c); return c; }
  },
}));

import { createRealtimeClient } from '../api/realtimeClient';

describe('realtime client', () => {
  beforeEach(() => { connections.length = 0; });

  it('reports a failed run subscribe as a disconnected runs hub instead of swallowing it', async () => {
    const onStatusChange = vi.fn();
    const client = createRealtimeClient({ onStatusChange });
    await client.start();
    onStatusChange.mockClear();
    connections[0].invoke.mockRejectedValueOnce(new Error('hub refused'));
    await client.subscribeRun('run-1');
    expect(onStatusChange).toHaveBeenCalledWith('runs', 'disconnected', 'hub refused');
  });

  it('does not report a status when the subscribe succeeds', async () => {
    const onStatusChange = vi.fn();
    const client = createRealtimeClient({ onStatusChange });
    await client.start();
    onStatusChange.mockClear();
    await client.subscribeProject('p-1');
    expect(onStatusChange).not.toHaveBeenCalled();
  });

  it('registers no listener for the PhaseApprovalPending event nothing publishes', async () => {
    createRealtimeClient({ onStatusChange: vi.fn(), onPhaseApprovalPending: vi.fn() } as never);
    const registered = connections.flatMap((c) => [...c.handlers.keys()]);
    expect(registered).not.toContain('PhaseApprovalPending');
  });
});
