import React from 'react';
import { InfoTip } from '../../components/shared/InfoTip';
import { SessionRow } from './SessionRow';
import type { SessionGroupId, SessionRowItem } from './sessionClassifier';

// Classification moved to sessionClassifier.ts; re-exported so existing importers keep working.
export { classifySessions, extractRunFailureSummary } from './sessionClassifier';
export type { SessionGroupId, SessionRowItem } from './sessionClassifier';

export interface SessionPriorityGroupProps {
  groupId: SessionGroupId; label: string; dotClass: string; items: SessionRowItem[]; collapsed: boolean;
  onToggleCollapse: (id: SessionGroupId) => void; onSelectRun: (runId: string) => void;
  onApproveGate: (runId: string) => void; onRejectGate: (runId: string) => void;
  onAcknowledgeAttention: (attentionId: string) => void;
  onApproveFiring?: (triggerId: string, firingId: string) => void;
  onRejectFiring?: (triggerId: string, firingId: string) => void;
}

// Only the groups whose names do not say what the user is expected to do get a tip.
const GROUP_TIPS: Partial<Record<SessionGroupId, string>> = {
  attention: 'Runs and triggers waiting on you: a gate to approve or reject, a trigger start to approve, or an alert to acknowledge.',
  observer: 'Read-only runs that watch production. They do not change code and do not need a repository.',
};

export const SessionPriorityGroup: React.FC<SessionPriorityGroupProps> = ({
  groupId, label, dotClass, items, collapsed, onToggleCollapse, onSelectRun,
  onApproveGate, onRejectGate, onAcknowledgeAttention, onApproveFiring, onRejectFiring,
}) => {
  if (items.length === 0) return null;
  const rowActions = { onSelectRun, onApproveGate, onRejectGate, onAcknowledgeAttention, onApproveFiring, onRejectFiring };
  return (
    <section className="session-group" id={`session-group-${groupId}`} aria-label={label}>
      <div className="group-header">
        <div className="group-title">
          <span className={`dot ${dotClass}`} />
          <span>{label} ({items.length})</span>
          {GROUP_TIPS[groupId] && <InfoTip about={label} text={GROUP_TIPS[groupId]} />}
        </div>
        <button type="button" className="group-toggle" onClick={() => onToggleCollapse(groupId)}>
          {collapsed ? 'Expand' : 'Collapse'}
        </button>
      </div>
      {!collapsed && (
        <div className="card-list">
          {items.map((item) => (
            <SessionRow key={item.id} item={item} dotClass={dotClass} actions={rowActions} />
          ))}
        </div>
      )}
    </section>
  );
};
