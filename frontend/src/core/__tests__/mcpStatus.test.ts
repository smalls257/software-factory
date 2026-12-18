import { describe, expect, it } from 'vitest';
import type { McpServer } from '../catalogTypes';
import { mcpReadiness } from '../mcpStatus';

const base: McpServer = {
  id: 'm', name: 'x', description: '', transport: 'streamable_http', command: null, args: [],
  env_vars: {}, url: null, headers: {}, is_system: false, default_permissions: {}, is_active: true,
  created_at: '', updated_at: '',
};

describe('mcpReadiness', () => {
  it('asks for a URL on network transports', () => {
    const r = mcpReadiness(base);
    expect(r).toMatchObject({ ready: false, editable: true });
    expect(r.ready === false && r.reason).toContain('No URL set');
  });

  it('asks for a command on stdio', () => {
    const r = mcpReadiness({ ...base, transport: 'stdio' });
    expect(r.ready === false && r.reason).toContain('No command set');
  });

  it('is ready when the endpoint exists', () => {
    expect(mcpReadiness({ ...base, url: 'https://a' })).toEqual({ ready: true });
  });

  it('marks system servers non-editable', () => {
    expect(mcpReadiness({ ...base, is_system: true })).toMatchObject({ ready: false, editable: false });
  });
});
