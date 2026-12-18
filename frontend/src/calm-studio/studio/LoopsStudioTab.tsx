import React, { useEffect, useRef, useState } from 'react';
import type { LoopDefinition, LoopVersion } from '../../core/catalogTypes';
import { draftToLoopDefinition, generatePythonLoopDsl, loopVersionToDraft, type StudioLoopDraft } from '../../core/loopDslGenerator';
import type { LoopValidationOutcome } from '../../state/storeHarnessActions';
import { useFactory } from '../../state/useFactoryStore';
import { DagLoopCanvas } from './DagLoopCanvas';
import { MacroLifecycleView } from './MacroLifecycleView';
import { StudioLoopHeader } from './StudioLoopHeader';
import { TypedNodeInspector } from './TypedNodeInspector';
import { STARTER_LOOPS, starterLoopName } from '../../core/starterLibrary';
import { DEFAULT_LOOP_DRAFT, DEFAULT_SLOT_FALLBACK, buildFallbackChildDraft, buildNewLoopDraft } from './loopDrafts';
import { ValidationBanner, type DraftVerdict } from './ValidationBanner';

function resolveChildLoopVersion(selectedNode: StudioLoopDraft['nodes'][number] | null, cached: Record<string, LoopVersion>): LoopVersion | null {
  if (selectedNode?.kind !== 'loop') return null;
  return cached[selectedNode.ref.split('@')[0]] ?? null;
}

export const LoopsStudioTab: React.FC = () => {
  const { state, actions } = useFactory();
  const surface = state.studioSurface;
  const viewMode = surface?.loopViewMode ?? 'visual';
  const breadcrumbs = surface?.loopBreadcrumbs ?? [];
  const [cachedVersions, setCachedVersions] = useState<Record<string, LoopVersion>>({});
  const [draft, setDraft] = useState<StudioLoopDraft>(() => surface?.loopDraft ?? DEFAULT_LOOP_DRAFT);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(() => surface?.loopDraft?.nodes[0]?.id ?? null);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);
  const [verdict, setVerdict] = useState<DraftVerdict | null>(null);
  const dirtyRef = useRef<boolean>(Boolean(surface?.loopDraftDirty));
  const draftNameRef = useRef<string>(draft.name);

  const updateDraft = (next: StudioLoopDraft, dirty = true) => {
    dirtyRef.current = dirty;
    draftNameRef.current = next.name;
    setDraft(next);
    actions.studioActions?.setStudioSurface({ loopDraft: next, loopDraftDirty: dirty, dryRunPin: null, dryRunError: null });
  };

  useEffect(() => {
    const initialName = state.selection.loopName || state.loops.find((l) => l.name === starterLoopName(STARTER_LOOPS.deliverFeature))?.name || state.loops[0]?.name;
    if (initialName && !state.selectedLoopVersion) void actions.refreshLoopDetail(initialName);
  }, [state.loops, state.selection.loopName, state.selectedLoopVersion, actions]);

  useEffect(() => {
    const lv = state.selectedLoopVersion;
    if (!lv) return;
    setCachedVersions((prev) => ({ ...prev, [lv.name]: lv }));
    const isSameDirty = (dirtyRef.current || surface?.loopDraftDirty) && (draftNameRef.current === lv.name || surface?.loopDraft?.name === lv.name);
    if (isSameDirty) return;
    const next = loopVersionToDraft(state.loops.find((l) => l.name === lv.name) ?? null, lv);
    dirtyRef.current = false;
    draftNameRef.current = next.name;
    setDraft(next);
    actions.studioActions?.setStudioSurface({ loopDraft: next, loopDraftDirty: false });
    setSelectedNodeId(next.nodes[0]?.id ?? null);
    setSelectedEdgeId(null);
  }, [state.selectedLoopVersion, state.loops]);

  const selectLoopByName = (name: string, resetCrumbs = true) => {
    dirtyRef.current = false;
    draftNameRef.current = name;
    actions.studioActions?.setStudioSurface({ ...(resetCrumbs ? { loopBreadcrumbs: [] } : {}), loopDraftDirty: false, dryRunPin: null, dryRunError: null });
    actions.updateSelection({ loopName: name, loopVersion: null });
    void actions.refreshLoopDetail(name);
  };

  const drillIntoChild = (childRef: string, stageTitle: string) => {
    const childName = childRef.split('@')[0];
    const nextCrumbs = [...breadcrumbs, { loopName: draft.name, loopVersion: draft.version, stageTitle }];
    const nextDraft = cachedVersions[childName]
      ? loopVersionToDraft(state.loops.find((l) => l.name === childName) ?? null, cachedVersions[childName])
      : buildFallbackChildDraft(childRef, state.catalogNodes[0]);
    dirtyRef.current = false;
    draftNameRef.current = nextDraft.name;
    setDraft(nextDraft);
    setSelectedNodeId(nextDraft.nodes[0]?.id ?? null);
    actions.studioActions?.setStudioSurface({ loopBreadcrumbs: nextCrumbs, loopDraft: nextDraft, loopDraftDirty: false, dryRunPin: null, dryRunError: null });
    actions.updateSelection({ loopName: childName, loopVersion: null });
    void actions.refreshLoopDetail(childName);
  };

  const createDraftLoop = (isMacro: boolean) => {
    const created = buildNewLoopDraft(isMacro, state.loops.length + 1, state.agentDefinitions.find((a) => a.is_active));
    dirtyRef.current = true;
    draftNameRef.current = created.name;
    actions.studioActions?.setStudioSurface({ loopBreadcrumbs: [], loopDraft: created, loopDraftDirty: true, dryRunPin: null, dryRunError: null });
    setDraft(created);
    setSelectedNodeId(created.nodes[0]?.id ?? null);
    setSelectedEdgeId(null);
  };

  const definition = draftToLoopDefinition(draft);
  const definitionKey = JSON.stringify(definition);
  // The verdict is bound to the exact definition it judged, so any edit hides it.
  const visibleOutcome = verdict?.definitionKey === definitionKey ? verdict.outcome : null;
  const reportOutcome = (outcome: LoopValidationOutcome) => setVerdict({ definitionKey, outcome });

  const validateDraft = async () => reportOutcome(await actions.harnessActions!.validateLoopDefinition(definition));

  const publishDraft = async (): Promise<LoopDefinition | null> => {
    if (draft.synthesized && state.loops.some((l) => l.name === draft.name)) {
      reportOutcome({ ok: false, error: `${draft.name} is a synthesized placeholder graph, not the real loop; rename it before publishing` });
      return null;
    }
    const published = await actions.publishLoop(definition);
    if (published) actions.studioActions?.setStudioSurface({ loopDraftDirty: false });
    return published ? definition : null;
  };

  const publishAndOpenGitPr = async () => {
    const published = await publishDraft();
    if (published) actions.studioActions?.openArtifactPrModal({ title: `Loop ${draft.name}`, repo: '', path: `loops/${draft.name}.json`, content: JSON.stringify(published, null, 2) });
  };

  const activeProject = state.projects.find((p) => p.id === state.selection.projectId) ?? state.projects[0] ?? null;
  const slotOverrides = activeProject?.slotOverrides;
  const selectedNode = draft.nodes.find((n) => n.id === selectedNodeId) ?? null;
  const selectedEdge = draft.edges.find((e) => e.id === selectedEdgeId) ?? null;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0 }}>
      <StudioLoopHeader
        loops={state.loops} draft={draft} viewMode={viewMode} breadcrumbs={breadcrumbs}
        isDirty={Boolean(surface?.loopDraftDirty)} validatingPin={Boolean(state.loading.pins)}
        onSelectLoop={(n) => selectLoopByName(n, true)} onCreateLoop={createDraftLoop}
        onChangeExecutionMode={(executionMode) => updateDraft({ ...draft, executionMode })}
        onChangeViewMode={(loopViewMode) => actions.studioActions?.setStudioSurface({ loopViewMode })}
        onJumpBreadcrumb={(idx) => { const t = breadcrumbs[idx]; if (t) { actions.studioActions?.setStudioSurface({ loopBreadcrumbs: breadcrumbs.slice(0, idx) }); selectLoopByName(t.loopName, false); } }}
        onValidatePin={() => void validateDraft()}
        onPublishRegistry={() => void publishDraft()}
        onOpenGitPr={() => void publishAndOpenGitPr()}
      />
      {visibleOutcome && <ValidationBanner outcome={visibleOutcome} onDismiss={() => setVerdict(null)} />}
      {viewMode === 'sdk' ? (
        <div className="code-panel"><pre className="code-pre">{generatePythonLoopDsl(draft)}</pre></div>
      ) : viewMode === 'json' ? (
        <div className="code-panel"><pre className="code-pre">{JSON.stringify(definition, null, 2)}</pre></div>
      ) : draft.isMacro ? (
        <MacroLifecycleView draft={draft} availableLoops={state.loops} knownLoopVersions={cachedVersions} onUpdateDraft={(next) => updateDraft(next)} onDrillIntoChild={drillIntoChild} />
      ) : (
        <DagLoopCanvas
          draft={draft} loops={state.loops} agents={state.agentDefinitions} catalogNodes={state.catalogNodes}
          knownLoopVersions={cachedVersions} selectedNodeId={selectedNodeId} selectedEdgeId={selectedEdgeId}
          onSelectNode={setSelectedNodeId} onSelectEdge={setSelectedEdgeId} onUpdateDraft={(next) => updateDraft(next)}
          inspector={(
            <TypedNodeInspector
              draft={draft} selectedNode={selectedNode} selectedEdge={selectedEdge}
              catalogNodes={state.catalogNodes} agentDefinitions={state.agentDefinitions}
              tools={state.tools} stateFields={state.stateFields}
              childLoopVersion={resolveChildLoopVersion(selectedNode, cachedVersions)}
              projectSlotKeys={Object.keys(slotOverrides ?? DEFAULT_SLOT_FALLBACK)}
              onPatchNode={(id, patch) => updateDraft({ ...draft, nodes: draft.nodes.map((n) => (n.id === id ? { ...n, ...patch } : n)) })}
              onRemoveNode={(id) => { updateDraft({ ...draft, nodes: draft.nodes.filter((n) => n.id !== id), edges: draft.edges.filter((e) => e.source !== id && e.target !== id) }); setSelectedNodeId(null); }}
              onPatchEdge={(id, patch) => updateDraft({ ...draft, edges: draft.edges.map((e) => (e.id === id ? { ...e, ...patch } : e)) })}
              onRemoveEdge={(id) => { updateDraft({ ...draft, edges: draft.edges.filter((e) => e.id !== id) }); setSelectedEdgeId(null); }}
              onPatchLoopMeta={(patch) => updateDraft({ ...draft, ...patch })}
              onOpenChildLoop={(ref) => drillIntoChild(ref, ref)}
            />
          )}
        />
      )}
    </div>
  );
};
