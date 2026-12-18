import React from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { ALL_REPOS } from './issueScope';

interface Props {
  total: number; allRepos: boolean; activeRepo: string; repoChoices: string[]; projectRepoCount: number; jiraKey: string | null;
  onScopeChange: (value: string) => void; onCompose: () => void; onReload: () => void; onReloadJira: () => void;
}

function repoScopeOptions(repoChoices: string[], projectRepoCount: number) {
  const allReposOption = projectRepoCount > 1 ? [{ value: ALL_REPOS, label: `All repos (${projectRepoCount})` }] : [];
  return [...allReposOption, ...repoChoices.map((r) => ({ value: r, label: r }))];
}

export const IssuesToolbar: React.FC<Props> = ({ total, allRepos, activeRepo, repoChoices, projectRepoCount, jiraKey, onScopeChange, onCompose, onReload, onReloadJira }) => (
  <div className="intake-card-head intake-card-head--wrap">
    <div className="intake-project-pick">
      <strong>All Tracker Issues ({total})</strong>
      {repoChoices.length > 0 && (
        <ChoiceSelect
          className="mono" label="Issues repository" value={allRepos ? ALL_REPOS : activeRepo}
          options={repoScopeOptions(repoChoices, projectRepoCount)} onChange={onScopeChange}
        />
      )}
    </div>
    <div className="intake-toolbar">
      <button type="button" className="btn btn-sm" disabled={allRepos || !activeRepo} title={allRepos ? 'Pick one repo to open an issue' : undefined} onClick={onCompose}>+ New Issue</button>
      <button type="button" className="btn btn-sm" disabled={!allRepos && !activeRepo} onClick={onReload}>Refresh GitHub</button>
      {jiraKey && <button type="button" className="btn btn-sm" onClick={onReloadJira}>Refresh Jira ({jiraKey})</button>}
    </div>
  </div>
);
