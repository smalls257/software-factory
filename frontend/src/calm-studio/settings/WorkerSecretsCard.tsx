import React, { useEffect, useMemo } from 'react';
import { InfoTip } from '../../components/shared/InfoTip';
import { readinessMatrix, type ReadinessCell, type ReadinessRow } from '../../core/secretReadiness';
import { useFactory } from '../../state/useFactoryStore';
import './settings.css';

const EMPTY_STATE = 'No worker has reported yet. Start the worker; it reports at startup.';

function cellLabel(cell: ReadinessCell): string {
  if (cell.state === 'present') return `✓ ${cell.workerId}`;
  return cell.state === 'missing' ? `✗ missing · ${cell.workerId}` : `… stale · ${cell.workerId}`;
}

// The env key convention (model_api_key -> MODEL_API_KEY) is what the worker secrets file reads.
const fixLine = (name: string) => `add ${name.toUpperCase()}=… to the worker secrets file`;

const SecretRow: React.FC<{ row: ReadinessRow }> = ({ row }) => (
  <div className="step-row">
    <div>
      <strong className="mono">{row.name}</strong>
      {row.declaredBy.map((who) => <div key={who} className="mono settings-provider-url">declared by {who}</div>)}
      {row.cells.some((c) => c.state === 'missing') && <div className="mono settings-provider-url">{fixLine(row.name)}</div>}
    </div>
    <div className="settings-inline">
      {row.cells.map((cell) => (
        <span key={cell.workerId} className={`pill mono ${cell.state === 'present' ? 'pill--ok' : 'pill--warn'}`}>{cellLabel(cell)}</span>
      ))}
    </div>
  </div>
);

export const WorkerSecretsCard: React.FC = () => {
  const { state, actions } = useFactory();
  const surface = state.harness?.secretReadiness ?? null;
  useEffect(() => { void actions.harnessActions?.refreshSecretReadiness?.(); }, []);
  const rows = useMemo(() => (surface ? readinessMatrix(surface.requirements, surface.workers, Date.now()) : []), [surface]);
  const noWorkers = surface !== null && surface.workers.length === 0;
  return (
    <div className="calm-card">
      <div style={{ display: 'flex', alignItems: 'center', marginBottom: 12 }}>
        <h3 style={{ margin: 0, fontSize: 14.5 }}>Worker secrets</h3>
        <InfoTip about="worker secrets" text="Secret values live on each worker. Studio shows only which names each worker has reported, never a value." />
      </div>
      {noWorkers && <div style={{ fontSize: 12.5, color: 'var(--muted)' }}>{EMPTY_STATE}</div>}
      {surface && !noWorkers && rows.length === 0 && <div style={{ fontSize: 12.5, color: 'var(--muted)' }}>No loop, agent or provider declares a secret yet.</div>}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        {!noWorkers && rows.map((row) => <SecretRow key={row.name} row={row} />)}
      </div>
    </div>
  );
};
