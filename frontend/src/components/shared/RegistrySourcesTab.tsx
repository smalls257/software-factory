import React, { useState } from 'react';
import { ChoiceSelect } from './ChoiceSelect';
import { RefreshCw, Trash2 } from 'lucide-react';
import { RelativeTime } from './RelativeTime';
import type {
  ArtifactAuthMode,
  ArtifactSource,
  ArtifactSourceKind,
  UpsertArtifactSourceRequest,
} from '../../core/registrySourceTypes';

const SOURCE_KIND_OPTIONS = ['git_repo', 'external_plugin'].map((kind) => ({ value: kind, label: kind }));
const AUTH_MODE_OPTIONS = ['none', 'github_token', 'secret_ref'].map((mode) => ({ value: mode, label: mode }));

export interface RegistrySourcesTabProps {
  sources: ArtifactSource[];
  busy: boolean;
  onCreate: (body: UpsertArtifactSourceRequest) => Promise<boolean>;
  onSync: (name: string) => Promise<boolean>;
  onDelete: (name: string) => Promise<boolean>;
}

function syncBadgeClass(status?: string | null): string {
  if (status === 'ok') return 'fc-badge fc-badge--ok';
  if (status === 'error') return 'fc-badge fc-badge--err';
  return 'fc-badge';
}

export const RegistrySourcesTab: React.FC<RegistrySourcesTabProps> = ({
  sources,
  busy,
  onCreate,
  onSync,
  onDelete,
}) => {
  const [name, setName] = useState('');
  const [kind, setKind] = useState<ArtifactSourceKind>('git_repo');
  const [repoUrl, setRepoUrl] = useState('');
  const [branch, setBranch] = useState('main');
  const [pathPrefix, setPathPrefix] = useState('');
  const [authMode, setAuthMode] = useState<ArtifactAuthMode>('none');
  const [authSecretRef, setAuthSecretRef] = useState('');

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !repoUrl.trim()) return;
    const ok = await onCreate({
      name: name.trim(),
      kind,
      repo_url: repoUrl.trim(),
      branch: branch.trim() || 'main',
      path_prefix: pathPrefix.trim(),
      auth_mode: authMode,
      auth_secret_ref: authMode === 'secret_ref' ? authSecretRef.trim() || null : null,
      enabled: true,
    });
    if (ok) {
      setName('');
      setRepoUrl('');
      setPathPrefix('');
      setAuthSecretRef('');
    }
  };

  return (
    <div className="fc-drawer__section">
      <div className="fc-drawer__list">
        {sources.length === 0 && (
          <div className="fc-drawer__empty">No git or external plugin sources configured yet.</div>
        )}
        {sources.map((src) => (
          <div key={src.id || src.name} className="fc-drawer-card">
            <div className="fc-drawer-card__head">
              <div>
                <strong>{src.name}</strong>
                <span className="fc-provenance-chip">{src.kind}</span>
                <span className="fc-provenance-chip">auth:{src.auth_mode}</span>
              </div>
              <div className="fc-drawer-card__actions">
                <button
                  type="button"
                  className="fc-btn fc-btn--sm"
                  disabled={busy}
                  onClick={() => void onSync(src.name)}
                >
                  <RefreshCw size={12} aria-hidden="true" />
                  <span>Sync</span>
                </button>
                <button
                  type="button"
                  className="fc-btn fc-btn--sm fc-btn--danger"
                  aria-label={`Delete source ${src.name}`}
                  disabled={busy}
                  onClick={() => void onDelete(src.name)}
                >
                  <Trash2 size={12} aria-hidden="true" />
                </button>
              </div>
            </div>
            <div className="fc-drawer-card__meta">
              <code>{src.repo_url}</code>
              <span>branch: {src.branch}</span>
              {src.path_prefix && <span>prefix: {src.path_prefix}</span>}
            </div>
            <div className="fc-drawer-card__meta">
              <span className={syncBadgeClass(src.last_sync_status)}>
                <span className="fc-badge__dot" />
                {src.last_sync_status ?? 'never synced'}
              </span>
              {src.last_commit_sha && (
                <code className="fc-provenance-chip" title={src.last_commit_sha}>
                  sha:{src.last_commit_sha.slice(0, 7)}
                </code>
              )}
              {src.last_synced_at && <span>synced <RelativeTime iso={src.last_synced_at} /></span>}
            </div>
            {src.last_sync_error && (
              <div className="fc-form-error" role="alert">
                Sync error: {src.last_sync_error}
              </div>
            )}
          </div>
        ))}
      </div>

      <form className="fc-drawer-form" onSubmit={(e) => void handleSubmit(e)}>
        <h4>Add Source</h4>
        <div className="fc-drawer-form__grid">
          <label className="fc-field">
            <span>Name</span>
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="team-skills" required />
          </label>
          <label className="fc-field">
            <span>Kind</span>
            <ChoiceSelect label="Kind" value={kind} options={SOURCE_KIND_OPTIONS} onChange={(value) => setKind(value as ArtifactSourceKind)} />
          </label>
          <label className="fc-field fc-field--wide">
            <span>Repository / Manifest URL</span>
            <input value={repoUrl} onChange={(e) => setRepoUrl(e.target.value)} placeholder="https://github.com/org/skills.git" required />
          </label>
          <label className="fc-field">
            <span>Branch</span>
            <input value={branch} onChange={(e) => setBranch(e.target.value)} placeholder="main" />
          </label>
          <label className="fc-field">
            <span>Path Prefix</span>
            <input value={pathPrefix} onChange={(e) => setPathPrefix(e.target.value)} placeholder="optional/subdir" />
          </label>
          <label className="fc-field">
            <span>Auth Mode</span>
            <ChoiceSelect label="Auth Mode" value={authMode} options={AUTH_MODE_OPTIONS} onChange={(value) => setAuthMode(value as ArtifactAuthMode)} />
          </label>
          {authMode === 'secret_ref' && (
            <label className="fc-field">
              <span>Secret Name</span>
              <input value={authSecretRef} onChange={(e) => setAuthSecretRef(e.target.value)} placeholder="GIT_PAT" />
            </label>
          )}
        </div>
        <button type="submit" className="btn btn-primary registry-submit" disabled={busy}>
          Add Source
        </button>
      </form>
    </div>
  );
};
