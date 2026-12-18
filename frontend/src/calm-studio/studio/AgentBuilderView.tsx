import React, { useEffect, useState } from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { InfoTip } from '../../components/shared/InfoTip';
import type { AgentDefinition } from '../../core/catalogTypes';
import { useFactory } from '../../state/useFactoryStore';
import { ResizableColumns } from '../layout/ResizableColumns';
import { STUDIO_LIST_RAIL_PANEL } from '../layout/panelSpecs';
import { AgentChipRow } from './AgentChipRow';
import { GrowTextarea } from './GrowTextarea';
import { AgentListRail } from './AgentListRail';
import { AgentContextPreviewDrawer } from './AgentContextPreviewDrawer';
import { OutputContractFields, RunLimitFields, ToolsField } from './AgentRunFields';
import {
  serializeAgentDefinition,
  toAgentForm,
  validateAgentForm,
  type AgentFormDraft,
} from './agentFormSerializer';

function providerOptions(providers: Array<{ id: string; display_name: string }>) {
  if (providers.length === 0) return [{ value: '', label: '(configure in Settings)' }];
  return providers.map((p) => ({ value: p.id, label: `${p.display_name} (${p.id})` }));
}

function resolveRequestedAgentName(
  draftName: string | null | undefined,
  entityId: string | null,
  definitions: AgentDefinition[],
): string | null {
  if (draftName) return draftName;
  return entityId && definitions.some((a) => a.name === entityId) ? entityId : null;
}

function formatWorkspaceAccessLabel(form: AgentFormDraft): string {
  if (form.readonly) return 'Read-Only Observer';
  if ((form.readonlyPaths?.length ?? 0) > 0) return `Read / Write (protected: ${form.readonlyPaths!.join(', ')})`;
  return 'Read / Write Sandbox';
}

export const AgentBuilderView: React.FC = () => {
  const { state, actions } = useFactory();
  const requestedAgent = resolveRequestedAgentName(state.studioSurface?.agentDraftName, state.selection.entityId, state.agentDefinitions);
  const initialName = requestedAgent ?? state.agentDefinitions[0]?.name ?? 'coder';
  const [selectedName, setSelectedName] = useState<string>(initialName);
  const [form, setForm] = useState<AgentFormDraft>(() =>
    toAgentForm(state.agentDefinitions.find((a) => a.name === initialName) ?? state.agentDefinitions[0] ?? null, state.providers),
  );
  const [previewOpen, setPreviewOpen] = useState(false);

  useEffect(() => {
    const target = requestedAgent || selectedName;
    const found = state.agentDefinitions.find((a) => a.name === target);
    if (found) {
      setSelectedName(found.name);
      setForm(toAgentForm(found, state.providers));
    } else if (!requestedAgent && state.agentDefinitions.length > 0 && selectedName === 'coder' && form.name === 'coder') {
      const first = state.agentDefinitions[0];
      setSelectedName(first.name);
      setForm(toAgentForm(first, state.providers));
    }
  }, [state.agentDefinitions.length, state.providers.length, requestedAgent]);

  const existingAgent = state.agentDefinitions.find((a) => a.name === form.name.trim()) ?? null;
  const activeProv = state.providers.find((p) => p.id === form.providerId) ?? state.providers[0];
  const models = activeProv?.available_models.map((m) => m.id) ?? [];
  const launchableMcpNames = Array.from(new Set([
    ...state.mcpServers.filter((m) => m.command || m.url).map((m) => m.name), ...form.mcpServers,
  ]));
  const nextVersion = state.agentDefinitions.filter((a) => a.name === form.name.trim()).reduce((max, a) => Math.max(max, a.version), 0) + 1;
  const problems = validateAgentForm(form, existingAgent);
  const skillNames = Array.from(new Set([...(state.hubSurface?.registrySkills.map((s) => s.name) ?? []), ...form.skills]));

  const selectAgent = (ag: AgentDefinition) => {
    setSelectedName(ag.name);
    actions.studioActions?.setStudioSurface({ agentDraftName: ag.name });
    setForm(toAgentForm(ag, state.providers));
  };
  const createNewAgent = () => {
    const name = `custom-agent-${state.agentDefinitions.length + 1}`;
    setSelectedName(name);
    actions.studioActions?.setStudioSurface({ agentDraftName: name });
    setForm({ ...toAgentForm(null, state.providers), name, version: 1 });
  };
  const patchForm = (patch: Partial<AgentFormDraft>) => {
    if (patch.name !== undefined) setSelectedName(patch.name.trim() || selectedName);
    setForm((prev) => {
      const next = { ...prev, ...patch };
      if (patch.providerId !== undefined && patch.modelId === undefined) {
        const provModels = state.providers.find((p) => p.id === patch.providerId)?.available_models.map((m) => m.id) ?? [];
        if (provModels.length > 0 && !provModels.includes(next.modelId)) next.modelId = provModels[0];
      }
      return next;
    });
  };
  const toggleItem = (key: 'skills' | 'prompts' | 'mcpServers' | 'plugins', val: string) => {
    const list = form[key];
    setForm({ ...form, [key]: list.includes(val) ? list.filter((x) => x !== val) : [...list, val] });
  };

  return (
    <div style={{ display: 'flex', flex: 1, minHeight: 0, overflow: 'hidden' }}>
      <ResizableColumns className="studio-builder-grid" left={STUDIO_LIST_RAIL_PANEL} style={{ flex: 1 }}>
        <AgentListRail agents={state.agentDefinitions} activeName={form.name} onCreate={createNewAgent} onSelect={selectAgent} />

        <div className="studio-form-pane">
          <div className="form-card">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14, gap: 8, flexWrap: 'wrap' }}>
              <div>
                <h2 style={{ margin: 0, fontSize: 16 }}>{form.name}@{form.version} <span className="pill" title="Each publish adds a new immutable version.">Publishing creates v{nextVersion}</span></h2>
                <div style={{ fontSize: 12, color: 'var(--muted)' }}>Defined once at the Org level; attach Git-synced Skills, Prompts, MCP Tools &amp; Plugins.</div>
              </div>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <button type="button" className="btn btn-sm" onClick={() => setPreviewOpen((p) => !p)}>Preview Compiled Context</button>
                <button type="button" className="btn btn-sm" disabled={problems.length > 0} onClick={() => void actions.studioActions?.upsertAgentDefinition(serializeAgentDefinition(form, existingAgent))}>Publish to Registry</button>
                <button type="button" className="btn btn-accent btn-sm" title="Open a pull request with this agent's definition; it does not publish" disabled={problems.length > 0} onClick={() => actions.studioActions?.openArtifactPrModal({ title: `Agent ${form.name}`, repo: '', path: `agents/${form.name}.json`, content: JSON.stringify(serializeAgentDefinition(form, existingAgent), null, 2) })}>Open Git PR</button>
              </div>
            </div>

            <div className="grid-3 agent-identity-grid">
              <div className="field-group"><label className="field-label" htmlFor="ag-name">Agent Name</label><input id="ag-name" className="input mono" value={form.name} onChange={(e) => patchForm({ name: e.target.value })} /></div>
              <div className="field-group"><label className="field-label" htmlFor="ag-provider">Provider</label><InfoTip about="Provider" text="The model service this agent calls. Providers are added in Settings." /><ChoiceSelect id="ag-provider" label="Provider" title={activeProv ? `${activeProv.display_name} (${activeProv.id})` : undefined} value={form.providerId} options={providerOptions(state.providers)} onChange={(value) => patchForm({ providerId: value })} /></div>
              <div className="field-group"><label className="field-label" htmlFor="ag-model">Model Binding</label><InfoTip about="Model Binding" text="The specific model this agent uses on that provider. An agent needs one before it can be published and pinned." />{models.length > 0 ? <ChoiceSelect id="ag-model" label="Model Binding" value={form.modelId} options={models.map((m) => ({ value: m, label: m }))} onChange={(value) => patchForm({ modelId: value })} /> : <input id="ag-model" className="input mono" value={form.modelId} placeholder="Select provider model" onChange={(e) => patchForm({ modelId: e.target.value })} />}</div>
            </div>

            <div className="field-group"><label className="field-label" htmlFor="ag-desc">Description</label><textarea id="ag-desc" className="textarea" rows={2} value={form.description} onChange={(e) => patchForm({ description: e.target.value })} /></div>
            <div className="grid-3">
              <div className="field-group"><span className="field-label">Workspace Access<InfoTip about="workspace access" text="Read / Write lets the agent change files in its sandbox. Read-Only Observer lets it look but not change anything." /></span><button type="button" className="btn btn-sm" style={{ width: '100%' }} onClick={() => patchForm({ readonly: !form.readonly })}>{formatWorkspaceAccessLabel(form)}</button></div>
            </div>

            <RunLimitFields form={form} onPatch={patchForm} />
            <ToolsField form={form} onPatch={patchForm} />
            <OutputContractFields form={form} onPatch={patchForm} />

            <AgentChipRow label="Attached Skills (from Git)" available={skillNames} selected={form.skills} onToggle={(n) => toggleItem('skills', n)} />
            <AgentChipRow label="Attached Prompts (from Git)" available={state.hubSurface?.registryPrompts.map((p) => p.name) ?? []} selected={form.prompts} onToggle={(n) => toggleItem('prompts', n)} />
            <AgentChipRow label="Attached MCP Tool Servers" available={launchableMcpNames} selected={form.mcpServers} onToggle={(n) => toggleItem('mcpServers', n)} />
            <AgentChipRow label="Attached Plugins" available={state.hubSurface?.registryPlugins.map((p) => p.name) ?? []} selected={form.plugins} onToggle={(n) => toggleItem('plugins', n)} />

            {problems.length > 0 && <ul role="alert" className="field-errors">{problems.map((p) => <li key={p}>{p}</li>)}</ul>}
            <GrowTextarea id="ag-sys" label="System Prompt" value={form.systemPrompt} minRows={12} onChange={(systemPrompt) => patchForm({ systemPrompt })} />
            <GrowTextarea id="ag-tmpl" label="Task Template" value={form.taskTemplate} minRows={4} onChange={(taskTemplate) => patchForm({ taskTemplate })} />
          </div>
        </div>
      </ResizableColumns>
      {previewOpen && (
        <AgentContextPreviewDrawer
          agentRole={form.name} description={form.description} systemPrompt={form.systemPrompt}
          onClose={() => setPreviewOpen(false)}
        />
      )}
    </div>
  );
};
