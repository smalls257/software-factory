import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { AgentContextPreviewDrawer } from '../calm-studio/studio/AgentContextPreviewDrawer';
import { createInitialFactoryState } from '../state/storeReducer';
import type { FactoryContextValue, FactoryState } from '../state/storeTypes';

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

const preview = {
  context_id: 'ctx-1',
  compiled_payload: { memories: [], entities: [], project_state: { phase: 'Build' } },
  metadata: {
    tokens_used: 12, tokens_budget: 8000, memories_included: 0, memories_excluded: 3,
    compilation_time_ms: 41, tokens_by_section: {}, scoring_weights_used: {},
  },
};

function mount(statePatch: Partial<FactoryState>, previewCompiledContext?: unknown) {
  const state = { ...createInitialFactoryState('studio'), ...statePatch };
  const actions = {
    clearError: vi.fn(), upsertAgentProfile: vi.fn(),
    harnessActions: previewCompiledContext ? { previewCompiledContext } : undefined,
  };
  mockUseFactory.mockReturnValue({ state, actions } as unknown as FactoryContextValue);
  render(<AgentContextPreviewDrawer agentRole="coder" description="d" systemPrompt="s" onClose={vi.fn()} />);
  return actions;
}

const compileButton = () => screen.getByRole('button', { name: /Compil/ });

describe('Compile Context Preview', () => {
  beforeEach(() => mockUseFactory.mockReset());

  it('sends the request and renders pretty JSON plus an explicit empty-memories note', async () => {
    const compile = vi.fn().mockResolvedValue(preview);
    mount({}, compile);
    fireEvent.click(compileButton());
    expect(await screen.findByLabelText('Compiled context JSON')).toHaveTextContent('"phase": "Build"');
    expect(compile).toHaveBeenCalledWith(expect.objectContaining({ agent_role: 'coder' }));
    expect(screen.getByText(/No memories matched/)).toBeInTheDocument();
  });

  it('shows a visible loading state while compiling', () => {
    mount({ loading: { context: true } } as Partial<FactoryState>, vi.fn());
    expect(screen.getByRole('status')).toHaveTextContent(/Compiling context/);
    expect(compileButton()).toBeDisabled();
  });

  it('shows the API error inside the drawer after a failed compile', async () => {
    const error = { status: 502, endpoint: '/context-api/context/compile', detail: 'upstream down' };
    mount({ errors: { context: error } } as Partial<FactoryState>, vi.fn().mockResolvedValue(null));
    fireEvent.click(compileButton());
    const alert = await screen.findByRole('alert');
    await waitFor(() => expect(alert).toHaveTextContent('HTTP 502 on /context-api/context/compile: upstream down'));
  });

  it('reports missing harness actions instead of doing nothing', () => {
    mount({});
    fireEvent.click(compileButton());
    expect(screen.getByRole('alert')).toHaveTextContent(/unavailable/);
  });
});
