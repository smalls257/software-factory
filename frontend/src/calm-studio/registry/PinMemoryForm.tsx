import React, { useState } from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { InfoTip } from '../../components/shared/InfoTip';
import type { CreateMemoryInput } from '../../core/harnessTypes';
import type { Project } from '../../core/executionTypes';

export const MEMORY_TYPES = ['lesson', 'pattern', 'decision', 'fact', 'preference'] as const;
const MEMORY_SCOPES = ['org', 'project', 'repo'] as const;
const MEMORY_TYPE_OPTIONS = MEMORY_TYPES.map((t) => ({ value: t, label: t }));
const MEMORY_SCOPE_OPTIONS = MEMORY_SCOPES.map((s) => ({ value: s, label: s }));
const ORG_SCOPE_ID = 'global';
const DEFAULT_PIN_CONFIDENCE = 0.9;

// Org memories apply everywhere, so the id is fixed; only project/repo scopes need the user to pick one.
function scopeIdFor(scope: string, project: Project | null): string {
  if (scope === 'org') return ORG_SCOPE_ID;
  if (scope === 'project') return project?.id ?? 'default';
  return project?.repos[0]?.repo ?? 'owner/repo';
}

interface PinMemoryFormProps {
  project: Project | null; busy: boolean;
  onPin: (body: CreateMemoryInput) => Promise<boolean> | undefined;
}

export const PinMemoryForm: React.FC<PinMemoryFormProps> = ({ project, busy, onPin }) => {
  const [content, setContent] = useState('');
  const [type, setType] = useState<string>('lesson');
  const [scope, setScope] = useState<string>('org');
  const [scopeId, setScopeId] = useState(ORG_SCOPE_ID);
  const [confidence, setConfidence] = useState(DEFAULT_PIN_CONFIDENCE);

  const changeScope = (next: string) => { setScope(next); setScopeId(scopeIdFor(next, project)); };
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!content.trim() || !scopeId.trim()) return;
    const ok = await onPin({ content: content.trim(), memory_type: type, scope, scope_id: scopeId.trim(), confidence });
    if (ok) setContent('');
  };

  return (
    <form className="calm-card" onSubmit={(e) => void submit(e)}>
      <h3 className="registry-card-title">+ Pin Memory<InfoTip about="pinning a memory" text="A memory is a saved lesson, fact or decision that agents can be given as context in later runs. Pinning adds one by hand." /></h3>
      <div className="field-group">
        <label className="field-label" htmlFor="mem-pin-content">Memory Content</label>
        <textarea id="mem-pin-content" className="textarea" rows={2} value={content} onChange={(e) => setContent(e.target.value)} placeholder="Always run Semgrep rule packs before opening a PR." required />
      </div>
      <div className="registry-pin-grid">
        <div><label className="field-label" htmlFor="mem-pin-type">Type</label><ChoiceSelect id="mem-pin-type" label="Type" value={type} options={MEMORY_TYPE_OPTIONS} onChange={setType} /></div>
        <div><label className="field-label" htmlFor="mem-pin-scope">Scope</label><InfoTip about="Scope" text="Who the memory applies to: the whole organization, one project, or one repository. Agents working within that scope can be given it as context." /><ChoiceSelect id="mem-pin-scope" label="Scope" value={scope} options={MEMORY_SCOPE_OPTIONS} onChange={changeScope} /></div>
        {scope !== 'org' && <div><label className="field-label" htmlFor="mem-pin-sid">{scope === 'repo' ? 'Repository' : 'Project'}</label><input id="mem-pin-sid" className="input mono" value={scopeId} onChange={(e) => setScopeId(e.target.value)} required /></div>}
        <div>
          <label className="field-label" htmlFor="mem-pin-conf">Confidence: {confidence.toFixed(2)}</label>
          <input id="mem-pin-conf" type="range" min={0} max={1} step={0.05} value={confidence} onChange={(e) => setConfidence(Number(e.target.value))} aria-describedby="mem-pin-conf-hint" />
          <div id="mem-pin-conf-hint" className="registry-hint">0 = unsure, 1 = certain. Higher-confidence memories are preferred.</div>
        </div>
        <button type="submit" className="btn btn-primary" disabled={busy}>+ Pin Memory</button>
      </div>
    </form>
  );
};
