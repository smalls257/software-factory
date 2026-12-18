import React from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import type { Loop } from '../../core/catalogTypes';
import type { StudioLoopDraft } from '../../core/loopDslGenerator';
import type { LoopBreadcrumbEntry, LoopViewMode } from '../../core/studioTypes';

const EXECUTION_MODE_OPTIONS = [
  { value: 'standard', label: 'Standard run', title: 'mode: standard' },
  { value: 'observer', label: 'Observe only', title: 'mode: observer' },
  { value: 'sandbox', label: 'Sandbox run', title: 'mode: sandbox' },
];

export interface StudioLoopHeaderProps {
  loops: Loop[];
  draft: StudioLoopDraft;
  viewMode: LoopViewMode;
  breadcrumbs: LoopBreadcrumbEntry[];
  isDirty?: boolean;
  validatingPin?: boolean;
  onSelectLoop: (name: string) => void;
  onCreateLoop: (isMacro: boolean) => void;
  onChangeExecutionMode: (mode: string) => void;
  onChangeViewMode: (mode: LoopViewMode) => void;
  onJumpBreadcrumb: (index: number) => void;
  onValidatePin?: () => void;
  onPublishRegistry: () => void;
  onOpenGitPr: () => void;
}

const VIEW_MODES: ReadonlyArray<{ id: LoopViewMode; label: string }> = [
  { id: 'visual', label: 'Visual' },
  { id: 'sdk', label: 'Python SDK' },
  { id: 'json', label: 'JSON' },
];

export const StudioLoopHeader: React.FC<StudioLoopHeaderProps> = ({
  loops,
  draft,
  viewMode,
  breadcrumbs,
  isDirty = false,
  validatingPin = false,
  onSelectLoop,
  onCreateLoop,
  onChangeExecutionMode,
  onChangeViewMode,
  onJumpBreadcrumb,
  onValidatePin,
  onPublishRegistry,
  onOpenGitPr,
}) => {
  const loopOptions = loops.some((l) => l.name === draft.name)
    ? loops
    : [{ id: `draft:${draft.name}`, namespace: 'local', name: draft.name, description: draft.description, is_active: true }, ...loops];

  const showBreadcrumbs = breadcrumbs.length > 0 || draft.isMacro;
  const currentCrumbLabel = draft.isMacro
    ? `${draft.name}@${draft.version} · Macro Delivery View (Click any stage to zoom into child loop)`
    : `${draft.name}@${draft.version} (Child Loop DAG)`;

  return (
    <>
      <div className="studio-toolbar" aria-label="Loop authoring controls">
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <ChoiceSelect
            className="choice-select__button--loop"
            label="Select loop"
            value={draft.name}
            options={loopOptions.map((item) => ({ value: item.name, label: item.name }))}
            onChange={onSelectLoop}
          />
          <ChoiceSelect
            className="choice-select__button--mode"
            label="Loop execution mode"
            value={draft.executionMode}
            options={EXECUTION_MODE_OPTIONS}
            onChange={onChangeExecutionMode}
          />
          <button type="button" className="btn btn-sm" onClick={() => onCreateLoop(false)}>
            + New Loop
          </button>
          <button type="button" className="btn btn-sm" onClick={() => onCreateLoop(true)}>
            + Macro Loop
          </button>
          {isDirty && <span className="pill pill--warn">Unsaved draft</span>}
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <div className="segmented-tabs" role="tablist" aria-label="Loop view mode">
            {VIEW_MODES.map((m) => (
              <button
                key={m.id}
                type="button"
                role="tab"
                aria-selected={viewMode === m.id}
                className={`segmented-tab${viewMode === m.id ? ' active' : ''}`}
                onClick={() => onChangeViewMode(m.id)}
              >
                {m.label}
              </button>
            ))}
          </div>
          {onValidatePin && (
            <button type="button" className="btn btn-sm" disabled={validatingPin} onClick={onValidatePin}>
              Validate Pin
            </button>
          )}
          {/* Both buttons save a new loop version; the pill says which, so the PR button cannot read as
              a preview that changes nothing. */}
          <span className="pill" title="Each publish adds a new immutable version.">Publishing creates v{nextPublishedVersion(loops, draft.name)}</span>
          <button type="button" className="btn btn-sm" title="Save this loop as a new version in the registry" onClick={onPublishRegistry}>
            Publish to Registry
          </button>
          <button type="button" className="btn btn-accent btn-sm" title="Save this loop as a new version, then open a pull request with its definition" onClick={onOpenGitPr}>
            Publish + Open Git PR
          </button>
        </div>
      </div>

      {showBreadcrumbs && (
        <div className="studio-breadcrumb" aria-label="Loop zoom breadcrumbs">
          <div className="crumb-chain">
            {breadcrumbs.map((crumb, idx) => (
              <React.Fragment key={`${crumb.loopName}-${idx}`}>
                <button
                  type="button"
                  className="crumb-link"
                  onClick={() => onJumpBreadcrumb(idx)}
                >
                  {crumb.loopName} ({crumb.stageTitle})
                </button>
                <span style={{ color: 'var(--muted)' }} aria-hidden="true">›</span>
              </React.Fragment>
            ))}
            <span className="crumb-current">{currentCrumbLabel}</span>
          </div>
          <span className="pill pill--org">Shared across the org · values set per project</span>
        </div>
      )}
    </>
  );
};

export function nextPublishedVersion(loops: Loop[], loopName: string): number {
  return (loops.find((l) => l.name === loopName)?.latest_version ?? 0) + 1;
}
