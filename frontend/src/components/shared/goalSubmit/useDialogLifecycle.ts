import { useEffect, useRef } from 'react';
import type { Project } from '../../../core/executionTypes';
import type { SandboxMode } from '../../../core/platformTypes';
import { useFactory } from '../../../state/useFactoryStore';
import type { ReplayPreset } from './useFormValues';
import { resolveTargetProject } from './projectDefaults';

interface LifecycleHandlers {
  setProjectId: (id: string) => void;
  setSandboxMode: (mode: SandboxMode) => void;
  resetForProject: (project: Project | null) => void;
  applyPreset: (preset: ReplayPreset) => void;
  clearLocalError: () => void;
}

export function useEscapeToClose(): void {
  const { state, actions } = useFactory();
  useEffect(() => {
    if (!state.goalModalOpen) return;
    const onKeyDown = (e: KeyboardEvent) => { if (e.key === 'Escape') actions.setGoalModalOpen(false); };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [state.goalModalOpen, actions]);
}

// Re-seeds the form each time the dialog opens, or when a replay preset arrives while open.
export function useResetOnOpen(h: LifecycleHandlers): void {
  const { state, actions } = useFactory();
  const wasOpenRef = useRef(false);
  useEffect(() => {
    if (!state.goalModalOpen) { wasOpenRef.current = false; return; }
    const preset = state.studioSurface?.replayPreset;
    if (wasOpenRef.current && !preset) return;
    wasOpenRef.current = true;
    h.clearLocalError();
    h.setSandboxMode(state.sandboxMode ?? 'Docker');
    const target = resolveTargetProject(state.projects, preset?.project, state.selection.projectId);
    if (target) h.setProjectId(target.id);
    h.resetForProject(target);
    if (preset) { h.applyPreset(preset); actions.studioActions?.setStudioSurface({ replayPreset: null }); }
  }, [state.goalModalOpen, state.studioSurface?.replayPreset, state.sandboxMode, state.projects, state.selection.projectId, state.selection.loopName, state.selection.loopVersion, state.loops]);
}
