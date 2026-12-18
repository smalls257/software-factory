import React from 'react';
import { CALM_WORKSPACE_METAS } from '../core/studioTypes';
import { jumpToDecisions } from './sessions/jumpToDecisions';
import { useFactory } from '../state/useFactoryStore';

export interface CalmTopbarProps {
  decisionCount: number;
  runningCount: number;
  observerCount: number;
}

function isServiceUnhealthy(status?: string | null): boolean {
  if (!status) return false;
  const normalized = status.trim().toLowerCase();
  return normalized !== 'healthy' && normalized !== 'ok';
}

export function formatHealthSummary(decisionCount: number, runningCount: number, observerCount: number): string {
  const parts = [`${decisionCount} need your decision`, `${runningCount} running`];
  if (observerCount > 0) parts.push(`${observerCount} read-only observer${observerCount === 1 ? '' : 's'}`);
  return parts.join(' · ');
}

const HealthSummary: React.FC<CalmTopbarProps & { suffix: string; onJump: () => void }> = (
  { decisionCount, runningCount, observerCount, suffix, onJump },
) => {
  const text = `${formatHealthSummary(decisionCount, runningCount, observerCount)}${suffix}`;
  if (decisionCount === 0) return <span>{text}</span>;
  return (
    <button type="button" className="health-pill-link" title="Jump to the runs waiting for you" onClick={onJump}>{text}</button>
  );
};

export const CalmTopbar: React.FC<CalmTopbarProps> = ({
  decisionCount,
  runningCount,
  observerCount,
}) => {
  const { state, actions } = useFactory();
  const activeMeta =
    CALM_WORKSPACE_METAS.find((m) => m.id === state.activeShell) ?? CALM_WORKSPACE_METAS[0];

  const jumpToDecisionList = () => {
    actions.switchShell('sessions');
    jumpToDecisions();
  };

  const orchestratorDegraded = isServiceUnhealthy(state.orchestratorHealth?.status);
  const contextDegraded = isServiceUnhealthy(state.contextHealth?.status);
  const streamErrored =
    state.hubTelemetry.runs === 'error' || state.hubTelemetry.projects === 'error';
  const streamReconnecting =
    state.hubTelemetry.runs === 'reconnecting' || state.hubTelemetry.projects === 'reconnecting';

  const hasDanger = orchestratorDegraded || contextDegraded || streamErrored;
  const hasWarn = decisionCount > 0 || streamReconnecting;
  const dotClass = hasDanger ? 'dot--danger' : hasWarn ? 'dot--warn' : 'dot--ok';

  const warningParts: string[] = [];
  if (orchestratorDegraded) warningParts.push('orchestrator degraded');
  if (contextDegraded) warningParts.push('context degraded');
  if (streamErrored) warningParts.push('live stream error');
  else if (streamReconnecting) warningParts.push('reconnecting');
  const warningSuffix = warningParts.length > 0 ? ` · ${warningParts.join(', ')}` : '';

  return (
    <header className="topbar">
      <div className="topbar-left">
        <h1 className="topbar-title">{activeMeta.label}</h1>
        <span className="topbar-sub">{activeMeta.description}</span>
      </div>
      <div className="topbar-actions">
        <button
          type="button"
          className="quiet-search-btn"
          aria-label="Open command palette"
          onClick={() => actions.setCommandPaletteOpen(true)}
        >
          <span>Search or jump…</span>
          <kbd>⌘K</kbd>
        </button>
        <div className="health-pill" role="status" aria-label="Workspace health summary">
          <span className={`dot ${dotClass}`} />
          <HealthSummary decisionCount={decisionCount} runningCount={runningCount} observerCount={observerCount} suffix={warningSuffix} onJump={jumpToDecisionList} />
        </div>
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => actions.setGoalModalOpen(true)}
        >
          + New Session
        </button>
      </div>
    </header>
  );
};
