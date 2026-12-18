import React, { useState } from 'react';
import { Check, XCircle } from 'lucide-react';
import { useFactory } from '../../state/useFactoryStore';

export interface GateActionBarProps {
  runId: string;
}

export const GateActionBar: React.FC<GateActionBarProps> = ({ runId }) => {
  const { state, actions } = useFactory();
  const [comment, setComment] = useState('');
  const busy = Boolean(state.loading.runDetail);

  return (
    <div className="fc-gate-bar">
      <input
        type="text"
        value={comment}
        placeholder="Gate decision note (optional)..."
        onChange={(e) => setComment(e.target.value)}
        disabled={busy}
      />
      <button
        type="button"
        className="fc-btn fc-btn--primary"
        disabled={busy}
        onClick={() => void actions.approveGate(runId, comment || undefined)}
      >
        <Check size={14} /> Approve Gate
      </button>
      <button
        type="button"
        className="fc-btn fc-btn--danger"
        disabled={busy}
        onClick={() => void actions.rejectGate(runId, comment || undefined)}
      >
        <XCircle size={14} /> Reject Gate
      </button>
    </div>
  );
};
