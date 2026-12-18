import React, { useEffect, useState } from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { InfoTip } from '../../components/shared/InfoTip';
import type { GatePolicy, NodeType } from '../../core/catalogTypes';
import { useFactory } from '../../state/useFactoryStore';
import { ResizableColumns } from '../layout/ResizableColumns';
import { STUDIO_LIST_RAIL_PANEL } from '../layout/panelSpecs';
import { functionRefToGitPath } from './dagFlowAdapters';
import { STARTER_ACTIONS } from '../../core/starterLibrary';
import { CatalogNodeRail } from './CatalogNodeRail';
import { ChipListInput } from './ChipListInput';
import { GATE_POLICY_LABELS, GATE_POLICY_SENTENCES, appendCsvToken, generatePythonCatalogNodeScaffold, parseCsv, toNodeDraft, type NodeSchemaDraft } from './catalogNodeDraft';

const NODE_KIND_OPTIONS = ['action', 'gate', 'evaluator'].map((kind) => ({ value: kind, label: kind }));
const GATE_POLICY_OPTIONS = (Object.keys(GATE_POLICY_LABELS) as GatePolicy[]).map((p) => ({ value: p, label: GATE_POLICY_LABELS[p], title: p }));

export const NodeCatalogView: React.FC = () => {
  const { state, actions } = useFactory();
  const [draft, setDraft] = useState<NodeSchemaDraft>(() => toNodeDraft(state.catalogNodes[0] ?? null));

  useEffect(() => {
    if (state.catalogNodes.length > 0 && draft.isNew && draft.name === STARTER_ACTIONS.checkHealthUrl) {
      setDraft(toNodeDraft(state.catalogNodes[0]));
    }
  }, [state.catalogNodes.length]);

  const scaffoldNew = () => {
    const name = `custom_node_${state.catalogNodes.length + 1}`;
    setDraft({
      name, version: 1, isNew: true, nodeType: 'action', gatePolicy: 'fail_closed',
      description: 'Custom Git-backed action node',
      functionRef: `factory.catalog_nodes.${name}.NODE_IMPL.run`,
      readsCsv: '', writesCsv: 'error',
    });
  };

  const saveSchemaToRegistry = async () => {
    const payload = {
      name: draft.name.trim(), node_type: draft.nodeType, gate_policy: draft.gatePolicy,
      description: draft.description.trim(), function_ref: draft.functionRef.trim(),
      reads: parseCsv(draft.readsCsv), writes: parseCsv(draft.writesCsv),
    };
    if (draft.isNew || !state.catalogNodes.some((n) => n.name === payload.name)) {
      const ok = await actions.createCatalogNode(payload);
      if (ok) setDraft((prev) => ({ ...prev, isNew: false }));
    } else {
      await actions.updateCatalogNode(payload.name, { ...payload, change_summary: 'Updated via Calm Studio' });
    }
  };

  const gitPath = `factory/catalog_nodes/${draft.name.trim().replace(/[^a-zA-Z0-9_-]/g, '_')}.py`;
  const displaySourcePath = draft.isNew ? gitPath : functionRefToGitPath(draft.functionRef, draft.name);

  return (
    <ResizableColumns className="studio-builder-grid" left={STUDIO_LIST_RAIL_PANEL}>
      <CatalogNodeRail nodes={state.catalogNodes} activeName={draft.name} onCreate={scaffoldNew} onSelect={(n) => setDraft(toNodeDraft(n))} />

      <div className="studio-form-pane">
        <div className="form-card">
          <div style={{ padding: '10px 12px', borderRadius: 8, background: 'var(--accent-soft)', border: '1px solid var(--accent-border)', marginBottom: 14, fontSize: 12.5 }}>
            <strong>How Tools &amp; Nodes Work:</strong> Executable code lives in Git (<span className="mono">{displaySourcePath}</span>) and runs in CI/sandboxes. Nodes declare their typed parameter schema here so Loop authors configure form fields instead of raw JSON.
          </div>

          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14, gap: 8, flexWrap: 'wrap' }}>
            <div>
              <h2 style={{ margin: 0, fontSize: 16 }}>{draft.name}@{draft.version}</h2>
              <div style={{ fontSize: 12, color: 'var(--muted)' }}>Function Ref: <span className="mono">{draft.functionRef}</span></div>
            </div>
            <div className="catalog-actions">
              <button type="button" className="btn btn-sm" title="Saves this node's typed parameter schema to the Org Registry. No code changes." onClick={() => void saveSchemaToRegistry()}>Update Schema in Registry</button>
              <button
                type="button" className="btn btn-accent btn-sm" title="Opens a Git pull request that adds the node's Python implementation."
                onClick={() => actions.studioActions?.openArtifactPrModal({ title: `Catalog Node ${draft.name}`, repo: '', path: gitPath, content: generatePythonCatalogNodeScaffold(draft) })}
              >
                Scaffold Node PR in Git
              </button>
            </div>
          </div>

          <div className="grid-3">
            <div className="field-group">
              <label className="field-label" htmlFor="cn-name">Node Name</label>
              <input
                id="cn-name" className="input mono" value={draft.name}
                onChange={(e) => {
                  const nextName = e.target.value;
                  const slug = nextName.trim().replace(/[^a-zA-Z0-9_]/g, '_') || 'custom_node';
                  setDraft({ ...draft, name: nextName, functionRef: draft.isNew ? `factory.catalog_nodes.${slug}.NODE_IMPL.run` : draft.functionRef });
                }}
              />
            </div>
            <div className="field-group">
              <label className="field-label" htmlFor="cn-kind">Kind</label>
              <ChoiceSelect id="cn-kind" label="Kind" value={draft.nodeType} options={NODE_KIND_OPTIONS} onChange={(value) => setDraft({ ...draft, nodeType: value as NodeType })} />
            </div>
            <div className="field-group">
              <label className="field-label" htmlFor="cn-policy">Gate Policy</label><InfoTip about="Gate Policy" text="What the loop does when this node cannot reach a verdict: block the run, let it continue, or ask a person." />
              <ChoiceSelect id="cn-policy" label="Gate Policy" value={draft.gatePolicy} options={GATE_POLICY_OPTIONS} onChange={(value) => setDraft({ ...draft, gatePolicy: value as GatePolicy })} />
              <div className="field-hint">{GATE_POLICY_SENTENCES[draft.gatePolicy]}</div>
            </div>
          </div>

          <div className="field-group"><label className="field-label" htmlFor="cn-desc">Description</label><textarea id="cn-desc" className="textarea" rows={2} value={draft.description} onChange={(e) => setDraft({ ...draft, description: e.target.value })} /></div>
          <div className="field-group"><label className="field-label" htmlFor="cn-fn">Git Python Function Ref</label><InfoTip about="Git Python Function Ref" text="Where this node's code lives: the module path and function name the worker loads and runs when a loop reaches the node." /><input id="cn-fn" className="input mono" value={draft.functionRef} onChange={(e) => setDraft({ ...draft, functionRef: e.target.value })} /></div>

          <div className="grid-2">
            <ChipListInput
              id="cn-reads" label="Declared inputs (state fields this node reads)" suggestions={state.stateFields.map((f) => f.name)}
              values={parseCsv(draft.readsCsv)} onChange={(v) => setDraft({ ...draft, readsCsv: v.join(', ') })}
            />
            <ChipListInput
              id="cn-writes" label="Declared outputs (state fields this node writes)" suggestions={state.stateFields.map((f) => f.name)}
              values={parseCsv(draft.writesCsv)} onChange={(v) => setDraft({ ...draft, writesCsv: v.join(', ') })}
            />
          </div>
          {state.stateFields.length > 0 && (
            <div className="field-hint catalog-field-picks">
              <span>Add a registered state field to outputs:</span>
              {state.stateFields.slice(0, 14).map((sf) => (
                <button key={sf.name} type="button" className="btn btn-sm mono" onClick={() => setDraft((prev) => ({ ...prev, writesCsv: appendCsvToken(prev.writesCsv, sf.name) }))}>
                  +{sf.name}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
    </ResizableColumns>
  );
};
