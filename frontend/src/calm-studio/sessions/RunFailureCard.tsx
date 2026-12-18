import React from 'react';
import type { Run } from '../../core/executionTypes';
import { describeOutcome } from '../../core/runOutcome';

/** Result sentence first; the raw engine code and error text stay one click away, never dropped. */
export const RunFailureCard: React.FC<{ run: Run; rawText: string }> = ({ run, rawText }) => {
  const outcome = describeOutcome(run.terminationReason ?? rawText, run.cyclesCompleted);
  return (
    <div className="calm-card" role="alert" style={{ background: 'var(--danger-soft)', borderColor: 'var(--danger)', marginBottom: 14, padding: '10px 12px', fontSize: 12.5 }}>
      <strong style={{ color: 'var(--danger)' }}>{outcome?.headline ?? 'Run failed'}</strong>
      <details>
        <summary>Details</summary>
        <div className="session-details">{rawText}</div>
      </details>
    </div>
  );
};
