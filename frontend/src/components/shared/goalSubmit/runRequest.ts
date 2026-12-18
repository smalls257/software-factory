import type { Project, SubmitRunRequest } from '../../../core/executionTypes';
import type { SandboxMode } from '../../../core/platformTypes';
import { KEEP_SANDBOX_PARAM, canKeepSandbox } from '../../../core/engineChoice';
import { issueRunLinks, type TrackerIssue } from './trackerIssues';

export interface RunFormValues {
  repo: string;
  loopRef: string;
  taskText: string;
  paramsJson: string;
  observerMode: boolean;
  sandboxMode: SandboxMode;
  engine: string;
  keepSandboxOnFailure: boolean;
}

type ParamsResult = { params: Record<string, unknown> | null } | { error: string };

function parseParams(paramsJson: string): ParamsResult {
  if (!paramsJson.trim()) return { params: null };
  try {
    return { params: JSON.parse(paramsJson) as Record<string, unknown> };
  } catch {
    return { error: 'Params must be valid JSON.' };
  }
}

type RunParams = Record<string, unknown> | null;

// Unchecked sends nothing rather than false, so a stored default is never overridden by omission.
function withKeepSandbox(params: RunParams, v: RunFormValues): RunParams {
  if (!v.keepSandboxOnFailure || !canKeepSandbox(v.sandboxMode)) return params;
  return { ...params, [KEEP_SANDBOX_PARAM]: true };
}

// Returns the request, or the reason it cannot be sent; the dialog shows the reason verbatim.
export function buildRunRequest(project: Project | null, v: RunFormValues, issue: TrackerIssue | null): SubmitRunRequest | string {
  if (!project) return 'Select a project first.';
  const repo = v.repo.trim() || (v.observerMode ? 'observer/none' : '');
  if (!repo || !v.loopRef.trim() || !v.taskText.trim()) {
    return 'Repo, exact loop@version, and task description are required.';
  }
  const parsed = parseParams(v.paramsJson);
  if ('error' in parsed) return parsed.error;
  return {
    project: project.name, task: v.taskText.trim(), repo, loop: v.loopRef.trim(),
    params: withKeepSandbox(parsed.params, v), sandbox_mode: v.sandboxMode, ...(v.engine ? { engine: v.engine } : {}), ...issueRunLinks(issue),
  };
}
