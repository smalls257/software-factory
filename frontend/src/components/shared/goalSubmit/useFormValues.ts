import { useState } from 'react';
import type { Project } from '../../../core/executionTypes';
import type { SandboxMode } from '../../../core/platformTypes';
import type { useFactory } from '../../../state/useFactoryStore';
import { defaultEngineFor, type EngineSettings } from '../../../core/engineChoice';
import { defaultParamsJsonForProject } from './projectDefaults';

export type ReplayPreset = NonNullable<NonNullable<ReturnType<typeof useFactory>['state']['studioSurface']>['replayPreset']>;

export function useFormValues(project: Project | null, loopDefault: (p: Project | null) => string, sandboxDefault: SandboxMode, engineSettings: EngineSettings | null) {
  const [repo, setRepo] = useState(project?.repos[0]?.repo ?? '');
  const [loopRef, setLoopRef] = useState(loopDefault(project));
  const [taskText, setTaskText] = useState('');
  const [paramsJson, setParamsJson] = useState(() => defaultParamsJsonForProject(project));
  const [observerMode, setObserverMode] = useState(false);
  const [sandboxMode, setSandboxMode] = useState<SandboxMode>(sandboxDefault);
  const [keepSandboxOnFailure, setKeepSandboxOnFailure] = useState(false);
  // Only a hand-picked engine is stored; otherwise the default is derived, so a sandbox-mode change re-applies it.
  const [pickedEngine, setPickedEngine] = useState<string | null>(null);
  const engine = pickedEngine ?? defaultEngineFor(project?.defaultEngine, engineSettings, sandboxMode);

  const applyProjectDefaults = (next: Project | null) => {
    setRepo(next?.repos[0]?.repo ?? '');
    setLoopRef(loopDefault(next));
    setParamsJson(defaultParamsJsonForProject(next));
    setPickedEngine(null);
    setKeepSandboxOnFailure(false);
  };

  const applyPreset = (preset: ReplayPreset) => {
    if (preset.repo !== undefined) setRepo(preset.repo);
    if (preset.loopRef !== undefined) setLoopRef(preset.loopRef);
    if (preset.taskText !== undefined) setTaskText(preset.taskText);
    if (preset.paramsJson !== undefined) setParamsJson(preset.paramsJson);
    if (preset.repo === 'observer/none') setObserverMode(true);
  };

  return {
    values: { repo, loopRef, taskText, paramsJson, observerMode, sandboxMode, engine, keepSandboxOnFailure },
    setters: { setRepo, setLoopRef, setTaskText, setParamsJson, setObserverMode, setSandboxMode, setEngine: setPickedEngine, setKeepSandboxOnFailure },
    applyProjectDefaults, applyPreset,
  };
}
