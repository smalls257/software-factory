import { useState } from 'react';
import { engineChoiceOptions } from '../../../core/engineChoice';
import { useFactory } from '../../../state/useFactoryStore';
import { buildLoopOptions, defaultLoopForProject, resolveTargetProject } from './projectDefaults';
import { buildRunRequest } from './runRequest';
import { useEscapeToClose, useResetOnOpen } from './useDialogLifecycle';
import { useFormValues } from './useFormValues';
import { useIssueSelection } from './useIssueSelection';
import { useTrackerIssueRefresh } from './useTrackerIssueRefresh';

export function useGoalSubmitForm() {
  const { state, actions } = useFactory();
  const initialProject = resolveTargetProject(state.projects, undefined, state.selection.projectId);
  const [projectId, setProjectId] = useState(initialProject?.id ?? '');
  const project = state.projects.find((p) => p.id === projectId) ?? initialProject;
  const sel = state.selection;
  const loopDefault = (p: typeof project) => defaultLoopForProject(p, sel.loopName, state.loops);

  const form = useFormValues(project, loopDefault, state.sandboxMode ?? 'Docker', state.harness?.platformSettings ?? null);
  const issue = useIssueSelection(state.hubSurface, form.values.repo, project, form.setters.setTaskText);
  const error = useSubmitError();
  const resetForProject = (next: typeof project) => { form.applyProjectDefaults(next); issue.clearIssue(); };

  useEscapeToClose();
  useResetOnOpen({
    setProjectId, setSandboxMode: form.setters.setSandboxMode, resetForProject,
    applyPreset: form.applyPreset, clearLocalError: () => error.setLocalError(null),
  });
  const repoChoices = listRepoChoices(project, state.hubSurface);
  useTrackerIssueRefresh(state.goalModalOpen, form.values.repo, repoChoices, project);

  const submit = async (): Promise<void> => {
    error.setLocalError(null);
    const request = buildRunRequest(project, form.values, issue.selectedIssue);
    if (typeof request === 'string') return error.setLocalError(request);
    error.markSubmitted();
    const resp = await actions.submitRun(request);
    if (resp) { form.setters.setTaskText(''); issue.clearIssue(); actions.setGoalModalOpen(false); }
  };

  return {
    open: state.goalModalOpen, close: () => actions.setGoalModalOpen(false), submit, shownError: error.shownError,
    projects: state.projects, project, repoChoices, issues: issue.issues,
    selectedIssue: issue.selectedIssue, selectIssue: issue.selectIssue,
    loopOptions: buildLoopOptions(state.loops, project?.defaultLoopRef),
    engineOptions: engineChoiceOptions(state.harness?.platformSettings),
    values: form.values,
    setters: { ...form.setters, changeProject: (id: string) => {
      setProjectId(id);
      resetForProject(state.projects.find((p) => p.id === id) ?? null);
    } },
  };
}

function listRepoChoices(
  project: ReturnType<typeof useGoalSubmitForm>['project'],
  hub: ReturnType<typeof useFactory>['state']['hubSurface'],
): string[] {
  return Array.from(new Set([
    ...(project?.repos.map((r) => r.repo) ?? []), ...(hub?.githubRepos.map((r) => r.full_name) ?? []),
  ]));
}

// The server's refusal reason (e.g. why a loop could not be pinned) is only this dialog's to show
// once it has submitted; an earlier, unrelated /api/runs failure must not greet a fresh dialog.
function useSubmitError() {
  const { state } = useFactory();
  const [localError, setLocalError] = useState<string | null>(null);
  const [hasSubmitted, setHasSubmitted] = useState(false);
  const shownError = localError ?? (hasSubmitted ? state.errors.runs?.detail ?? null : null);
  return { shownError, setLocalError, markSubmitted: () => setHasSubmitted(true) };
}
