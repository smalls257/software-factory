import type React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { CalmLeftRail } from '../calm-studio/CalmLeftRail';
import { usePersistedFlag } from '../calm-studio/layout/usePanelWidth';
import { createInitialFactoryState } from '../state/storeReducer';
import type { FactoryActions, FactoryContextValue } from '../state/storeTypes';

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

const Rail: React.FC = () => {
  const collapsed = usePersistedFlag('calm.rail.collapsed');
  return <CalmLeftRail decisionCount={0} collapsed={collapsed.value} onToggleCollapsed={collapsed.toggle} />;
};

beforeEach(() => {
  window.localStorage.clear();
  mockUseFactory.mockReturnValue({
    state: createInitialFactoryState('sessions'),
    actions: { switchShell: vi.fn(), updateSelection: vi.fn(), studioActions: {} } as unknown as FactoryActions,
  });
});

describe('collapsible navigation rail', () => {
  it('no longer shows the Calm Studio label', () => {
    render(<Rail />);
    expect(screen.queryByText(/Calm Studio/)).toBeNull();
    expect(screen.getByText('Software Factory')).toBeInTheDocument();
  });

  it('links to the user guide in a new tab', () => {
    render(<Rail />);
    const link = screen.getByRole('link', { name: /User Guide/ });
    expect(link).toHaveAttribute('href', '/user-guide.html');
    expect(link).toHaveAttribute('target', '_blank');
    fireEvent.click(screen.getByRole('button', { name: 'Collapse navigation' }));
    expect(screen.getByRole('link', { name: 'User Guide' })).toHaveAttribute('href', '/user-guide.html');
  });

  it('collapses to an icon strip, keeps nav reachable by name, and persists', () => {
    const { unmount } = render(<Rail />);
    fireEvent.click(screen.getByRole('button', { name: 'Collapse navigation' }));
    expect(screen.queryByText('Software Factory')).toBeNull();
    expect(screen.getByRole('button', { name: 'Sessions' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Settings' })).toBeInTheDocument();
    expect(screen.queryByText('S')).toBeNull();
    expect(window.localStorage.getItem('calm.rail.collapsed')).toBe('true');
    unmount();
    render(<Rail />);
    expect(screen.getByRole('button', { name: 'Expand navigation' })).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(screen.getByRole('button', { name: 'Expand navigation' }));
    expect(screen.getByText('Software Factory')).toBeInTheDocument();
  });
});

describe('session detail drawer visibility', () => {
  it('stays unmounted on Sessions until a run is selected', async () => {
    const { shouldShowSessionDrawer } = await import('../calm-studio/CalmAppShell');
    expect(shouldShowSessionDrawer('sessions', null, false)).toBe(false);
    expect(shouldShowSessionDrawer('sessions', 'run-1', false)).toBe(true);
    expect(shouldShowSessionDrawer('studio', 'run-1', false)).toBe(false);
    expect(shouldShowSessionDrawer('studio', 'run-1', true)).toBe(true);
  });
});
