import React, { useEffect, useState } from 'react';
import { useFactory } from '../../state/useFactoryStore';

function extractRepoFullName(repoUrlOrSlug: string): string {
  const trimmed = repoUrlOrSlug.trim().replace(/\.git$/, '');
  const ghMatch = /github\.com[:/]([^/]+\/[^/]+)$/i.exec(trimmed);
  if (ghMatch) return ghMatch[1];
  return trimmed;
}

export const ArtifactPrModal: React.FC = () => {
  const { state, actions } = useFactory();
  const modal = state.studioSurface?.artifactPrModal ?? null;
  const [repo, setRepo] = useState('');
  const [commitMessage, setCommitMessage] = useState('');
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!modal) return;
    if ( state.hubSurface?.githubRepos.length === 0 && !state.loading.github ) {
      void actions.hubActions?.refreshGitHubRepos();
    }
    const defaultRepo =
      modal.repo ||
      extractRepoFullName(state.hubSurface?.sources[0]?.repo_url ?? '') ||
      state.projects[0]?.repos[0]?.repo ||
      '';
    setRepo(defaultRepo);
    setCommitMessage(`Publish ${modal.path} via Calm Studio`);
  }, [modal]);

  if (!modal) return null;

  const close = () => actions.studioActions?.openArtifactPrModal(null);

  const handleConfirm = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!repo.trim()) return;
    setSubmitting(true);
    try {
      await actions.studioActions?.createArtifactPr(repo.trim(), {
        path: modal.path,
        content: modal.content,
        commitMessage: commitMessage.trim() || undefined,
        prTitle: `${modal.title} (${modal.path})`,
      });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Publish and Open Git PR">
      <form className="modal-card" onSubmit={handleConfirm}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>Publish &amp; Open Git PR — {modal.title}</h2>
          <button type="button" className="drawer-close" aria-label="Close Git PR modal" onClick={close}>
            ×
          </button>
        </div>

        <div className="grid-2">
          <div className="field-group">
            <label className="field-label" htmlFor="artifact-pr-repo">Target GitHub Repository (owner/repo)</label>
            <input
              id="artifact-pr-repo"
              list="artifact-pr-repos"
              className="input mono"
              value={repo}
              onChange={(e) => setRepo(e.target.value)}
              placeholder="org/agent-assets"
              required
            />
            <datalist id="artifact-pr-repos">
              {Array.from(new Set([
                ...(state.hubSurface?.sources.map((s) => extractRepoFullName(s.repo_url)) ?? []),
                ...state.projects.flatMap((p) => p.repos.map((r) => r.repo)),
                ...(state.hubSurface?.githubRepos.map((r) => r.full_name) ?? []),
              ])).filter((r) => r.includes('/') && !r.startsWith('http')).map((slug) => (
                <option key={slug} value={slug} />
              ))}
            </datalist>
          </div>
          <div className="field-group">
            <label className="field-label" htmlFor="artifact-pr-path">Allowlisted Repository Path</label>
            <input id="artifact-pr-path" className="input mono" value={modal.path} readOnly />
          </div>
        </div>

        <div className="field-group">
          <label className="field-label" htmlFor="artifact-pr-msg">Commit Message</label>
          <input
            id="artifact-pr-msg"
            className="input"
            value={commitMessage}
            onChange={(e) => setCommitMessage(e.target.value)}
          />
        </div>

        <div className="field-group">
          <label className="field-label">Generated File Preview</label>
          <pre className="code-pre" style={{ maxHeight: 260 }}>{modal.content}</pre>
        </div>

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <button type="button" className="btn" onClick={close}>Cancel</button>
          <button type="submit" className="btn btn-accent" disabled={submitting || !repo.trim()}>
            {submitting ? 'Opening PR…' : 'Commit & Open PR'}
          </button>
        </div>
      </form>
    </div>
  );
};
