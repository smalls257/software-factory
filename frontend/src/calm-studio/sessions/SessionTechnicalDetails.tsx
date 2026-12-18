import React from 'react';
import type { Run } from '../../core/executionTypes';
import { formatAbsolute, formatAge, formatDuration } from '../../core/sessionRowModel';
import { CopyableId } from './CopyableId';

const StartedAt: React.FC<{ run: Run }> = ({ run }) => {
  const age = formatAge(run.startedAt);
  const duration = formatDuration(run.startedAt, run.completedAt);
  if (!age) return null;
  return (
    <span>
      Started <time dateTime={run.startedAt} title={formatAbsolute(run.startedAt)}>{age}</time>
      {duration && ` · took ${duration}`}
    </span>
  );
};

/** Muted, below the title: ids help support and debugging but are not the thing a reader scans for. */
export const SessionTechnicalDetails: React.FC<{ run: Run; pinHash: string | null }> = ({ run, pinHash }) => (
  <div className="technical-details" aria-label="Technical details">
    <StartedAt run={run} />
    <CopyableId label="Run id" value={run.id} shown={run.id.slice(0, 8)} />
    {pinHash && <CopyableId label="Pin" value={pinHash} shown={pinHash.slice(0, 12)} />}
  </div>
);
