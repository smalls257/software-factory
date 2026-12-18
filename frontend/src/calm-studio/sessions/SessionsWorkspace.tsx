import React, { useMemo, useState } from 'react';
import type { FactoryTask } from '../../core/executionTypes';
import { useFactory } from '../../state/useFactoryStore';
import './sessions.css';
import { FleetPulseBar } from './FleetPulseBar';
import { UnstartedFailedTasksCard, findUnstartedFailedTasks } from './UnstartedFailedTasksCard';
import { SessionHistoryControls } from './SessionHistoryControls';
import {
  classifySessions,
  SessionPriorityGroup,
  type SessionGroupId,
} from './SessionPriorityGroup';

type FilterId = 'all' | SessionGroupId | 'queued';

const FILTER_CHIPS: ReadonlyArray<{ id: FilterId; label: string }> = [
  { id: 'all', label: 'All' },
  { id: 'attention', label: 'Needs Me' },
  { id: 'active', label: 'Active' },
  { id: 'failed', label: 'Failed' },
  { id: 'queued', label: 'Queued' },
  { id: 'observer', label: 'Observers' },
  { id: 'completed', label: 'Completed' },
];

const GROUP_SPECS: ReadonlyArray<{ id: SessionGroupId; label: string; dot: string }> = [
  { id: 'attention', label: 'Needs Your Decision', dot: 'dot--warn' },
  { id: 'active', label: 'Running Smoothly', dot: 'dot--accent' },
  { id: 'failed', label: 'Failed & Cancelled', dot: 'dot--danger' },
  { id: 'observer', label: 'Prod Observers (Read-Only)', dot: 'dot--ok' },
  { id: 'completed', label: 'Completed & Merged', dot: 'dot--muted' },
];

const QueuedHeldTasksCard: React.FC<{
  tasks: FactoryTask[];
  projectId: string | null;
  onReleaseHeld: (projectId: string) => void;
}> = ({ tasks, projectId, onReleaseHeld }) => {
  if (tasks.length === 0) return null;
  const heldTasks = tasks.filter((t) => t.status === 'Hold');
  const releaseProjectId = projectId ?? heldTasks.find((t) => t.projectId)?.projectId ?? null;

  return (
    <section className="session-group" aria-label="Queued & Held Tasks">
      <div className="group-header">
        <div className="group-title">
          <span className="dot dot--warn" />
          <span>Queued &amp; Held Tasks ({tasks.length})</span>
        </div>
        {heldTasks.length > 0 && releaseProjectId && (
          <button type="button" className="btn btn-primary btn-sm" onClick={() => onReleaseHeld(releaseProjectId)}>
            Release Held Tasks
          </button>
        )}
      </div>
      <div className="card-list">
        {tasks.map((task) => (
          <div
            key={task.id}
            style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, padding: '11px 16px', borderBottom: '1px solid var(--border)' }}
          >
            <div>
              <div style={{ fontWeight: 600, fontSize: 13 }}>{task.title}</div>
              <div style={{ fontSize: 12, color: 'var(--muted)' }}>
                {task.repo} · {task.loopRef || 'default loop'} · Priority: {task.priority}
              </div>
            </div>
            <span className={`pill${task.status === 'Hold' ? ' pill--warn' : ''}`}>{task.status}</span>
          </div>
        ))}
      </div>
    </section>
  );
};

export const SessionsWorkspace: React.FC = () => {
  const { state, actions } = useFactory();
  const [filter, setFilter] = useState<FilterId>('all');
  const [query, setQuery] = useState('');
  const [collapsed, setCollapsed] = useState<Partial<Record<SessionGroupId, boolean>>>({});

  const { filteredItems, pendingTasks } = useMemo(() => {
    const all = classifySessions(state.runs, state.tasks, state.attention, state.triggers, state.selection.projectId);
    const q = query.trim().toLowerCase();
    const items = all.filter((item) => {
      if (filter === 'queued') return item.status === 'Queued';
      if (filter !== 'all' && item.group !== filter) return false;
      if (!q) return true;
      return `${item.title} ${item.repo} ${item.loopLabel} ${item.issueRef ?? ''} ${item.summary}`.toLowerCase().includes(q);
    });

    const activeRunTaskIds = new Set(
      state.runs.filter((r) => r.status === 'Running' || r.status === 'WaitingGate' || r.status === 'Queued').map((r) => r.taskId),
    );
    const queuedTasks = state.tasks.filter((t) => {
      if (t.status !== 'Queued' && t.status !== 'Hold') return false;
      if (activeRunTaskIds.has(t.id)) return false;
      if (state.selection.projectId && t.projectId !== state.selection.projectId) return false;
      return !q || `${t.title} ${t.repo} ${t.loopRef ?? ''}`.toLowerCase().includes(q);
    });
    return { filteredItems: items, pendingTasks: queuedTasks };
  }, [state.runs, state.tasks, state.attention, state.triggers, state.selection.projectId, filter, query]);

  const unstartedFailedTasks = useMemo(
    () => findUnstartedFailedTasks(state.tasks, state.selection.projectId),
    [state.tasks, state.selection.projectId],
  );
  const showUnstartedCard = (filter === 'all' || filter === 'failed') && unstartedFailedTasks.length > 0;
  const showQueuedCard = (filter === 'all' || filter === 'queued') && pendingTasks.length > 0;

  return (
    <div className="container-calm container-calm--sessions">
      <FleetPulseBar />
      <div className="filter-bar" style={{ marginBottom: 12 }}>
        <div className="filter-chips" role="tablist" aria-label="Session priority filter">
          {FILTER_CHIPS.map((chip) => (
            <button key={chip.id} type="button" className={`chip-btn${filter === chip.id ? ' active' : ''}`} onClick={() => setFilter(chip.id)}>
              {chip.label}
            </button>
          ))}
        </div>
        <input
          className="inline-search" type="search" aria-label="Filter sessions" value={query}
          onChange={(e) => setQuery(e.target.value)} placeholder="Filter sessions, repos, PRs…"
        />
      </div>
      <SessionHistoryControls />

      {filteredItems.length === 0 && !showQueuedCard && !showUnstartedCard ? (
        <div className="calm-card" style={{ textAlign: 'center', color: 'var(--muted)' }}>
          No sessions match this filter. Click <strong>+ New Session</strong> to launch a loop.
        </div>
      ) : (
        GROUP_SPECS.map((group) => (
          <SessionPriorityGroup
            key={group.id} groupId={group.id} label={group.label} dotClass={group.dot}
            items={filteredItems.filter((i) => i.group === group.id)}
            collapsed={Boolean(collapsed[group.id])}
            onToggleCollapse={(id) => setCollapsed((prev) => ({ ...prev, [id]: !prev[id] }))}
            onSelectRun={(runId) => actions.updateSelection({ runId })}
            onApproveGate={(runId) => void actions.approveGate(runId)}
            onRejectGate={(runId) => void actions.rejectGate(runId)}
            onAcknowledgeAttention={(attId) => void actions.resolveAttention(attId)}
            onApproveFiring={(trigId, firingId) => void actions.approveTriggerFiring(trigId, firingId)}
            onRejectFiring={(trigId, firingId) => void actions.rejectTriggerFiring(trigId, firingId)}
          />
        ))
      )}

      {showUnstartedCard && <UnstartedFailedTasksCard tasks={unstartedFailedTasks} />}

      {showQueuedCard && (
        <QueuedHeldTasksCard
          tasks={pendingTasks}
          projectId={state.selection.projectId}
          onReleaseHeld={(pid) => void actions.harnessActions?.releaseHeldTasks?.(pid)}
        />
      )}
    </div>
  );
};
