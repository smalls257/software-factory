import React from 'react';
import { Check, ExternalLink, ShieldAlert, X } from 'lucide-react';
import type { GitHubDeployment, GitHubWorkflowJob, GitHubWorkflowRun } from '../../core/cicdTypes';
import type { Run } from '../../core/executionTypes';
import { WorkflowDispatchForm } from './WorkflowDispatchForm';
import { WebLink } from './WebLink';

export interface GitHubCicdTabProps {
  activeRepo: string;
  runs: Run[];
  workflowRuns: GitHubWorkflowRun[];
  workflowJobs: GitHubWorkflowJob[];
  selectedWorkflowRunId: number | null;
  deployments: GitHubDeployment[];
  /** Set when deployments could not be read; carries the permission GitHub named (e.g. deployments=read). */
  deploymentsUnavailable?: string | null;
  busy: boolean;
  /** Workflow file names that exist in the active repo; dispatch is only allowed for these. */
  workflowFiles?: string[];
  branchNames?: string[];
  catalogError?: string | null;
  onRefreshCicd: () => void;
  onLoadJobs: (runId: number) => void;
  onDispatchWorkflow: (workflow: string, ref: string) => Promise<boolean>;
  onApproveGate: (runId: string) => void;
  onRejectGate: (runId: string) => void;
}

const BADGE_MAP: Record<string, string> = {
  success: 'fc-badge fc-badge--ok',
  active: 'fc-badge fc-badge--ok',
  completed: 'fc-badge fc-badge--ok',
  failure: 'fc-badge fc-badge--err',
  error: 'fc-badge fc-badge--err',
  cancelled: 'fc-badge fc-badge--err',
  timed_out: 'fc-badge fc-badge--err',
  in_progress: 'fc-badge fc-badge--warn',
  queued: 'fc-badge fc-badge--warn',
  waiting: 'fc-badge fc-badge--warn',
  pending: 'fc-badge fc-badge--warn',
};

function badgeClass(status: string, conclusion?: string | null): string {
  return BADGE_MAP[(conclusion || status).toLowerCase()] ?? 'fc-badge';
}

export const GitHubCicdTab: React.FC<GitHubCicdTabProps> = ({
  activeRepo, runs, workflowRuns, workflowJobs, selectedWorkflowRunId, deployments, deploymentsUnavailable = null, busy,
  workflowFiles = [], branchNames = [], catalogError = null, onRefreshCicd, onLoadJobs, onDispatchWorkflow, onApproveGate, onRejectGate,
}) => {
  const waitingGates = runs.filter((r) => r.status === 'WaitingGate');

  return (
    <div className="fc-drawer__section">
      <WorkflowDispatchForm
        activeRepo={activeRepo} busy={busy} workflowFiles={workflowFiles} branchNames={branchNames}
        catalogError={catalogError} onRefreshCicd={onRefreshCicd} onDispatch={onDispatchWorkflow}
      />

      {waitingGates.length > 0 && (
        <div className="fc-drawer__list" aria-label="Factory Job Gates">
          <h4><ShieldAlert size={13} aria-hidden="true" /> Factory Job Gates ({waitingGates.length})</h4>
          {waitingGates.map((gateRun) => (
            <div key={gateRun.id} className="fc-drawer-card">
              <div className="fc-drawer-card__head">
                <div>
                  <strong>{gateRun.task?.title ?? `Run ${gateRun.id.slice(0, 8)}`}</strong>
                  <span className="fc-badge fc-badge--warn"><span className="fc-badge__dot" />WaitingGate</span>
                </div>
                <div className="fc-drawer-card__actions">
                  <button type="button" className="fc-btn fc-btn--sm fc-btn--primary" disabled={busy} onClick={() => onApproveGate(gateRun.id)}>
                    <Check size={12} aria-hidden="true" /><span>Approve Gate</span>
                  </button>
                  <button type="button" className="fc-btn fc-btn--sm fc-btn--danger" disabled={busy} onClick={() => onRejectGate(gateRun.id)}>
                    <X size={12} aria-hidden="true" /><span>Reject Gate</span>
                  </button>
                </div>
              </div>
              <div className="fc-drawer-card__meta">
                <code>{gateRun.id.slice(0, 8)}</code>
                {gateRun.task?.repo && <span>{gateRun.task.repo}</span>}
                {gateRun.task?.loopRef && <span className="fc-provenance-chip">{gateRun.task.loopRef}</span>}
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="fc-drawer__list" aria-label="GitHub Workflow Runs">
        <h4>Workflow Runs ({workflowRuns.length})</h4>
        {workflowRuns.length === 0 && (
          <div className="fc-drawer__empty">No workflow runs loaded. Select a repository and click Refresh CI/CD.</div>
        )}
        {workflowRuns.map((run) => (
          <div key={run.id} className="fc-drawer-card">
            <div className="fc-drawer-card__head">
              <div>
                <strong>#{run.run_number ?? run.id} {run.display_title || run.name}</strong>
                <span className={badgeClass(run.status, run.conclusion)}>
                  <span className="fc-badge__dot" />{run.conclusion || run.status}
                </span>
              </div>
              <div className="fc-drawer-card__actions">
                <button type="button" className="fc-btn fc-btn--sm" disabled={busy} onClick={() => onLoadJobs(run.id)}>Jobs</button>
                <WebLink className="fc-btn fc-btn--sm" href={run.html_url} aria-label={`Open run ${run.id} on GitHub`}>
                  <ExternalLink size={12} aria-hidden="true" />
                </WebLink>
              </div>
            </div>
            <div className="fc-drawer-card__meta">
              {run.head_branch && <span className="fc-provenance-chip">{run.head_branch}</span>}
              {run.head_sha && <code>{run.head_sha.slice(0, 7)}</code>}
              {run.actor && <span>@{run.actor}</span>}
              {run.event && <span>{run.event}</span>}
            </div>
            {selectedWorkflowRunId === run.id && (
              <div className="fc-drawer__list" aria-label={`Jobs for run ${run.id}`}>
                {workflowJobs.length === 0 && <div className="fc-drawer__empty">No jobs reported for this run.</div>}
                {workflowJobs.map((job) => (
                  <div key={job.id} className="fc-drawer-form">
                    <div className="fc-drawer-card__head">
                      <strong>{job.name}</strong>
                      <span className={badgeClass(job.status, job.conclusion)}>
                        <span className="fc-badge__dot" />{job.conclusion || job.status}
                      </span>
                    </div>
                    <div className="fc-drawer-card__meta">
                      {job.runner_name && <span>runner: {job.runner_name}</span>}
                      {job.steps.map((s) => (
                        <span key={s.number} className="fc-provenance-chip">{s.number}. {s.name} ({s.conclusion || s.status})</span>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        ))}
      </div>

      <div className="fc-drawer__list" aria-label="AWS & Environment Deployments">
        <h4>AWS &amp; Environment Deployments ({deployments.length})</h4>
        {deploymentsUnavailable && (
          <div className="fc-drawer__empty" role="alert">
            Can't read deployments: the GitHub App needs the Deployments (read) permission ({deploymentsUnavailable}).
            Add it in the App's settings on GitHub, then accept the new permission on the installation.
          </div>
        )}
        {!deploymentsUnavailable && deployments.length === 0 && <div className="fc-drawer__empty">No deployments found for this repository.</div>}
        {deployments.map((dep) => (
          <div key={dep.id} className="fc-drawer-card">
            <div className="fc-drawer-card__head">
              <div>
                <strong>{dep.environment}</strong>
                <span className={badgeClass(dep.state ?? 'unknown')}>
                  <span className="fc-badge__dot" />{dep.state ?? 'unknown'}
                </span>
              </div>
              {dep.target_url && (
                <WebLink className="fc-btn fc-btn--sm" href={dep.target_url}>
                  <ExternalLink size={12} aria-hidden="true" /><span>Target</span>
                </WebLink>
              )}
            </div>
            <div className="fc-drawer-card__meta">
              <span className="fc-provenance-chip">{dep.ref}</span>
              <code>{dep.sha.slice(0, 7)}</code>
              {dep.creator && <span>@{dep.creator}</span>}
              {(dep.status_description || dep.description) && <span>{dep.status_description || dep.description}</span>}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};
