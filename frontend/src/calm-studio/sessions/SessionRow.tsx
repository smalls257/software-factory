import React, { useState } from 'react';
import { formatAbsolute, formatAge, formatDuration, shortRunId } from '../../core/sessionRowModel';
import type { SessionRowItem } from './SessionPriorityGroup';
import { WebLink } from '../../components/shared/WebLink';

export interface SessionRowActions {
  onSelectRun: (runId: string) => void;
  onApproveGate: (runId: string) => void;
  onRejectGate: (runId: string) => void;
  onAcknowledgeAttention: (attentionId: string) => void;
  onApproveFiring?: (triggerId: string, firingId: string) => void;
  onRejectFiring?: (triggerId: string, firingId: string) => void;
}

const IssueChip: React.FC<{ item: SessionRowItem }> = ({ item }) => {
  if (!item.issue) return item.issueRef ? <span>{item.issueRef}</span> : null;
  if (!item.issue.url) return <span className="mono">{item.issue.label}</span>;
  return (
    <WebLink className="mono" href={item.issue.url}>
      {item.issue.label}
    </WebLink>
  );
};

const RowButtons: React.FC<{ item: SessionRowItem; actions: SessionRowActions }> = ({ item, actions }) => {
  const { runId, triggerFiring, attentionId } = item;
  if (item.status === 'WaitingGate' && runId) {
    return (<>
      <button type="button" className="btn btn-ok btn-sm" onClick={() => actions.onApproveGate(runId)}>Approve</button>
      <button type="button" className="btn btn-danger btn-sm" onClick={() => actions.onRejectGate(runId)}>Reject</button>
    </>);
  }
  if (triggerFiring) {
    return (<>
      <button type="button" className="btn btn-ok btn-sm" onClick={() => actions.onApproveFiring?.(triggerFiring.triggerId, triggerFiring.firingId)}>Approve</button>
      <button type="button" className="btn btn-danger btn-sm" onClick={() => actions.onRejectFiring?.(triggerFiring.triggerId, triggerFiring.firingId)}>Reject</button>
    </>);
  }
  if (!attentionId) return null;
  return <button type="button" className="btn btn-primary btn-sm" onClick={() => actions.onAcknowledgeAttention(attentionId)}>Acknowledge</button>;
};

const RowTiming: React.FC<{ item: SessionRowItem }> = ({ item }) => {
  const age = formatAge(item.startedAt);
  const duration = formatDuration(item.startedAt, item.endedAt);
  if (!age) return null;
  return (
    <span className="session-when">
      <time dateTime={item.startedAt ?? undefined} title={formatAbsolute(item.startedAt)}>{age}</time>
      {duration && <span title="Time from start to finish"> · took {duration}</span>}
    </span>
  );
};

const RowIdentity: React.FC<{ item: SessionRowItem }> = ({ item }) => {
  const runTag = shortRunId(item.runId);
  return (
    <>
      <span>{item.repo}</span><IssueChip item={item} />
      {runTag && <span className="mono session-id" title={`Run ${item.runId}`}>run {runTag}</span>}
      <span className="pill mono">{item.loopLabel}</span>
    </>
  );
};

const RowDetails: React.FC<{ item: SessionRowItem }> = ({ item }) => (
  <>
    <div className="session-details">{item.summary}</div>
    {!item.runId && item.attentionId && (
      <div role="note" className="session-meta">No run is linked to this item, so there is no run detail to open.</div>
    )}
  </>
);

export const SessionRow: React.FC<{ item: SessionRowItem; dotClass: string; actions: SessionRowActions }> = ({ item, dotClass, actions }) => {
  const [open, setOpen] = useState(false);
  const failed = /fail|error|cancel/i.test(item.status);
  const openRun = () => (item.runId ? actions.onSelectRun(item.runId) : setOpen(true));
  return (
    <div className={`session-row${item.group === 'attention' ? ' session-row--attention' : ''}`}>
      <div className="session-main">
        <div className="session-top">
          <span className={`dot ${dotClass}`} />
          <button type="button" className="session-title session-title-btn" title={item.title} onClick={openRun}>{item.title}</button>
          <span className={`pill${failed ? ' pill--danger' : ''}`}>{item.status}</span>
        </div>
        {item.headline && <div className="session-headline">{item.headline}</div>}
        <div className="session-meta">
          <RowTiming item={item} /><RowIdentity item={item} />
          <button type="button" className="group-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? 'Hide details' : 'Details'}
          </button>
        </div>
        {open && <RowDetails item={item} />}
      </div>
      <div className="session-actions"><RowButtons item={item} actions={actions} /></div>
    </div>
  );
};
