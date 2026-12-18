import React, { useEffect, useState } from 'react';
import type { Run } from '../../core/executionTypes';
import { describeKeepWindow, sshCommandFor } from '../../core/keptSandbox';
import { CopyableId } from './CopyableId';

export interface KeptSandboxCardProps {
  run: Run;
  onRelease: (runId: string) => Promise<boolean> | void;
  now?: number;
}

const TICK_MS = 60_000;

// Minute granularity matches the countdown's own resolution; a drawer left open must still flip to the expiry warning.
function useMinuteClock(): number {
  const [nowMs, setNowMs] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNowMs(Date.now()), TICK_MS);
    return () => clearInterval(timer);
  }, []);
  return nowMs;
}

const ReleaseControl: React.FC<{ onConfirm: () => Promise<boolean> | void }> = ({ onConfirm }) => {
  const [confirming, setConfirming] = useState(false);
  const [releasing, setReleasing] = useState(false);
  // A second POST after the first succeeded would 409 and raise a false error banner, so the buttons lock until the release settles.
  const confirm = async () => {
    setReleasing(true);
    try { await onConfirm(); } finally { setReleasing(false); }
  };
  if (!confirming) {
    return <button type="button" className="btn btn-danger btn-sm" onClick={() => setConfirming(true)}>Release</button>;
  }
  return (
    <span style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
      <span style={{ fontSize: 12 }}>Delete this Codespace on GitHub?</span>
      <button type="button" className="btn btn-danger btn-sm" disabled={releasing} onClick={() => void confirm()}>{releasing ? 'Releasing...' : 'Confirm release'}</button>
      <button type="button" className="btn btn-sm" disabled={releasing} onClick={() => setConfirming(false)}>Keep it</button>
    </span>
  );
};

export const KeptSandboxCard: React.FC<KeptSandboxCardProps> = ({ run, onRelease, now }) => {
  const clockMs = useMinuteClock();
  const name = run.keptSandboxName;
  if (!name) return null;
  return (
    <div className="calm-card" style={{ marginBottom: 14 }}>
      <div style={{ fontWeight: 600, marginBottom: 4 }}>Codespace kept for you</div>
      <div className="mono" style={{ fontSize: 12.5 }}>{name}</div>
      <div style={{ fontSize: 12.5, color: 'var(--muted)', margin: '4px 0 8px' }}>
        {describeKeepWindow(run.keptSandboxExpiresAt ?? null, now ?? clockMs)}
      </div>
      <div style={{ marginBottom: 8 }}>
        <CopyableId label="command" value={sshCommandFor(name)} />
      </div>
      <ReleaseControl onConfirm={() => onRelease(run.id)} />
    </div>
  );
};
