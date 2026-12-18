import React from 'react';
import { Pin } from 'lucide-react';
import type { FactoryTask, Run } from '../../core/executionTypes';

function statusPillTone(status: string): string {
  if (status === 'WaitingGate') return 'pill--warn';
  return status === 'Failed' ? 'pill--danger' : 'pill--accent';
}

/** "Pin" already means a pinned loop closure in this panel, so the drawer toggle says what it does instead. */
const KeepOpenButton: React.FC<{ pinned: boolean; onToggle: () => void }> = ({ pinned, onToggle }) => (
  <button type="button" className="btn btn-sm drawer-pin-btn" aria-pressed={pinned} onClick={onToggle}>
    <Pin size={12} aria-hidden="true" />{pinned ? 'Release' : 'Keep open'}
  </button>
);

export const SessionDetailHeader: React.FC<{
  run: Run; task: FactoryTask | null; pinned: boolean; onTogglePin?: () => void; onClose: () => void;
}> = ({ run, task, pinned, onTogglePin, onClose }) => (
  <div className="drawer-head">
    <div>
      <span className={`pill ${statusPillTone(run.status)}`}>{run.status}</span>
      <h2 style={{ margin: '6px 0 0', fontSize: 15 }}>{task?.title ?? `Session ${run.id.slice(0, 8)}`}</h2>
      <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 4 }}>{task?.repo ?? 'observer/none'} · {task?.loopRef ?? 'loop'}</div>
    </div>
    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
      {onTogglePin && <KeepOpenButton pinned={pinned} onToggle={onTogglePin} />}
      <button type="button" className="drawer-close" aria-label="Close detail" onClick={onClose}>×</button>
    </div>
  </div>
);
