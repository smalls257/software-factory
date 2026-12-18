import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { AgentBuilderView } from '../calm-studio/studio/AgentBuilderView';
import { createInitialFactoryState } from '../state/storeReducer';
import type { FactoryContextValue } from '../state/storeTypes';

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

const upsertAgentDefinition = vi.fn();
const mcp = (name: string, over: object) => ({ id: name, name, command: null, url: null, is_system: true, ...over });

function agent(version: number, over: object = {}) {
  return {
    namespace: 'local', name: 'coder', version, description: 'd', prompt: { system: 's', task_template: 't' },
    params: [], model_binding: { provider_id: 'p', model: 'm' }, skills: {}, output_contract: null,
    execution_environment: {}, derived_from: null, is_active: true, ...over,
  };
}

function setup(agents: object[]) {
  const base = createInitialFactoryState('studio');
  const state = {
    ...base, agentDefinitions: agents,
    providers: [{ id: 'p', display_name: 'P', agent_provider: 'p', env_vars: {}, available_models: [{ id: 'm', context_window: 1 }], is_default: true, is_active: true }],
    mcpServers: [mcp('launchable', { command: 'npx' }), mcp('remote', { url: 'https://x' }), mcp('no-launch', {})],
  };
  mockUseFactory.mockReturnValue({ state, actions: { studioActions: { upsertAgentDefinition, setStudioSurface: vi.fn(), openArtifactPrModal: vi.fn() } } } as never);
  render(<AgentBuilderView />);
}

describe('Agent Builder', () => {
  beforeEach(() => { upsertAgentDefinition.mockClear(); });

  it('shows the version read-only with the next number', () => {
    setup([agent(1), agent(3)]);
    expect(screen.getByText('Publishing creates v4')).toBeTruthy();
  });

  it('removes the sandbox mode and image fields', () => {
    setup([agent(1)]);
    expect(screen.queryByLabelText('Sandbox Mode')).toBeNull();
    expect(screen.queryByLabelText(/Container Image/)).toBeNull();
  });

  it('lists only MCP servers that have a command or URL', () => {
    setup([agent(1)]);
    expect(screen.getByText(/launchable/)).toBeTruthy();
    expect(screen.getByText(/remote/)).toBeTruthy();
    expect(screen.queryByText(/no-launch/)).toBeNull();
  });

  it('blocks publishing an empty output contract until "accept any reply" is ticked', () => {
    setup([agent(1)]);
    const publish = screen.getByText('Publish to Registry') as HTMLButtonElement;
    expect(publish.disabled).toBe(true);
    fireEvent.click(screen.getByLabelText(/Accept any reply/));
    expect(publish.disabled).toBe(false);
  });

  it('publishes the authored contract, tools and retries without a version', () => {
    setup([agent(1)]);
    fireEvent.change(screen.getByLabelText('Submit tool name'), { target: { value: 'submit_report' } });
    fireEvent.change(screen.getByLabelText('Max retries'), { target: { value: '3' } });
    fireEvent.click(screen.getByText('+ grep'));
    fireEvent.click(screen.getByText('Publish to Registry'));
    const body = upsertAgentDefinition.mock.calls[0][0];
    expect(body.version).toBeUndefined();
    expect(body.output_contract).toEqual({ submit_tool: 'submit_report' });
    expect(body.skills.tools).toEqual(['grep']);
    expect(body.execution_environment.max_retries).toBe(3);
  });
});
