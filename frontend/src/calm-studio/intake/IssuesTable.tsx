import React from 'react';
import type { JiraIssueSummary } from '../../core/cicdTypes';
import { GitHubIssueRow, JiraIssueRow } from './IssueRows';
import type { RepoIssue } from './useAllRepoIssues';

interface Props {
  ghRows: RepoIssue[]; jiraIssues: JiraIssueSummary[]; jiraKey: string; scopeLabel: string;
  onStartGitHub: (row: RepoIssue) => void; onStartJira: (key: string) => void;
}

export const IssuesTable: React.FC<Props> = ({ ghRows, jiraIssues, jiraKey, scopeLabel, onStartGitHub, onStartJira }) => (
  <table className="table-clean">
    <thead><tr><th>Tracker</th><th>Issue / Sub-task</th><th>Repository / Key</th><th>Status</th><th></th></tr></thead>
    <tbody>
      {ghRows.length + jiraIssues.length === 0 && (
        <tr><td colSpan={5} className="intake-empty">No open GitHub or Jira issues loaded for {scopeLabel}.</td></tr>
      )}
      {jiraIssues.map((iss) => <JiraIssueRow key={`jira-${iss.key}`} jiraKey={jiraKey} issue={iss} onStart={() => onStartJira(iss.key)} />)}
      {ghRows.map((row) => <GitHubIssueRow key={`gh-${row.repo}-${row.issue.number}`} repo={row.repo} issue={row.issue} onStart={() => onStartGitHub(row)} />)}
    </tbody>
  </table>
);
