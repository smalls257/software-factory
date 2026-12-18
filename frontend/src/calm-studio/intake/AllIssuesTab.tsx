import React, { useState } from 'react';
import './intake.css';
import { IssuesTable } from './IssuesTable';
import { IssuesToolbar } from './IssuesToolbar';
import { useIssuesWorkspace } from './useIssuesWorkspace';

const ComposeIssueCard: React.FC<{
  repo: string;
  onCancel: () => void;
  onCreate: (title: string, body: string) => Promise<boolean>;
}> = ({ repo, onCancel, onCreate }) => {
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim()) return;
    if (await onCreate(title.trim(), body.trim())) {
      setTitle('');
      setBody('');
    }
  };

  return (
    <form className="calm-card" style={{ marginBottom: 14 }} onSubmit={(e) => void submit(e)}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
        <strong>Open GitHub Issue on <span className="mono">{repo}</span></strong>
        <button type="button" className="btn btn-sm" onClick={onCancel}>Cancel</button>
      </div>
      <div className="field-group"><label className="field-label" htmlFor="gh-iss-title">Issue Title</label><input id="gh-iss-title" className="input" value={title} onChange={(e) => setTitle(e.target.value)} required /></div>
      <div className="field-group"><label className="field-label" htmlFor="gh-iss-body">Description</label><textarea id="gh-iss-body" className="textarea" rows={2} value={body} onChange={(e) => setBody(e.target.value)} /></div>
      <button type="submit" className="btn btn-primary btn-sm">Create Issue</button>
    </form>
  );
};

export const AllIssuesTab: React.FC = () => {
  const w = useIssuesWorkspace();
  const [composeOpen, setComposeOpen] = useState(false);

  return (
    <div>
      {composeOpen && w.canCompose && (
        <ComposeIssueCard repo={w.activeRepo} onCancel={() => setComposeOpen(false)}
          onCreate={async (title, body) => {
            const ok = await w.createIssue(title, body);
            if (ok) setComposeOpen(false);
            return ok;
          }} />
      )}
      <div className="card-list">
        <IssuesToolbar total={w.ghRows.length + w.jiraIssues.length} allRepos={w.allRepos} activeRepo={w.activeRepo} repoChoices={w.repoChoices}
          projectRepoCount={w.projectRepos.length} jiraKey={w.jiraKey || null}
          onScopeChange={w.changeScope} onCompose={() => setComposeOpen((v) => !v)} onReload={w.reload} onReloadJira={w.reloadJira} />
        {w.failures.length > 0 && (
          <div className="intake-warning" role="alert">Could not load issues for: {w.failures.map((f) => `${f.repo} (${f.error})`).join('; ')}</div>
        )}
        <IssuesTable ghRows={w.ghRows} jiraIssues={w.jiraIssues} jiraKey={w.jiraKey} scopeLabel={w.scopeLabel}
          onStartGitHub={w.startGitHub} onStartJira={w.startJira} />
      </div>
    </div>
  );
};
