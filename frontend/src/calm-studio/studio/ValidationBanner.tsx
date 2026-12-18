import React from 'react';
import type { LoopValidationOutcome } from '../../state/storeHarnessActions';

export interface DraftVerdict { definitionKey: string; outcome: LoopValidationOutcome }

function verdictText(outcome: LoopValidationOutcome): string {
  return outcome.ok
    ? `✓ Validated closure hash ${outcome.content_hash.slice(0, 12)} · ${outcome.node_count} nodes`
    : `✕ Validation failed: ${outcome.error}`;
}

export const ValidationBanner: React.FC<{ outcome: LoopValidationOutcome; onDismiss: () => void }> = ({ outcome, onDismiss }) => {
  const style: React.CSSProperties = {
    padding: '6px 20px', fontSize: 12, borderBottom: '1px solid var(--border)', display: 'flex', justifyContent: 'space-between', alignItems: 'center',
    background: outcome.ok ? 'var(--ok-soft)' : 'var(--danger-soft)', color: outcome.ok ? 'var(--ok)' : 'var(--danger)',
  };
  return (
    <div role="status" style={style}>
      <span>{verdictText(outcome)}</span>
      <button type="button" className="group-toggle" onClick={onDismiss}>Dismiss</button>
    </div>
  );
};
