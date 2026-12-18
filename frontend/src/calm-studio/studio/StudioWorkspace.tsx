import React, { useEffect, useState } from 'react';
import type { StudioSubTabId } from '../../core/studioTypes';
import { useFactory } from '../../state/useFactoryStore';
import { AgentBuilderView } from './AgentBuilderView';
import { ArtifactPrModal } from './ArtifactPrModal';
import { LoopsStudioTab } from './LoopsStudioTab';
import { NodeCatalogView } from './NodeCatalogView';
import { ResizableDrawer } from '../layout/ResizableDrawer';
import { groupByName } from './versionGroups';
import './studio.css';
import { StateFieldsDrawer } from './StateFieldsDrawer';

const STUDIO_SUB_TABS: ReadonlyArray<{ id: StudioSubTabId; label: string }> = [
  { id: 'loops', label: 'Loops (Macro & Child)' },
  { id: 'agents', label: 'Agents' },
  { id: 'nodes', label: 'Tools & Action Nodes (Git)' },
];

export const StudioWorkspace: React.FC = () => {
  const { state, actions } = useFactory();
  const activeTab = state.studioSurface?.studioTab ?? 'loops';
  const agentCount = groupByName(state.agentDefinitions).length;
  const [stateFieldsOpen, setStateFieldsOpen] = useState(false);

  useEffect(() => {
    if (state.selection.entityKind === 'agent') {
      actions.studioActions?.setStudioSurface({
        studioTab: 'agents',
        ...(state.selection.entityId ? { agentDraftName: state.selection.entityId } : {}),
      });
      actions.updateSelection({ entityKind: null });
    }
  }, [state.selection.entityKind, state.selection.entityId, actions]);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0 }}>
      <div className="studio-toolbar" style={{ borderBottom: '1px solid var(--border)' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
          <div className="segmented-tabs" role="tablist" aria-label="Studio catalog sections">
            {STUDIO_SUB_TABS.map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={activeTab === tab.id}
                className={`segmented-tab${activeTab === tab.id ? ' active' : ''}`}
                onClick={() => actions.studioActions?.setStudioSurface({ studioTab: tab.id })}
              >
                {tab.label}
              </button>
            ))}
          </div>
          <span className="studio-static-note" title="Everything here is shared by all projects in the org.">Shared org catalog</span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <span style={{ fontSize: 12, color: 'var(--muted)' }}>
            {state.loops.length} Loops · {agentCount} Agents · {state.catalogNodes.length} Git Nodes
          </span>
          <button
            type="button"
            className="btn btn-sm"
            aria-expanded={stateFieldsOpen}
            onClick={() => setStateFieldsOpen((prev) => !prev)}
          >
            State Fields ({state.stateFields.length})
          </button>
        </div>
      </div>

      <div style={{ display: 'flex', flex: 1, minHeight: 0, overflow: 'hidden', position: 'relative' }}>
        <div style={{ display: 'flex', flexDirection: 'column', flex: 1, minWidth: 0, minHeight: 0 }}>
          {activeTab === 'loops' && <LoopsStudioTab />}
          {activeTab === 'agents' && <AgentBuilderView />}
          {activeTab === 'nodes' && <NodeCatalogView />}
        </div>
        {/* Overlays the inspector instead of taking width: beside the palette and inspector it left
            the canvas a sliver. */}
        {stateFieldsOpen && (
          <div className="studio-overlay-drawer">
            <ResizableDrawer storageKey="calm.panel.state-fields" label="Resize state fields panel">
              <StateFieldsDrawer onClose={() => setStateFieldsOpen(false)} />
            </ResizableDrawer>
          </div>
        )}
      </div>
      <ArtifactPrModal />
    </div>
  );
};
