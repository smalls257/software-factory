import React, { useEffect, useMemo, useState } from 'react';
import { CommandPalette } from '../components/shared/CommandPalette';
import { ErrorBanner } from '../components/shared/ErrorBanner';
import { GoalSubmitModal } from '../components/shared/GoalSubmitModal';
import { ToastHost } from '../components/shared/ToastHost';
import { useFactory } from '../state/useFactoryStore';
import { AssistantTerminalDrawer } from './AssistantTerminalDrawer';
import { CalmLeftRail } from './CalmLeftRail';
import { CalmTopbar } from './CalmTopbar';
import { ProjectIntakeWorkspace } from './intake/ProjectIntakeWorkspace';
import { OrgRegistryWorkspace } from './registry/OrgRegistryWorkspace';
import { SessionDetailDrawer } from './sessions/SessionDetailDrawer';
import { classifySessions } from './sessions/SessionPriorityGroup';
import { SessionsWorkspace } from './sessions/SessionsWorkspace';
import { SettingsWorkspace } from './settings/SettingsWorkspace';
import { StudioWorkspace } from './studio/StudioWorkspace';
import { NAV_RAIL_PANEL } from './layout/panelSpecs';
import { PanelResizeHandle } from './layout/PanelResizeHandle';
import { ResizableDrawer } from './layout/ResizableDrawer';
import { usePanelWidth, usePersistedFlag } from './layout/usePanelWidth';

const COLLAPSED_RAIL_WIDTH = 56;

export const CalmAppShell: React.FC = () => {
  const { state } = useFactory();
  const theme = state.studioSurface?.theme ?? 'light';
  const assistantOpen = state.studioSurface?.assistantOpen ?? false;
  const [drawerPinned, setDrawerPinned] = useState(false);
  const rail = usePanelWidth(NAV_RAIL_PANEL);
  const railCollapsed = usePersistedFlag('calm.rail.collapsed');
  const railColumn = railCollapsed.value ? COLLAPSED_RAIL_WIDTH : rail.width;

  useEffect(() => {
    if (typeof document !== 'undefined') {
      document.documentElement.setAttribute('data-theme', theme);
    }
  }, [theme]);

  useEffect(() => {
    if (!state.selection.runId && drawerPinned) {
      setDrawerPinned(false);
    }
  }, [state.selection.runId, drawerPinned]);

  const counts = useMemo(() => {
    const classified = classifySessions(
      state.runs,
      state.tasks,
      state.attention,
      state.triggers,
      state.selection.projectId,
    );
    return {
      decision: classified.filter((s) => s.group === 'attention').length,
      running: classified.filter((s) => s.group === 'active').length,
      observer: classified.filter((s) => s.group === 'observer').length,
    };
  }, [state.runs, state.tasks, state.attention, state.triggers, state.selection.projectId]);

  const isFullBleed = state.activeShell === 'studio';
  const showSessionDrawer = shouldShowSessionDrawer(state.activeShell, state.selection.runId, drawerPinned);

  const renderWorkspace = () => {
    if (state.activeShell === 'studio') return <StudioWorkspace />;
    if (state.activeShell === 'intake') return <ProjectIntakeWorkspace />;
    if (state.activeShell === 'registry') return <OrgRegistryWorkspace />;
    if (state.activeShell === 'settings') return <SettingsWorkspace />;
    return <SessionsWorkspace />;
  };

  return (
    <div
      className="calm-app-shell"
      data-theme={theme}
      style={{ gridTemplateColumns: `${railColumn}px minmax(0, 1fr)` }}
    >
      <div className="rail-cell">
        <CalmLeftRail
          decisionCount={counts.decision}
          collapsed={railCollapsed.value}
          onToggleCollapsed={railCollapsed.toggle}
        />
        {!railCollapsed.value && (
          <PanelResizeHandle
            label={NAV_RAIL_PANEL.label} width={rail.width} min={NAV_RAIL_PANEL.min} max={NAV_RAIL_PANEL.max}
            growsToward="right" onResize={rail.resize} onReset={rail.reset}
            style={{ right: -3 }}
          />
        )}
      </div>
      <div className="main-column">
        <CalmTopbar
          decisionCount={counts.decision}
          runningCount={counts.running}
          observerCount={counts.observer}
        />
        <ErrorBanner />
        <div className="workspace-frame">
          <main
            className={`main-viewport${isFullBleed ? ' main-viewport--full' : ''}`}
            data-workspace={state.activeShell}
          >
            {renderWorkspace()}
          </main>
          {showSessionDrawer && (
            <ResizableDrawer storageKey="calm.panel.session-drawer" label="Resize session detail panel">
              <SessionDetailDrawer
                pinned={drawerPinned}
                onTogglePin={() => setDrawerPinned((prev) => !prev)}
              />
            </ResizableDrawer>
          )}
          {assistantOpen && (
            <ResizableDrawer storageKey="calm.panel.assistant-drawer" label="Resize assistant panel">
              <AssistantTerminalDrawer />
            </ResizableDrawer>
          )}
        </div>
      </div>
      <CommandPalette />
      <GoalSubmitModal />
      <ToastHost />
    </div>
  );
};

// The resizable wrapper takes width even when the drawer has nothing to show, so it mounts only for a selected run.
export function shouldShowSessionDrawer(activeShell: string, runId: string | null | undefined, pinned: boolean): boolean {
  return Boolean(runId) && (activeShell === 'sessions' || pinned);
}
