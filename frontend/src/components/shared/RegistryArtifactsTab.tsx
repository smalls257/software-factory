import React, { useState } from 'react';
import { ChoiceSelect } from './ChoiceSelect';
import { Power, Trash2 } from 'lucide-react';
import type { McpServer, ToolDef } from '../../core/catalogTypes';
import { McpServersPane } from './McpServersPane';
import type {
  McpDiscoverySnapshot, RegistryPlugin, RegistryPluginKind, RegistryPrompt, RegistrySkill,
  UpsertRegistryPluginRequest, UpsertRegistryPromptRequest, UpsertRegistrySkillRequest,
} from '../../core/registrySourceTypes';

const PLUGIN_KIND_OPTIONS = ['external', 'git_bundle'].map((kind) => ({ value: kind, label: kind }));

export type RegistryArtifactTabId = 'skills' | 'prompts' | 'plugins' | 'mcp';

export interface RegistryArtifactsTabProps {
  activeTab: RegistryArtifactTabId; skills: RegistrySkill[]; prompts: RegistryPrompt[];
  plugins: RegistryPlugin[]; mcpServers: McpServer[]; tools: ToolDef[];
  lastMcpDiscovery: McpDiscoverySnapshot | null; busy: boolean;
  onCreateSkill: (body: UpsertRegistrySkillRequest) => Promise<boolean>;
  onUpdateSkill?: (name: string, body: Partial<UpsertRegistrySkillRequest>) => Promise<boolean>;
  onDeleteSkill: (name: string) => Promise<boolean>;
  onCreatePrompt: (body: UpsertRegistryPromptRequest) => Promise<boolean>;
  onUpdatePrompt?: (name: string, body: Partial<UpsertRegistryPromptRequest>) => Promise<boolean>;
  onDeletePrompt: (name: string) => Promise<boolean>;
  onCreatePlugin: (body: UpsertRegistryPluginRequest) => Promise<boolean>;
  onTogglePlugin: (name: string) => Promise<boolean>;
  onDeletePlugin: (name: string) => Promise<boolean>;
  onDiscoverMcp: (name: string) => Promise<boolean>;
  onDeleteMcp?: (name: string) => Promise<boolean>;
  onEditMcp?: (name: string) => void;
}

const ProvenanceBadges: React.FC<{ sourcePath?: string | null; sha?: string | null }> = ({ sourcePath, sha }) =>
  (!sourcePath && !sha) ? null : (
    <div className="fc-drawer-card__meta">
      {sourcePath && <code className="fc-provenance-chip">path:{sourcePath}</code>}
      {sha && <code className="fc-provenance-chip" title={sha}>sha:{sha.slice(0, 7)}</code>}
    </div>
  );

interface TextArtifactItem {
  id: string; name: string; version: number; description: string; bodyText: string;
  source_path?: string | null; source_commit_sha?: string | null;
}

const TextArtifactPane: React.FC<{
  noun: string; bodyLabel: string; items: TextArtifactItem[]; busy: boolean;
  onSave: (name: string, description: string, body: string) => Promise<boolean>;
  onUpdate?: (name: string, description: string, body: string) => Promise<boolean>;
  onDelete: (name: string) => Promise<boolean>;
}> = ({ noun, bodyLabel, items, busy, onSave, onUpdate, onDelete }) => {
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [body, setBody] = useState('');
  const [editing, setEditing] = useState<{ name: string; desc: string; body: string } | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    if (await onSave(name.trim(), description.trim(), body)) { setName(''); setDescription(''); setBody(''); }
  };

  const toggleEdit = (item: TextArtifactItem) => {
    setEditing((prev) => (prev?.name === item.name ? null : { name: item.name, desc: item.description, body: item.bodyText }));
  };

  const saveEdit = async () => {
    if (!editing || !onUpdate) return;
    if (await onUpdate(editing.name, editing.desc.trim(), editing.body)) setEditing(null);
  };

  return (
    <div className="fc-drawer__section">
      <div className="fc-drawer__list">
        {items.length === 0 && <div className="fc-drawer__empty">No registry {noun.toLowerCase()}s loaded.</div>}
        {items.map((item) => (
          <div key={item.id || item.name} className="fc-drawer-card">
            <div className="fc-drawer-card__head">
              <div><strong>{item.name}</strong> <span className="fc-provenance-chip">v{item.version}</span></div>
              <div className="fc-drawer-card__actions">
                <button type="button" className="fc-btn fc-btn--sm" disabled={busy} onClick={() => toggleEdit(item)}>Inspect / Edit</button>
                <button type="button" className="fc-btn fc-btn--sm fc-btn--danger" aria-label={`Delete ${noun.toLowerCase()} ${item.name}`} disabled={busy} onClick={() => void onDelete(item.name)}><Trash2 size={12} aria-hidden="true" /></button>
              </div>
            </div>
            {item.description && <p className="fc-drawer-card__desc">{item.description}</p>}
            {item.bodyText && editing?.name !== item.name && (
              <pre className="fc-drawer-card__desc" style={{ whiteSpace: 'pre-wrap', fontFamily: 'var(--fc-font-mono)', fontSize: 11, maxHeight: 52, overflow: 'hidden' }}>{item.bodyText}</pre>
            )}
            {editing?.name === item.name && (
              <div className="fc-drawer-form">
                <label className="fc-field"><span>Edit Description</span><input value={editing.desc} onChange={(e) => setEditing({ ...editing, desc: e.target.value })} /></label>
                <label className="fc-field"><span>Edit {bodyLabel}</span><textarea rows={4} value={editing.body} onChange={(e) => setEditing({ ...editing, body: e.target.value })} /></label>
                <div className="fc-drawer-card__actions">
                  <button type="button" className="fc-btn fc-btn--sm fc-btn--primary" disabled={busy || !onUpdate} onClick={() => void saveEdit()}>Save Changes</button>
                  <button type="button" className="fc-btn fc-btn--sm" onClick={() => setEditing(null)}>Cancel</button>
                </div>
              </div>
            )}
            <ProvenanceBadges sourcePath={item.source_path} sha={item.source_commit_sha} />
          </div>
        ))}
      </div>
      <form className="fc-drawer-form" onSubmit={(e) => void submit(e)}>
        <h4>Add {noun}</h4>
        <label className="fc-field"><span>Name</span><input value={name} onChange={(e) => setName(e.target.value)} required /></label>
        <label className="fc-field"><span>Description</span><input value={description} onChange={(e) => setDescription(e.target.value)} /></label>
        <label className="fc-field"><span>{bodyLabel}</span><textarea rows={2} value={body} onChange={(e) => setBody(e.target.value)} /></label>
        <button type="submit" className="fc-btn fc-btn--primary" disabled={busy}>Save {noun}</button>
      </form>
    </div>
  );
};

const PluginsPane: React.FC<Pick<RegistryArtifactsTabProps, 'plugins' | 'busy' | 'onCreatePlugin' | 'onTogglePlugin' | 'onDeletePlugin'>> = ({
  plugins, busy, onCreatePlugin, onTogglePlugin, onDeletePlugin,
}) => {
  const [name, setName] = useState('');
  const [kind, setKind] = useState<RegistryPluginKind>('external');
  const [sourceUrl, setSourceUrl] = useState('');
  const [description, setDescription] = useState('');

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    if (await onCreatePlugin({ name: name.trim(), kind, source_url: sourceUrl.trim() || null, description: description.trim() })) {
      setName(''); setSourceUrl(''); setDescription('');
    }
  };

  return (
    <div className="fc-drawer__section">
      <div className="fc-drawer__list">
        {plugins.length === 0 && <div className="fc-drawer__empty">No registry plugins loaded.</div>}
        {plugins.map((pl) => (
          <div key={pl.id || pl.name} className="fc-drawer-card">
            <div className="fc-drawer-card__head">
              <div><strong>{pl.name}</strong> <span className="fc-provenance-chip">{pl.kind}</span> <span className={`fc-badge ${pl.enabled ? 'fc-badge--ok' : ''}`}><span className="fc-badge__dot" />{pl.enabled ? 'enabled' : 'disabled'}</span></div>
              <div className="fc-drawer-card__actions">
                <button type="button" className="fc-btn fc-btn--sm" disabled={busy} onClick={() => void onTogglePlugin(pl.name)}><Power size={12} aria-hidden="true" /><span>{pl.enabled ? 'Disable' : 'Enable'}</span></button>
                <button type="button" className="fc-btn fc-btn--sm fc-btn--danger" aria-label={`Delete plugin ${pl.name}`} disabled={busy} onClick={() => void onDeletePlugin(pl.name)}><Trash2 size={12} aria-hidden="true" /></button>
              </div>
            </div>
            {pl.description && <p className="fc-drawer-card__desc">{pl.description}</p>}
            <ProvenanceBadges sourcePath={pl.source_path} sha={pl.source_commit_sha} />
          </div>
        ))}
      </div>
      <form className="fc-drawer-form" onSubmit={(e) => void submit(e)}>
        <h4>Add Plugin</h4>
        <div className="fc-drawer-form__grid">
          <label className="fc-field"><span>Name</span><input value={name} onChange={(e) => setName(e.target.value)} required /></label>
          <label className="fc-field"><span>Kind</span><ChoiceSelect label="Kind" value={kind} options={PLUGIN_KIND_OPTIONS} onChange={(value) => setKind(value as RegistryPluginKind)} /></label>
          <label className="fc-field fc-field--wide"><span>Source URL</span><input value={sourceUrl} onChange={(e) => setSourceUrl(e.target.value)} placeholder="https://example.com/plugin.json" /></label>
          <label className="fc-field fc-field--wide"><span>Description</span><input value={description} onChange={(e) => setDescription(e.target.value)} /></label>
        </div>
        <button type="submit" className="fc-btn fc-btn--primary" disabled={busy}>Save Plugin</button>
      </form>
    </div>
  );
};

export const RegistryArtifactsTab: React.FC<RegistryArtifactsTabProps> = (props) => {
  if (props.activeTab === 'skills') {
    return <TextArtifactPane noun="Skill" bodyLabel="Instructions" items={props.skills.map((s) => ({ ...s, bodyText: s.instructions }))} busy={props.busy} onSave={(name, description, instructions) => props.onCreateSkill({ name, description, instructions })} onUpdate={props.onUpdateSkill ? (name, description, instructions) => props.onUpdateSkill!(name, { description, instructions }) : undefined} onDelete={props.onDeleteSkill} />;
  }
  if (props.activeTab === 'prompts') {
    return <TextArtifactPane noun="Prompt" bodyLabel="Template" items={props.prompts.map((p) => ({ ...p, bodyText: p.template }))} busy={props.busy} onSave={(name, description, template) => props.onCreatePrompt({ name, description, template })} onUpdate={props.onUpdatePrompt ? (name, description, template) => props.onUpdatePrompt!(name, { description, template }) : undefined} onDelete={props.onDeletePrompt} />;
  }
  return props.activeTab === 'plugins' ? <PluginsPane {...props} /> : <McpServersPane {...props} />;
};
