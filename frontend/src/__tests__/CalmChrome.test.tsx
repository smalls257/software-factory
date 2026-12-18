import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { CalmLeftRail } from '../calm-studio/CalmLeftRail';
import { CalmTopbar } from '../calm-studio/CalmTopbar';
import { createInitialFactoryState } from '../state/storeReducer';
import type { FactoryActions, FactoryContextValue, FactoryState } from '../state/storeTypes';

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

function makeContext(statePatch?: Partial<FactoryState>): FactoryContextValue {
  const state: FactoryState = {
    ...createInitialFactoryState('sessions'),
    projects: [{
      id: 'p-1', name: 'health-api', description: '', status: 'Active',
      settings: '{}', createdAt: '', updatedAt: '', repos: [],
    }],
    ...statePatch,
  };
  const actions = {
    switchShell: vi.fn(),
    updateSelection: vi.fn(),
    setCommandPaletteOpen: vi.fn(),
    setGoalModalOpen: vi.fn(),
    studioActions: {
      setStudioSurface: vi.fn(),
      toggleTheme: vi.fn(),
    },
  } as unknown as FactoryActions;
  return { state, actions };
}

describe('Calm Studio Chrome (CalmLeftRail & CalmTopbar)', () => {
  it('renders all 5 Calm Studio workspaces, attention badge, health pill, Cmd+K, and + New Session', () => {
    const ctx = makeContext({ activeShell: 'sessions' });
    mockUseFactory.mockReturnValue(ctx);

    render(
      <>
        <CalmLeftRail decisionCount={2} />
        <CalmTopbar decisionCount={2} runningCount={4} observerCount={2} />
      </>,
    );

    expect(screen.getByRole('button', { name: /Sessions/ })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByText('2 need you')).toBeInTheDocument();
    expect(screen.getByRole('status', { name: 'Workspace health summary' })).toHaveTextContent(
      '2 need your decision · 4 running · 2 read-only observers',
    );

    fireEvent.click(screen.getByRole('button', { name: /Studio/ }));
    expect(ctx.actions.switchShell).toHaveBeenCalledWith('studio');

    fireEvent.click(screen.getByRole('button', { name: 'Open command palette' }));
    expect(ctx.actions.setCommandPaletteOpen).toHaveBeenCalledWith(true);

    fireEvent.click(screen.getByRole('button', { name: '+ New Session' }));
    expect(ctx.actions.setGoalModalOpen).toHaveBeenCalledWith(true);
  });
});
