import React from 'react';
import type { JiraIssueSummary } from '../../core/cicdTypes';
import type { Project } from '../../core/executionTypes';

interface Props {
  project: Project; issues: JiraIssueSummary[]; onRefresh: () => void; onRun: (key: string) => void;
}

/** Rendered only for projects with a Jira key, so the Refresh button the empty state names always exists. */
export const MatchingTicketsTable: React.FC<Props> = ({ project, issues, onRefresh, onRun }) => (
  <div className="card-list">
    <div className="intake-card-head">
      <strong>Matching Jira Work Items ({issues.length})</strong>
      <button type="button" className="btn btn-sm" onClick={onRefresh}>Refresh Tickets</button>
    </div>
    <table className="table-clean">
      <thead><tr><th>Key</th><th>Type &amp; Parent</th><th>Summary &amp; Labels</th><th>Status</th><th></th></tr></thead>
      <tbody>
        {issues.length === 0 && <tr><td colSpan={5} className="intake-empty">Save bindings and click Refresh Tickets to query matching Jira items.</td></tr>}
        {issues.map((iss) => (
          <tr key={iss.key}>
            <td><strong className="mono">{iss.key}</strong></td>
            <td>
              <span className={`pill${iss.issueType === 'Sub-task' ? ' pill--accent' : ''}`}>{iss.issueType || 'Story'}</span>
              {iss.parentKey && <div className="mono intake-sub">↳ parent {iss.parentKey}</div>}
            </td>
            <td>
              <div>{iss.summary}</div>
              {Boolean(iss.labels?.length) && <div className="intake-labels">{iss.labels!.map((l) => <span key={l} className="pill mono">{l}</span>)}</div>}
            </td>
            <td><span className="pill pill--ok">{iss.status || 'Open'}</span></td>
            <td className="intake-actions"><button type="button" className="btn btn-primary btn-sm" onClick={() => onRun(iss.key)} aria-label={`Start session for ${project.name} from ${iss.key}`}>New Session</button></td>
          </tr>
        ))}
      </tbody>
    </table>
  </div>
);
