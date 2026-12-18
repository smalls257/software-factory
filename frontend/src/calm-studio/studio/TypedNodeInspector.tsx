import React, { useState } from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { FieldHeading, InfoTip } from '../../components/shared/InfoTip';
import type { AgentDefinition, CatalogNode, LoopVersion, StateFieldDef, ToolDef } from '../../core/catalogTypes';
import type { StudioDagEdgeDraft, StudioDagNodeDraft, StudioEdgeConditionKind, StudioLoopDraft } from '../../core/loopDslGenerator';
import { deriveTypedParamSpecs, functionRefToGitPath, type TypedParamSpec } from './dagFlowAdapters';
import { STARTER_ACTIONS } from '../../core/starterLibrary';

const BOOLEAN_OPTIONS = [{ value: 'true', label: 'true' }, { value: 'false', label: 'false' }];
const EDGE_CONDITION_OPTIONS = [
  { value: 'on_success', label: 'On Success (error is null)' },
  { value: 'on_error', label: 'On Error (error is not null)' },
  { value: 'field_eq', label: 'Field Equals' },
  { value: 'field_neq', label: 'Field Not Equals' },
  { value: 'always', label: 'Always' },
];

export interface TypedNodeInspectorProps {
  draft: StudioLoopDraft;
  selectedNode: StudioDagNodeDraft | null;
  selectedEdge: StudioDagEdgeDraft | null;
  catalogNodes: CatalogNode[];
  agentDefinitions: AgentDefinition[];
  tools: ToolDef[];
  stateFields: StateFieldDef[];
  childLoopVersion: LoopVersion | null;
  projectSlotKeys: string[];
  onPatchNode: (nodeId: string, patch: Partial<StudioDagNodeDraft>) => void;
  onRemoveNode: (nodeId: string) => void;
  onPatchEdge: (edgeId: string, patch: Partial<StudioDagEdgeDraft>) => void;
  onRemoveEdge: (edgeId: string) => void;
  onPatchLoopMeta: (patch: Partial<StudioLoopDraft>) => void;
  onOpenChildLoop: (loopRef: string) => void;
}

const ParamFieldCard: React.FC<{
  spec: TypedParamSpec;
  value: unknown;
  slotSuggestion: string;
  onChange: (val: unknown) => void;
}> = ({ spec, value, slotSuggestion, onChange }) => {
  const current = value !== undefined ? value : spec.defaultValue;
  return (
    <div className="param-card">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
        <label className="field-label" style={{ margin: 0 }} htmlFor={`param-${spec.key}`}>{spec.key}</label>
        {spec.supportsSlot ? (
          <button type="button" className="crumb-link param-slot-button" title={`Fills in the project's "${slotSuggestion}" setting (written as \${${slotSuggestion}})`} onClick={() => onChange(`\${${slotSuggestion}}`)}>
            Use the project value
          </button>
        ) : (
          <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)' }}>{spec.type}</span>
        )}
      </div>
      {spec.type === 'select' && spec.choices ? (
        <ChoiceSelect id={`param-${spec.key}`} label={spec.key} value={String(current ?? '')} options={spec.choices.map((c) => ({ value: c, label: c }))} onChange={onChange} />
      ) : spec.type === 'boolean' ? (
        <ChoiceSelect id={`param-${spec.key}`} label={spec.key} value={String(Boolean(current))} options={BOOLEAN_OPTIONS} onChange={(value) => onChange(value === 'true')} />
      ) : (
        <input
          id={`param-${spec.key}`}
          className="input mono"
          type={spec.type === 'number' && !String(current).startsWith('${') ? 'number' : 'text'}
          value={String(current ?? '')}
          onChange={(e) => onChange(spec.type === 'number' && e.target.value !== '' && !e.target.value.startsWith('${') ? Number(e.target.value) : e.target.value)}
        />
      )}
      {spec.description && <div style={{ fontSize: 11, color: 'var(--muted)', marginTop: 4 }}>{spec.description}</div>}
    </div>
  );
};

const EdgeInspectorPane: React.FC<{
  edge: StudioDagEdgeDraft;
  stateFields: StateFieldDef[];
  onPatch: (patch: Partial<StudioDagEdgeDraft>) => void;
  onRemove: () => void;
}> = ({ edge, stateFields, onPatch, onRemove }) => (
  <aside className="studio-inspector" aria-label="Edge condition inspector">
    <h3 style={{ margin: '0 0 12px', fontSize: 13.5 }}>Edge: {edge.source} → {edge.target}</h3>
    <div className="field-group">
      <label className="field-label" htmlFor="edge-cond-select">Condition Type</label><InfoTip about="Condition Type" text="Decides when this arrow is followed after the previous step runs. On Success follows it when the step reported no error; the field options compare a state field to a value." />
      <ChoiceSelect
        id="edge-cond-select"
        label="Condition Type"
        value={edge.conditionKind}
        options={EDGE_CONDITION_OPTIONS}
        onChange={(value) => onPatch({ conditionKind: value as StudioEdgeConditionKind })}
      />
    </div>
    {(edge.conditionKind === 'field_eq' || edge.conditionKind === 'field_neq') && (
      <>
        <div className="field-group">
          <label className="field-label" htmlFor="edge-field-inp">State Field</label>
          <input
            id="edge-field-inp" list="studio-state-fields" className="input mono"
            value={edge.field} placeholder="pr_classification" onChange={(e) => onPatch({ field: e.target.value })}
          />
          <datalist id="studio-state-fields">
            {stateFields.map((sf) => (
              <option key={sf.name} value={sf.name}>{sf.field_type} — {sf.description}</option>
            ))}
          </datalist>
        </div>
        <div className="field-group">
          <label className="field-label" htmlFor="edge-val-inp">Expected Value</label>
          <input id="edge-val-inp" className="input mono" value={edge.value} placeholder={STARTER_ACTIONS.mergePullRequest} onChange={(e) => onPatch({ value: e.target.value })} />
        </div>
      </>
    )}
    <button type="button" className="btn btn-danger btn-sm" onClick={onRemove}>Delete Edge</button>
  </aside>
);

export const TypedNodeInspector: React.FC<TypedNodeInspectorProps> = (props) => {
  const {
    draft, selectedNode, selectedEdge, catalogNodes, agentDefinitions, tools,
    stateFields, childLoopVersion, projectSlotKeys, onPatchNode, onRemoveNode,
    onPatchEdge, onRemoveEdge, onPatchLoopMeta, onOpenChildLoop,
  } = props;
  const [newParamKey, setNewParamKey] = useState('');

  if (selectedEdge) {
    return (
      <EdgeInspectorPane
        edge={selectedEdge}
        stateFields={stateFields}
        onPatch={(patch) => onPatchEdge(selectedEdge.id, patch)}
        onRemove={() => onRemoveEdge(selectedEdge.id)}
      />
    );
  }

  if (!selectedNode) {
    return (
      <aside className="studio-inspector" aria-label="Loop settings inspector">
        <h3 style={{ margin: '0 0 12px', fontSize: 13.5 }}>Loop Settings</h3>
        <div className="field-group">
          <label className="field-label" htmlFor="loop-desc-inp">Description</label>
          <input id="loop-desc-inp" className="input" value={draft.description} onChange={(e) => onPatchLoopMeta({ description: e.target.value })} />
        </div>
        <div className="field-group">
          <label className="field-label" htmlFor="loop-cycles-inp">Max Cycles</label><InfoTip about="Max Cycles" text="The most times this loop may repeat before it stops. One cycle is one pass through the loop." />
          <input id="loop-cycles-inp" className="input" type="number" min={1} value={draft.maxCycles} onChange={(e) => onPatchLoopMeta({ maxCycles: Math.max(1, Number(e.target.value) || 1) })} />
        </div>
        <div className="field-group">
          <label className="field-label" htmlFor="loop-outputs-inp">Declared Outputs (comma-separated)</label><InfoTip about="declared outputs" text="The state fields this loop hands back when it finishes, so whatever started it can read them." />
          <input id="loop-outputs-inp" className="input mono" value={draft.outputs.join(', ')} onChange={(e) => onPatchLoopMeta({ outputs: e.target.value.split(',').map((x) => x.trim()).filter(Boolean) })} />
        </div>
      </aside>
    );
  }

  const baseName = selectedNode.ref.split('@')[0];
  const catNode = catalogNodes.find((c) => c.name === baseName);
  const gitPath = functionRefToGitPath(catNode?.function_ref, baseName);
  const specs = deriveTypedParamSpecs(selectedNode, catalogNodes, agentDefinitions, tools, stateFields, childLoopVersion);
  const setParam = (key: string, val: unknown) => onPatchNode(selectedNode.id, { params: { ...selectedNode.params, [key]: val } });

  return (
    <aside className="studio-inspector" aria-label="Typed node parameter inspector">
      <h3 style={{ margin: '0 0 6px', fontSize: 13.5 }}>Node: {selectedNode.id}</h3>
      {selectedNode.kind !== 'loop' && selectedNode.kind !== 'agent' && (
        <div style={{ fontSize: 11.5, color: 'var(--muted)', marginBottom: 10 }}>
          Code in Git: <span className="mono">{gitPath}</span>
        </div>
      )}
      {selectedNode.kind === 'loop' && (
        <button type="button" className="btn btn-accent btn-sm" style={{ width: '100%', marginBottom: 12 }} onClick={() => onOpenChildLoop(selectedNode.ref)}>
          Open Child Loop ({selectedNode.ref}) →
        </button>
      )}
      <div className="field-group">
        <label className="field-label" htmlFor="node-ref-inp">Pinned Ref</label><InfoTip about="Pinned Ref" text="The exact version of this node, written name@version. A published loop always runs that version, so later edits to the node do not change it." />
        <input id="node-ref-inp" className="input mono" value={selectedNode.ref} onChange={(e) => onPatchNode(selectedNode.id, { ref: e.target.value })} />
      </div>

      <FieldHeading label="Typed Parameters" tip="The settings this step reads when it runs. Use the project value to fill one from the project's own setting instead of a fixed value." />
      {specs.length === 0 && <p style={{ fontSize: 12, color: 'var(--muted)', margin: '0 0 10px' }}>Reads runtime workspace state directly.</p>}
      {specs.map((spec) => (
        <ParamFieldCard
          key={spec.key} spec={spec} value={selectedNode.params[spec.key]}
          slotSuggestion={projectSlotKeys.includes(spec.key) ? spec.key : (projectSlotKeys[0] ?? spec.key)}
          onChange={(val) => setParam(spec.key, val)}
        />
      ))}

      <div className="param-add-row">
        <input className="input mono" placeholder="Add parameter key…" value={newParamKey} onChange={(e) => setNewParamKey(e.target.value)} />
        <button type="button" className="btn btn-sm param-bind-button" onClick={() => { const k = newParamKey.trim(); if (k) { setParam(k, ''); setNewParamKey(''); } }}>+ Bind</button>
      </div>
      <button type="button" className="btn btn-danger btn-sm" onClick={() => onRemoveNode(selectedNode.id)}>Remove Node</button>
    </aside>
  );
};
