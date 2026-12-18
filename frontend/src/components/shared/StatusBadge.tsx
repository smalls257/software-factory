import React from 'react';

export interface StatusBadgeProps {
  status: string;
  label?: string;
}

function resolveTone(status: string): 'ok' | 'warn' | 'err' | 'active' | 'muted' {
  const s = status.toLowerCase();
  if (s === 'completed' || s === 'ok' || s === 'connected' || s === 'active') return 'ok';
  if (s === 'waitinggate' || s === 'waiting_gate' || s === 'reconnecting' || s === 'paused' || s === 'hold') return 'warn';
  if (s === 'failed' || s === 'error' || s === 'rejected') return 'err';
  if (s === 'running' || s === 'queued') return 'active';
  return 'muted';
}

export const StatusBadge: React.FC<StatusBadgeProps> = ({ status, label }) => {
  const tone = resolveTone(status);
  return (
    <span className={`fc-badge fc-badge--${tone}`} data-status={status}>
      <span className="fc-badge__dot" aria-hidden="true" />
      <span>{label ?? status}</span>
    </span>
  );
};
