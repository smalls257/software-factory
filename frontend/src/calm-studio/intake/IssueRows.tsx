import React from 'react';
import type { JiraIssueSummary } from '../../core/cicdTypes';
import type { GitHubIssue } from '../../core/registrySourceTypes';
import { WebLink } from '../../components/shared/WebLink';

export const GitHubIssueRow: React.FC<{ repo: string; issue: GitHubIssue; onStart: () => void }> = ({ repo, issue, onStart }) => (
  <tr>
    <td><span className="pill">GitHub</span></td>
    <td>
      <WebLink href={issue.html_url} className="intake-issue-link"><strong>#{issue.number}</strong> · {issue.title}</WebLink>
    </td>
    <td className="mono">{repo}</td>
    <td><span className="pill pill--ok">{issue.state}</span></td>
    <td className="intake-actions"><button type="button" className="btn btn-primary btn-sm" aria-label={`Start session for ${repo}#${issue.number}`} onClick={onStart}>New Session</button></td>
  </tr>
);

export const JiraIssueRow: React.FC<{ jiraKey: string; issue: JiraIssueSummary; onStart: () => void }> = ({ jiraKey, issue, onStart }) => (
  <tr>
    <td><span className="pill">Jira</span> <span className={`pill${issue.issueType === 'Sub-task' ? ' pill--accent' : ''}`}>{issue.issueType || 'Story'}</span></td>
    <td><strong className="mono">{issue.key}</strong>{issue.parentKey && <span className="mono intake-sub">(↳ {issue.parentKey})</span>} · {issue.summary}</td>
    <td className="mono">{jiraKey}</td>
    <td><span className="pill">{issue.status || 'Open'}</span></td>
    <td className="intake-actions"><button type="button" className="btn btn-primary btn-sm" aria-label={`Start session for ${issue.key}`} onClick={onStart}>New Session</button></td>
  </tr>
);
