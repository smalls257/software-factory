import React, { useState } from 'react';
import { InfoTip } from '../../components/shared/InfoTip';
import { useFactory } from '../../state/useFactoryStore';

function formatSuccessRate(rate: number, total7d: number): string {
  if (total7d <= 0 && rate === 0) return '—';
  return `${Math.round(rate <= 1 ? rate * 100 : rate)}%`;
}

function formatDurationSeconds(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return '0s';
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const mins = Math.floor(seconds / 60);
  const rem = Math.round(seconds % 60);
  return rem > 0 ? `${mins}m ${rem}s` : `${mins}m`;
}

export const FleetPulseBar: React.FC = () => {
  const { state, actions } = useFactory();
  const [expanded, setExpanded] = useState(false);
  const metrics = state.harness?.operationalMetrics ?? null;
  const analytics = state.harness?.agentAnalytics ?? null;
  const refreshing = Boolean(state.loading.analytics);

  const handleToggleDetails = () => {
    const next = !expanded;
    setExpanded(next);
    if (next && !analytics) {
      void actions.harnessActions?.refreshFleetTelemetry?.(state.selection.projectId);
    }
  };

  return (
    <section className="calm-card" aria-label="Fleet operational pulse" style={{ padding: '9px 14px', marginBottom: 14 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', fontSize: 12.5 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap' }}>
          <strong style={{ fontSize: 12 }}>Fleet Pulse</strong>
          <span>Runs Today: <strong className="mono">{metrics?.totalRunsToday ?? '—'}</strong></span>
          <span>7d Success Rate (↑): <strong className="mono">{metrics ? formatSuccessRate(metrics.successRateLast7Days, metrics.totalRunsLast7Days) : '—'}</strong></span>
          <span>Avg Duration (↓): <strong className="mono">{metrics ? formatDurationSeconds(metrics.avgDurationSecondsLast7Days) : '—'}</strong></span>
          <span>7d Retries (↓): <strong className="mono">{metrics?.retryCountLast7Days ?? '—'}</strong></span>
          <span>Queue Depth (↓): <strong className="mono">{metrics?.queueDepth ?? '—'}</strong></span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <button type="button" className="btn btn-sm" onClick={handleToggleDetails}>
            {expanded ? 'Hide Details' : 'Details'}
          </button>
          <button
            type="button" className="btn btn-sm" disabled={refreshing}
            onClick={() => void actions.harnessActions?.refreshFleetTelemetry?.(state.selection.projectId)}
          >
            Refresh Metrics
          </button>
        </div>
      </div>

      {expanded && (
        <div style={{ marginTop: 10, borderTop: '1px solid var(--border)', paddingTop: 10 }}>
          {!analytics || analytics.agents.length === 0 ? (
            <div style={{ fontSize: 12, color: 'var(--muted)' }}>
              {refreshing ? 'Loading 7-day agent analytics…' : 'No loop agent steps recorded in the last 7 days.'}
            </div>
          ) : (
            <table className="table-clean" aria-label="Loop agent analytics">
              <thead>
                <tr>
                  <th>Loop Agent</th>
                  <th>Invocations<InfoTip about="invocations" text="How many loop steps ran this agent in the last 7 days." /></th>
                  <th>Autonomous / Manual / Unknown<InfoTip about="autonomous, manual and unknown" text="Autonomous steps came from a trigger or another automated source. Manual steps came from a task a person created. Unknown means the task has no recorded origin." /></th>
                  <th>Steps Completed (↑)</th>
                  <th>Steps Failed (↓)</th>
                </tr>
              </thead>
              <tbody>
                {analytics.agents.map((row) => (
                  <tr key={row.agentName}>
                    <td className="mono">{row.agentName}</td>
                    <td className="mono">{row.totalInvocations}</td>
                    <td className="mono">{row.autonomousInvocations} / {row.manualInvocations} / {row.unknownInvocations}</td>
                    <td className="mono">{row.stepsCompleted}</td>
                    <td className="mono">{row.stepsFailed}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </section>
  );
};
