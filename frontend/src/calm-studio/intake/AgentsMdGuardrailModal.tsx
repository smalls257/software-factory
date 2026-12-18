import React, { useEffect, useMemo, useState } from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { useFactory } from '../../state/useFactoryStore';
import { WebLink } from '../../components/shared/WebLink';

export interface AgentsMdGuardrailModalProps {
  repo: string;
  onClose: () => void;
}

function deriveDirectoryChoices(rawPaths: string[]): string[] {
  const dirs = new Set<string>(['']);
  for (const raw of rawPaths) {
    const trimmed = raw.trim().replace(/^\/+|\/+$/g, '');
    if (!trimmed || /^AGENTS\.md$/i.test(trimmed)) continue;
    if (/\/AGENTS\.md$/i.test(trimmed)) {
      dirs.add(trimmed.replace(/\/AGENTS\.md$/i, ''));
      continue;
    }
    const parts = trimmed.split('/');
    const leaf = parts[parts.length - 1] ?? '';
    if (!leaf.includes('.')) {
      dirs.add(trimmed);
    } else if (parts.length > 1) {
      dirs.add(parts.slice(0, -1).join('/'));
    }
  }
  return Array.from(dirs).sort((a, b) => a.localeCompare(b));
}

function formatAgentsPath(dir: string): string {
  const clean = dir.trim().replace(/^\/+|\/+$/g, '').replace(/(?:^|\/)AGENTS\.md$/i, '');
  return clean ? `${clean}/AGENTS.md` : 'AGENTS.md';
}

export const AgentsMdGuardrailModal: React.FC<AgentsMdGuardrailModalProps> = ({ repo, onClose }) => {
  const { state, actions } = useFactory();
  const [selectedDir, setSelectedDir] = useState('');
  const [customDir, setCustomDir] = useState('');
  const [content, setContent] = useState('');
  const [sha, setSha] = useState<string | null>(null);
  const [openedPrUrl, setOpenedPrUrl] = useState<string | null>(null);

  const treePaths = state.harness?.repoTreePaths ?? [];
  const dirChoices = useMemo(() => deriveDirectoryChoices(treePaths), [treePaths]);
  const busy = Boolean(state.loading.github);

  const fetchGuardrail = async (targetDir: string) => {
    setOpenedPrUrl(null);
    const clean = targetDir.trim().replace(/^\/+|\/+$/g, '').replace(/(?:^|\/)AGENTS\.md$/i, '');
    const doc = await actions.harnessActions?.loadAgentsMd(repo, clean || undefined);
    if (doc) {
      setContent(doc.content);
      setSha(doc.sha);
    } else if (state.harness?.agentsMdDoc?.repo === repo) {
      setContent(state.harness.agentsMdDoc.content);
      setSha(state.harness.agentsMdDoc.sha);
    } else {
      setContent('');
      setSha(null);
    }
  };

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  useEffect(() => {
    void actions.harnessActions?.loadRepoTree(repo);
    void fetchGuardrail('');
  }, [repo]);

  const handleSelectDir = (dir: string) => {
    setSelectedDir(dir);
    setCustomDir(dir);
    void fetchGuardrail(dir);
  };

  const handleLoadCustomDir = () => {
    const clean = customDir.trim().replace(/^\/+|\/+$/g, '').replace(/(?:^|\/)AGENTS\.md$/i, '');
    setSelectedDir(clean);
    void fetchGuardrail(clean);
  };

  const handleOpenPr = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!content.trim()) return;
    const url = await actions.harnessActions?.openAgentsMdPr(
      repo,
      content,
      sha,
      selectedDir || undefined,
    );
    if (url) setOpenedPrUrl(url);
  };

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label={`AGENTS.md Guardrail Studio for ${repo}`}>
      <form className="modal-card" onSubmit={(e) => void handleOpenPr(e)}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 16 }}>AGENTS.md Guardrail Studio</h2>
            <div className="mono" style={{ fontSize: 12, color: 'var(--muted)' }}>
              {repo} · {formatAgentsPath(selectedDir)} {sha ? `(sha:${sha.slice(0, 7)})` : '(new file)'}
            </div>
          </div>
          <button type="button" className="drawer-close" aria-label="Close AGENTS.md studio" onClick={onClose}>×</button>
        </div>

        <div className="grid-2">
          <div className="field-group">
            <label className="field-label" htmlFor="ag-dir-select">Repository Directory</label>
            <ChoiceSelect
              id="ag-dir-select"
              className="mono"
              label="Repository Directory"
              value={dirChoices.includes(selectedDir) ? selectedDir : ''}
              options={dirChoices.map((dir) => ({ value: dir, label: dir ? `${dir}/AGENTS.md` : 'AGENTS.md (root)' }))}
              onChange={handleSelectDir}
            />
          </div>
          <div className="field-group">
            <label className="field-label" htmlFor="ag-dir-custom">Subdirectory Path</label>
            <div style={{ display: 'flex', gap: 6 }}>
              <input
                id="ag-dir-custom"
                className="input mono"
                value={customDir}
                onChange={(e) => setCustomDir(e.target.value)}
                placeholder="e.g. services/payments"
              />
              <button type="button" className="btn btn-sm" disabled={busy} onClick={handleLoadCustomDir}>
                Load
              </button>
            </div>
          </div>
        </div>

        <div className="field-group">
          <label className="field-label" htmlFor="ag-md-editor">Markdown Guardrail Rules</label>
          <textarea
            id="ag-md-editor"
            className="textarea"
            rows={11}
            value={content}
            onChange={(e) => setContent(e.target.value)}
            placeholder="# Local Operating Rules&#10;- Enforce domain invariants and layer boundaries."
          />
        </div>

        {openedPrUrl && (
          <div className="calm-card" style={{ marginBottom: 12, padding: '8px 12px', background: 'var(--ok-soft)' }}>
            Opened Guardrail PR:{' '}
            <WebLink href={openedPrUrl} className="mono">
              {openedPrUrl}
            </WebLink>
          </div>
        )}

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={busy || !content.trim()}>
            Open AGENTS.md PR
          </button>
        </div>
      </form>
    </div>
  );
};
