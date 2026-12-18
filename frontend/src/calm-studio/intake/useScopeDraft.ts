import { useEffect, useState } from 'react';
import type { Project } from '../../core/executionTypes';
import { createEmptyJiraIntakeFilter, type JiraIntakeFilter } from '../../core/studioTypes';
import { STARTER_LOOPS } from '../../core/starterLibrary';
import { readExtraSlots, readSlot } from './scopeSlots';

export interface ScopeDraft {
  defaultLoop: string;
  defaultEngine: string;
  jiraKey: string;
  stack: string;
  workflow: string;
  healthUrl: string;
  extraSlots: Record<string, string>;
  filter: JiraIntakeFilter;
}

export function draftFromProject(project: Project | null): ScopeDraft {
  return {
    defaultLoop: project?.defaultLoopRef || STARTER_LOOPS.deliverFeature,
    defaultEngine: project?.defaultEngine || '',
    jiraKey: project?.jiraProjectKey || '',
    stack: readSlot(project, 'stack'),
    workflow: readSlot(project, 'deploy_workflow'),
    healthUrl: readSlot(project, 'prod_health_url'),
    extraSlots: readExtraSlots(project),
    filter: project?.intakeFilter || createEmptyJiraIntakeFilter(),
  };
}

export function draftToConfig(draft: ScopeDraft) {
  return {
    defaultLoopRef: draft.defaultLoop || null,
    defaultEngine: draft.defaultEngine || null,
    jiraProjectKey: draft.jiraKey.trim() || null,
    slotOverrides: { ...draft.extraSlots, stack: draft.stack.trim(), deploy_workflow: draft.workflow.trim(), prod_health_url: draft.healthUrl.trim() },
    intakeFilter: draft.filter,
  };
}

export function useScopeDraft(project: Project | null) {
  const [draft, setDraft] = useState<ScopeDraft>(() => draftFromProject(project));
  useEffect(() => { if (project) setDraft(draftFromProject(project)); }, [project?.id, project?.updatedAt]);
  const patch = (next: Partial<ScopeDraft>) => setDraft((prev) => ({ ...prev, ...next }));
  return { draft, patch };
}
