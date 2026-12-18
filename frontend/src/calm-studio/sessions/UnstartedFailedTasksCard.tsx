import React from 'react';
import type { FactoryTask } from '../../core/executionTypes';

// tasks.failure_reason is non-null exactly while a task's latest attempt failed before a run
// started (the server clears it whenever a new attempt begins). So a Failed task with a reason
// belongs here even if it has older runs: a requeue after a fix that fails to start leaves the
// old run behind, and hiding the reason there would hide the very case this card exists for.
export function findUnstartedFailedTasks(tasks: FactoryTask[], projectId: string | null): FactoryTask[] {
  return tasks.filter((t) =>
    t.status === 'Failed'
    && Boolean(t.failureReason)
    && (!projectId || t.projectId === projectId));
}

export const UnstartedFailedTasksCard: React.FC<{ tasks: FactoryTask[] }> = ({ tasks }) => (
  <section className="session-group" aria-label="Failed to Start">
    <div className="group-header">
      <div className="group-title">
        <span className="dot dot--danger" />
        <span>Failed to Start ({tasks.length})</span>
      </div>
    </div>
    <div className="card-list">
      {tasks.map((task) => <UnstartedFailedTaskRow key={task.id} task={task} />)}
    </div>
  </section>
);

const UnstartedFailedTaskRow: React.FC<{ task: FactoryTask }> = ({ task }) => (
  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, padding: '11px 16px', borderBottom: '1px solid var(--border)' }}>
    <div style={{ minWidth: 0 }}>
      <div style={{ fontWeight: 600, fontSize: 13 }}>{task.title}</div>
      <div style={{ fontSize: 12, color: 'var(--muted)' }}>{task.repo} · {task.loopRef || 'no loop'}</div>
      <div
        title={task.failureReason ?? undefined}
        style={{ fontSize: 12, color: 'var(--danger)', overflowWrap: 'anywhere', display: '-webkit-box', WebkitLineClamp: 3, WebkitBoxOrient: 'vertical', overflow: 'hidden' }}
      >
        {task.failureReason}
      </div>
    </div>
    <span className="pill pill--danger">Failed</span>
  </div>
);
