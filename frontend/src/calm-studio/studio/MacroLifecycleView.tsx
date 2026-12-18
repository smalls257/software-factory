import React, { useState } from 'react';
import { newestRefsOnly } from '../../core/newestRefs';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { InfoTip } from '../../components/shared/InfoTip';
import type { Loop, LoopVersion } from '../../core/catalogTypes';
import { latestLoopRef, resolveLoopExecutionMode, type StudioLoopDraft, type StudioPhaseDraft } from '../../core/loopDslGenerator';
import { STARTER_LOOPS } from '../../core/starterLibrary';
import { ResizableColumns } from '../layout/ResizableColumns';
import { STUDIO_INSPECTOR_PANEL, STUDIO_PALETTE_PANEL } from '../layout/panelSpecs';

export interface MacroLifecycleViewProps {
  draft: StudioLoopDraft;
  availableLoops: Loop[];
  knownLoopVersions?: Record<string, LoopVersion>;
  onUpdateDraft: (next: StudioLoopDraft) => void;
  onDrillIntoChild: (childLoopRef: string, stageTitle: string) => void;
}

const VALID_PHASE_GATES = ['always_done', 'all_tasks_completed', 'no_critical_issues', 'deploy_healthy', 'pull_request_merged'] as const;

const GATE_LABELS: Record<(typeof VALID_PHASE_GATES)[number], string> = {
  always_done: 'Always passes', all_tasks_completed: 'All tasks done', no_critical_issues: 'No critical issues',
  deploy_healthy: 'Deploy is healthy', pull_request_merged: 'Pull request merged',
};

const GATE_OPTIONS = VALID_PHASE_GATES.map((g) => ({ value: g, label: GATE_LABELS[g], title: g }));

// Older loops may still name a stage as the failure route. The runner refuses it, so it can only be cleared.
function failureRouteOptions(onFailure: string) {
  const stopRun = { value: '', label: 'Stop the run' };
  return onFailure ? [stopRun, { value: onFailure, label: `${onFailure} (not supported)` }] : [stopRun];
}

function resolveChildMode(childRef: string, versions?: Record<string, LoopVersion>): string {
  const name = childRef.split('@')[0];
  const cached = versions?.[name];
  if (cached) return resolveLoopExecutionMode(cached);
  return name.includes('observer') || name.includes('discovery') || name.includes('cicd') ? 'observer' : 'standard';
}

const StageInspector: React.FC<{
  stage: StudioPhaseDraft; allPhases: StudioPhaseDraft[]; childOptions: string[];
  onPatchStage: (patch: Partial<StudioPhaseDraft>) => void; onRemoveStage: () => void; onZoomIn: () => void;
}> = ({ stage, allPhases, childOptions, onPatchStage, onRemoveStage, onZoomIn }) => (
  <aside className="studio-inspector" aria-label="Lifecycle stage inspector">
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
      <h3 style={{ margin: 0, fontSize: 13.5 }}>Stage: {stage.name}</h3>
      <button type="button" className="btn btn-accent btn-sm" onClick={onZoomIn}>Open stage →</button>
    </div>
    <div className="field-group">
      <label className="field-label" htmlFor="macro-stage-name">Stage Name</label>
      <input id="macro-stage-name" className="input" value={stage.name} onChange={(e) => onPatchStage({ name: e.target.value })} />
    </div>
    <div className="grid-2">
      <div className="field-group">
        <label className="field-label" htmlFor="macro-stage-type">Phase Type</label>
        <input id="macro-stage-type" className="input mono" value={stage.type} onChange={(e) => onPatchStage({ type: e.target.value })} />
      </div>
      <div className="field-group">
        <label className="field-label" htmlFor="macro-stage-env">Environment</label>
        <input id="macro-stage-env" className="input mono" value={stage.environment} placeholder="production" onChange={(e) => onPatchStage({ environment: e.target.value })} />
      </div>
    </div>
    <div className="field-group">
      <label className="field-label" htmlFor="macro-stage-child">Default Child Loop (lifecycle_ref)</label>
      <ChoiceSelect id="macro-stage-child" label="Default Child Loop (lifecycle_ref)" value={stage.childLoopRef} options={childOptions.map((ref) => ({ value: ref, label: ref }))} onChange={(value) => onPatchStage({ childLoopRef: value })} />
    </div>
    <div className="field-group">
      <label className="field-label" htmlFor="macro-stage-slot">Project value name</label><InfoTip about="Project value name" text="The name of the project setting that picks this stage's loop. A project can set its own value to swap in a different child loop." />
      <input id="macro-stage-slot" className="input mono" value={stage.slotName} onChange={(e) => onPatchStage({ slotName: e.target.value.replace(/[^a-zA-Z0-9_]/g, '') })} />
    </div>
    <div className="stack-fields">
      <div className="field-group">
        <label className="field-label" htmlFor="macro-stage-gate">Exit Gate</label><InfoTip about="Exit Gate" text="The check between this stage and the next. When the loop is pinned it currently only confirms the stage finished without an error." />
        <ChoiceSelect id="macro-stage-gate" label="Exit Gate" value={stage.gateType} options={GATE_OPTIONS} onChange={(value) => onPatchStage({ gateType: value })} />
      </div>
      <div className="field-group">
        <label className="field-label" htmlFor="macro-stage-fail">On Failure Route</label><InfoTip about="On Failure Route" text="What happens when this stage fails. Stopping the run is the only supported choice today." />
        <ChoiceSelect id="macro-stage-fail" label="On Failure Route" value={stage.onFailure} options={failureRouteOptions(stage.onFailure)} onChange={(value) => onPatchStage({ onFailure: value })} />
      </div>
    </div>
    {allPhases.length > 1 && <button type="button" className="btn btn-danger btn-sm" onClick={onRemoveStage}>Remove Stage</button>}
  </aside>
);

const StageCard: React.FC<{
  stage: StudioPhaseDraft; selected: boolean; childMode: string; showArrow: boolean;
  onSelect: () => void; onOpenChild: () => void;
}> = ({ stage, selected, childMode, showArrow, onSelect, onOpenChild }) => (
  <div className="macro-stage-wrap">
    <div className={`macro-stage-card${selected ? ' selected' : ''}`} onClick={onSelect}>
      <div className="macro-stage-head">
        <span className="macro-stage-title" title={stage.name}>{stage.name}</span>
        <span className={`pill${childMode === 'observer' ? ' pill--accent' : ''}`}>{childMode}</span>
      </div>
      <div className="macro-child-box">
        <span title={`Per-project override name: \${${stage.slotName}}`} style={{ fontSize: 10.5, color: 'var(--muted)', textTransform: 'uppercase', fontWeight: 600 }}>
          Child Loop
        </span>
        <span className="mono macro-child-ref" title={stage.childLoopRef}>{stage.childLoopRef}</span>
      </div>
      <div className="macro-meta-row">
        <span title={stage.gateType}>Gate: <strong>{GATE_LABELS[stage.gateType as keyof typeof GATE_LABELS] ?? stage.gateType}</strong></span>
        <span>On failure: <strong>{stage.onFailure || 'stop'}</strong></span>
      </div>
      <button type="button" className="btn btn-sm" style={{ width: '100%' }} onClick={(e) => { e.stopPropagation(); onOpenChild(); }}>
        Open Child Loop →
      </button>
    </div>
    {showArrow && <span className="macro-arrow" aria-hidden="true">→</span>}
  </div>
);

export const MacroLifecycleView: React.FC<MacroLifecycleViewProps> = ({
  draft, availableLoops, knownLoopVersions, onUpdateDraft, onDrillIntoChild,
}) => {
  const [selectedId, setSelectedId] = useState<string>(draft.phases[0]?.id ?? '');
  const activeStage = draft.phases.find((p) => p.id === selectedId) ?? draft.phases[0] ?? null;
  const otherLoops = availableLoops.filter((l) => l.name !== draft.name);
  const childLoopRefs = newestRefsOnly([
    ...draft.phases.map((p) => p.childLoopRef),
    ...otherLoops.map(latestLoopRef).filter((ref): ref is string => ref !== null),
  ]);

  const addStage = () => {
    const idx = draft.phases.length + 1;
    const id = `stage_${idx}`;
    const next: StudioPhaseDraft = {
      id, name: `${idx}. Post-Check`, type: 'observe', environment: '',
      slotName: `${id}_loop`, childLoopRef: childLoopRefs[0] ?? STARTER_LOOPS.watchHealth,
      gateType: 'deploy_healthy', onFailure: '',
    };
    onUpdateDraft({ ...draft, phases: [...draft.phases, next] });
    setSelectedId(id);
  };

  return (
    <ResizableColumns className="studio-body" left={STUDIO_PALETTE_PANEL} right={STUDIO_INSPECTOR_PANEL}>
      <aside className="studio-palette" aria-label="Lifecycle composition">
        <div className="palette-section">
          <div className="palette-heading">Lifecycle Composition<InfoTip about="lifecycle composition" text="Builds a delivery loop out of stages, each of which runs another loop. A gate between stages decides whether the run moves on." /></div>
          <p style={{ fontSize: 12, color: 'var(--muted)', margin: '0 0 10px' }}>
            Compose end-to-end delivery loops from reusable child loops parameterized per project (each project can swap in its own values).
          </p>
          <button type="button" className="btn btn-sm" style={{ width: '100%' }} onClick={addStage}>+ Add Stage</button>
        </div>
        <div className="palette-section">
          <div className="palette-heading">Available Child Loops</div>
          {otherLoops.map((l) => {
            const ref = latestLoopRef(l);
            return (
              <button key={l.name} type="button" className="palette-chip" disabled={!ref} title={ref ? undefined : 'No published version yet'} onClick={() => ref && onDrillIntoChild(ref, l.name)}>
                <span className="palette-chip-label" title={ref ?? l.name}>{ref ?? l.name}</span>
                <span className="pill">{ref ? resolveChildMode(ref, knownLoopVersions) : 'unpublished'}</span>
              </button>
            );
          })}
        </div>
      </aside>

      <div className="macro-canvas">
        <div style={{ marginBottom: 18, display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap', flex: 1 }}>
            <strong style={{ fontSize: 15 }}>{draft.name}@{draft.version}</strong>
            <input
              className="input"
              aria-label="Loop description"
              style={{ flex: 1, minWidth: 260, maxWidth: 520 }}
              value={draft.description}
              onChange={(e) => onUpdateDraft({ ...draft, description: e.target.value })}
            />
          </div>
          <span className="pill">Max cycles: {draft.maxCycles} · A failed stage stops the run</span>
        </div>
        <div className="macro-ribbon">
          {draft.phases.map((st, idx) => (
            <StageCard
              key={st.id} stage={st} selected={activeStage?.id === st.id}
              childMode={resolveChildMode(st.childLoopRef, knownLoopVersions)}
              showArrow={idx < draft.phases.length - 1}
              onSelect={() => setSelectedId(st.id)}
              onOpenChild={() => onDrillIntoChild(st.childLoopRef, st.name)}
            />
          ))}
        </div>
      </div>

      {activeStage ? (
        <StageInspector
          stage={activeStage} allPhases={draft.phases} childOptions={childLoopRefs}
          onPatchStage={(patch) => onUpdateDraft({ ...draft, phases: draft.phases.map((p) => (p.id === activeStage.id ? { ...p, ...patch } : p)) })}
          onRemoveStage={() => { const next = draft.phases.filter((p) => p.id !== activeStage.id); onUpdateDraft({ ...draft, phases: next }); setSelectedId(next[0]?.id ?? ''); }}
          onZoomIn={() => onDrillIntoChild(activeStage.childLoopRef, activeStage.name)}
        />
      ) : (
        <aside className="studio-inspector" />
      )}
    </ResizableColumns>
  );
};
