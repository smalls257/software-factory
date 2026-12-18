import React from 'react';
import type { AgentContainerInfo } from '../../core/platformTypes';

interface RunningContainersTableProps {
  containers: AgentContainerInfo[]; busy: boolean;
  onSweep: () => void; onStop: (name: string) => void;
}

const NOTHING_TO_SWEEP = 'Nothing to sweep: no sandbox containers are running.';
const SWEEP_EXPLANATION = 'Stops every running sandbox container, including ones still working on a task.';

export const RunningContainersTable: React.FC<RunningContainersTableProps> = ({ containers, busy, onSweep, onStop }) => {
  const empty = containers.length === 0;
  const sweepHint = empty ? NOTHING_TO_SWEEP : SWEEP_EXPLANATION;
  return (
    <div className="card-list">
      <div className="registry-card-head">
        <strong>Running Containers ({containers.length})</strong>
        <button type="button" className="btn btn-sm" disabled={busy || empty} title={sweepHint} onClick={onSweep}>
          Sweep Idle Containers
        </button>
      </div>
      {empty && <div className="registry-hint" role="note">{NOTHING_TO_SWEEP}</div>}
      <table className="table-clean">
        <thead><tr><th>Container</th><th>Role</th><th>Uptime</th><th>Status</th><th></th></tr></thead>
        <tbody>
          {empty && <tr><td colSpan={5} className="registry-empty-cell">No sandbox containers are running right now.</td></tr>}
          {containers.map((c) => (
            <tr key={c.id || c.name}>
              <td className="mono">{c.name}</td>
              <td><span className="pill">{c.role}</span></td>
              <td className="mono">{c.runningFor}</td>
              <td><span className="pill pill--accent">{c.status}</span></td>
              <td className="registry-cell-end"><button type="button" className="btn btn-danger btn-sm" onClick={() => onStop(c.name)}>Stop</button></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
};
