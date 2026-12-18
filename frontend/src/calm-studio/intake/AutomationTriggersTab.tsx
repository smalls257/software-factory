import React, { useEffect, useState } from 'react';
import { newestRefsOnly } from '../../core/newestRefs';
import type { TriggerFiring } from '../../core/triggerTypes';
import './intake.css';
import { TriggerSandboxEditor } from './TriggerSandboxEditor';
import { TriggerCreateForm } from './TriggerCreateForm';
import { useFactory } from '../../state/useFactoryStore';
import { latestLoopRef } from '../../core/loopDslGenerator';
import { STARTER_LOOPS } from '../../core/starterLibrary';

const TriggerFiringsLedger: React.FC<{
  triggerId: string;
  firings: TriggerFiring[];
  onApprove: (firingId: string) => void;
  onReject: (firingId: string) => void;
}> = ({ triggerId, firings, onApprove, onReject }) => (
  <div style={{ padding: '10px 12px', background: 'var(--surface-subtle)', borderRadius: 8 }} aria-label={`Firing ledger ${triggerId}`}>
    <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 8 }}>Recent Trigger Firings ({firings.length})</div>
    {firings.length === 0 ? (
      <div style={{ fontSize: 12, color: 'var(--muted)' }}>No firing events recorded yet.</div>
    ) : (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
        {firings.map((f) => (
          <div key={f.id} className="step-row" style={{ gap: 10, flexWrap: 'wrap' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <span className={`pill mono ${f.outcome === 'awaiting_approval' ? 'pill--warn' : f.outcome === 'rejected' ? 'pill--danger' : 'pill--ok'}`}>{f.outcome}</span>
              <span className="mono" style={{ fontSize: 11, color: 'var(--muted)' }}>{f.received_at}</span>
              {f.outcome_detail && <span style={{ fontSize: 12 }}>{f.outcome_detail}</span>}
              {f.superseded_by && <span className="pill mono">superseded by {f.superseded_by}</span>}
            </div>
            {f.outcome === 'awaiting_approval' && (
              <div style={{ display: 'flex', gap: 6 }}>
                <button type="button" className="btn btn-ok btn-sm" onClick={() => onApprove(f.id)}>Approve</button>
                <button type="button" className="btn btn-danger btn-sm" onClick={() => onReject(f.id)}>Reject</button>
              </div>
            )}
          </div>
        ))}
      </div>
    )}
  </div>
);

export const AutomationTriggersTab: React.FC = () => {
  const { state, actions } = useFactory();
  const project = state.projects.find((p) => p.id === state.selection.projectId) ?? state.projects[0] ?? null;

  const projectId = project?.id;
  useEffect(() => { if (projectId) void actions.loadProjectTriggers(projectId); }, [projectId]);

  const [expandedTriggerId, setExpandedTriggerId] = useState<string | null>(null);
  const [sandboxEditId, setSandboxEditId] = useState<string | null>(null);

  const toggleFirings = (triggerId: string) => {
    if (expandedTriggerId === triggerId) return setExpandedTriggerId(null);
    setExpandedTriggerId(triggerId);
    void actions.loadTriggerFirings(triggerId);
  };

  const loopChoices = newestRefsOnly([STARTER_LOOPS.deliverFeature, STARTER_LOOPS.buildFeature, STARTER_LOOPS.runGithubDeploy, STARTER_LOOPS.watchHealth, STARTER_LOOPS.reviewPullRequest, ...state.loops.map(latestLoopRef).filter((ref): ref is string => ref !== null)]);
  const visibleTriggers = state.triggers.filter((t) => t.trigger.project_id === projectId);

  return (
    <div>
      <TriggerCreateForm project={project} loopChoices={loopChoices} />

      <div className="card-list">
        <table className="table-clean">
          <thead><tr><th>Trigger</th><th>Kind</th><th>Target Loop</th><th>Repository</th><th>Actions</th></tr></thead>
          <tbody>
            {visibleTriggers.length === 0 && <tr><td colSpan={5} style={{ textAlign: 'center', color: 'var(--muted)' }}>No triggers yet. A trigger runs a loop automatically when an event happens, such as a pull request opening or a branch merging. Create one above.</td></tr>}
            {visibleTriggers.map((ov) => {
              const { trigger } = ov;
              return (
                <React.Fragment key={trigger.id}>
                  <tr>
                    <td><strong>{trigger.name}</strong></td>
                    <td><span className="pill mono">{trigger.firing.kind}</span></td>
                    <td className="mono">
                      {trigger.loop_ref}
                      {ov.update_available && <span className="pill pill--warn mono" style={{ marginLeft: 6 }}>update @{ov.latest_version ?? 'latest'}</span>}
                    </td>
                    <td className="mono">{trigger.repo}</td>
                    <td style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                      <button type="button" className={`btn btn-sm${trigger.state === 'active' ? ' btn-ok' : ''}`} onClick={() => void (trigger.state === 'active' ? actions.pauseTrigger(trigger.id) : actions.resumeTrigger(trigger.id))}>{trigger.state === 'active' ? 'Active' : 'Paused'}</button>
                      <button type="button" className="btn btn-sm" onClick={() => void actions.fireTrigger(trigger.id)}>Fire Now</button>
                      <button type="button" className="btn btn-sm" onClick={() => setSandboxEditId(sandboxEditId === trigger.id ? null : trigger.id)}>Sandbox</button>
                      <button type="button" className="btn btn-sm" onClick={() => toggleFirings(trigger.id)}>Firings</button>
                      <button type="button" className="btn btn-danger btn-sm" onClick={() => void actions.deleteTrigger(trigger.id)}>Delete</button>
                    </td>
                  </tr>
                  {sandboxEditId === trigger.id && (
                    <tr><td colSpan={5}><TriggerSandboxEditor trigger={trigger} onSave={(bindings) => actions.updateTriggerBindings(trigger.id, bindings)} /></td></tr>
                  )}
                  {expandedTriggerId === trigger.id && (
                    <tr>
                      <td colSpan={5}>
                        <TriggerFiringsLedger triggerId={trigger.id} firings={state.triggerFirings[trigger.id] ?? []} onApprove={(fid) => void actions.approveTriggerFiring(trigger.id, fid)} onReject={(fid) => void actions.rejectTriggerFiring(trigger.id, fid)} />
                      </td>
                    </tr>
                  )}
                </React.Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
};
