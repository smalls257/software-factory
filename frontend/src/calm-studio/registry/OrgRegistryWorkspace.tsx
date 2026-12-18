import React, { useState } from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { InfoTip } from '../../components/shared/InfoTip';
import { RegistryArtifactsTab, type RegistryArtifactTabId } from '../../components/shared/RegistryArtifactsTab';
import { RegistrySourcesTab } from '../../components/shared/RegistrySourcesTab';
import { DEFAULT_REGISTRY_NAMESPACE } from '../../state/storeRegistryActions';
import { useFactory } from '../../state/useFactoryStore';
import './registry.css';
import { ContainerImagesPanel } from './ContainerImagesPanel';
import { ConnectedMcpServerSection } from './McpServerSection';
import { declaredImageNames } from './containerImages';
import { RegistryMemoriesTab } from './RegistryMemoriesTab';

type OrgRegistryTabId = 'sources' | RegistryArtifactTabId | 'memories' | 'containers';

// While editing, the form sits above the list where the user is looking; otherwise it stays below the list.
function placeMcpForm(isMcpTab: boolean, editingName: string | null, setEditingName: (name: string | null) => void) {
  if (!isMcpTab) return { before: null, after: null };
  const form = <ConnectedMcpServerSection editingName={editingName} onEditingChange={setEditingName} />;
  return editingName ? { before: form, after: null } : { before: null, after: form };
}

const ArtifactsBridge: React.FC<{ activeTab: RegistryArtifactTabId; busy: boolean }> = ({ activeTab, busy }) => {
  const { state, actions } = useFactory();
  const hub = state.hubSurface;
  const ha = actions.hubActions;
  const noop = () => Promise.resolve(false);
  const [editingMcp, setEditingMcp] = useState<string | null>(null);
  const mcpForm = placeMcpForm(activeTab === 'mcp', editingMcp, setEditingMcp);
  return (
    <>
      {mcpForm.before}
      <RegistryArtifactsTab
        activeTab={activeTab} skills={hub?.registrySkills ?? []} prompts={hub?.registryPrompts ?? []}
        plugins={hub?.registryPlugins ?? []} mcpServers={state.mcpServers} tools={state.tools}
        lastMcpDiscovery={hub?.lastMcpDiscovery ?? null} busy={busy}
        onCreateSkill={ha?.createSkill ?? noop} onUpdateSkill={actions.harnessActions?.updateSkill}
        onDeleteSkill={ha?.deleteSkill ?? noop}
        onCreatePrompt={ha?.createPrompt ?? noop} onUpdatePrompt={actions.harnessActions?.updatePrompt}
        onDeletePrompt={ha?.deletePrompt ?? noop}
        onCreatePlugin={ha?.createPlugin ?? noop} onTogglePlugin={ha?.togglePlugin ?? noop}
        onDeletePlugin={ha?.deletePlugin ?? noop} onDiscoverMcp={ha?.discoverMcpServer ?? noop}
        onDeleteMcp={actions.deleteMcpServer} onEditMcp={setEditingMcp}
      />
      {mcpForm.after}
    </>
  );
};

type FactoryStoreState = ReturnType<typeof useFactory>['state'];

const REGISTRY_LOADING_KEYS: ReadonlyArray<keyof FactoryStoreState['loading']> = [
  'sources', 'skills', 'prompts', 'plugins', 'tools', 'mcpServers',
];

function isRegistryBusy(loading: FactoryStoreState['loading']): boolean {
  return REGISTRY_LOADING_KEYS.some((key) => Boolean(loading[key]));
}

function namespaceOptions(loops: FactoryStoreState['loops']): string[] {
  return [...new Set([DEFAULT_REGISTRY_NAMESPACE, ...loops.map((l) => l.namespace)])];
}

function buildOrgRegistryTabs(state: FactoryStoreState): ReadonlyArray<{ id: OrgRegistryTabId; label: string }> {
  const hub = state.hubSurface;
  return [
    { id: 'sources', label: `Git Sources (${hub?.sources.length ?? 0})` },
    { id: 'skills', label: `Skills (${hub?.registrySkills.length ?? 0})` },
    { id: 'prompts', label: `Prompts (${hub?.registryPrompts.length ?? 0})` },
    { id: 'mcp', label: `MCP Tools (${state.mcpServers.length})` },
    { id: 'plugins', label: `Plugins (${hub?.registryPlugins.length ?? 0})` },
    { id: 'memories', label: `Memories (${state.harness?.memories.length ?? 0})` },
    { id: 'containers', label: `Containers (${declaredImageNames(state.agentDefinitions).length} images, ${state.agentContainers.length} running)` },
  ];
}

const OrgRegistryTabContent: React.FC<{ activeTab: OrgRegistryTabId; busy: boolean; namespace: string }> = ({ activeTab, busy, namespace }) => {
  const { state, actions } = useFactory();
  const ha = actions.hubActions;
  const noop = () => Promise.resolve(false);
  if (activeTab === 'sources') {
    return (
      <RegistrySourcesTab
        sources={state.hubSurface?.sources ?? []} busy={busy}
        onCreate={ha?.createSource ?? noop} onSync={(name) => (ha?.syncSource ? ha.syncSource(name, namespace) : noop())} onDelete={ha?.deleteSource ?? noop}
      />
    );
  }
  if (activeTab === 'memories') return <RegistryMemoriesTab />;
  if (activeTab === 'containers') return <ContainerImagesPanel />;
  return <ArtifactsBridge activeTab={activeTab} busy={busy} />;
};

export const OrgRegistryWorkspace: React.FC = () => {
  const { state, actions } = useFactory();
  const [activeTab, setActiveTab] = useState<OrgRegistryTabId>('sources');
  const [namespace, setNamespace] = useState(DEFAULT_REGISTRY_NAMESPACE);
  const busy = isRegistryBusy(state.loading);
  const tabs = buildOrgRegistryTabs(state);

  return (
    <div className="container-calm">
      <div className="registry-toolbar">
        <div className="segmented-tabs" role="tablist" aria-label="Org registry sections">
          {tabs.map((t) => (
            <button key={t.id} type="button" role="tab" aria-selected={activeTab === t.id} className={`segmented-tab${activeTab === t.id ? ' active' : ''}`} onClick={() => setActiveTab(t.id)}>
              {t.label}
            </button>
          ))}
        </div>
        <div className="registry-toolbar__namespace">
          <label className="field-label" htmlFor="registry-namespace">Namespace</label><InfoTip about="Namespace" text="A label that groups registry entries such as agents, loops, skills and prompts. The default is local." />
          <ChoiceSelect id="registry-namespace" label="Namespace" value={namespace} options={namespaceOptions(state.loops).map((ns) => ({ value: ns, label: ns }))} onChange={setNamespace} />
          <button type="button" className="btn btn-sm" onClick={() => void actions.hubActions?.refreshRegistry()}>Refresh Registry</button>
        </div>
      </div>
      <OrgRegistryTabContent activeTab={activeTab} busy={busy} namespace={namespace} />
    </div>
  );
};
