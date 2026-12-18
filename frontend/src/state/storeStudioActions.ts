import type { Dispatch } from 'react';
import { contextApi } from '../api/contextApi';
import { githubApi } from '../api/githubApi';
import { orchestratorApi } from '../api/orchestratorApi';
import type { AgentDefinition, PinRecord } from '../core/catalogTypes';
import type { JiraIssueSummary } from '../core/cicdTypes';
import type { Project } from '../core/executionTypes';
import type { StudioLoopDraft } from '../core/loopDslGenerator';
import type {
  CalmTheme, CreateArtifactPrRequest, CreateArtifactPrResponse, FilteredJiraIssuesResponse,
  LoopBreadcrumbEntry, LoopViewMode, RunJiraIssueRequest, RunJiraIssueResponse,
  StudioSubTabId, UpdateProjectConfigRequest,
} from '../core/studioTypes';
import { toast, tracked } from './storeActions';
import type { StoreAction } from './storeReducer';

export interface ArtifactPrModalDraft { title: string; repo: string; path: string; content: string; }
export interface StudioReplayPreset { project?: string; repo?: string; loopRef?: string; taskText?: string; paramsJson?: string; }

export interface StudioSurfaceState {
  theme: CalmTheme;
  assistantOpen: boolean;
  assistantTab: 'chat' | 'terminal';
  studioTab: StudioSubTabId;
  loopViewMode: LoopViewMode;
  loopBreadcrumbs: LoopBreadcrumbEntry[];
  filteredJiraIssues: JiraIssueSummary[];
  artifactPrModal: ArtifactPrModalDraft | null;
  loopDraft?: StudioLoopDraft | null;
  loopDraftDirty?: boolean;
  agentDraftName?: string | null;
  replayPreset?: StudioReplayPreset | null;
  dryRunPin?: PinRecord | null;
  dryRunError?: string | null;
  comparePin?: PinRecord | null;
}

const THEME_STORAGE_KEY = 'calm-studio-theme';

function readStoredTheme(): CalmTheme {
  try {
    if (typeof window !== 'undefined' && window.localStorage?.getItem(THEME_STORAGE_KEY) === 'dark') return 'dark';
  } catch {
    // Storage unavailable in restricted browser contexts; default to light theme.
  }
  return 'light';
}

function persistTheme(theme: CalmTheme): void {
  try {
    if (typeof window !== 'undefined') window.localStorage?.setItem(THEME_STORAGE_KEY, theme);
    if (typeof document !== 'undefined') document.documentElement.setAttribute('data-theme', theme);
  } catch {
    // Ignore storage write rejections in private/sandboxed frames.
  }
}

export function createInitialStudioSurfaceState(): StudioSurfaceState {
  return {
    theme: readStoredTheme(), assistantOpen: false, assistantTab: 'chat', studioTab: 'loops',
    loopViewMode: 'visual', loopBreadcrumbs: [], filteredJiraIssues: [],
    artifactPrModal: null, loopDraft: null, loopDraftDirty: false,
    agentDraftName: null, replayPreset: null, dryRunPin: null, dryRunError: null, comparePin: null,
  };
}

type StudioDispatchAction = StoreAction | { type: 'MERGE_STUDIO_SURFACE'; patch: Partial<StudioSurfaceState> };

export function buildStudioActions(dispatch: Dispatch<StudioDispatchAction>) {
  const coreDispatch = dispatch as Dispatch<StoreAction>;
  const setStudioSurface = (patch: Partial<StudioSurfaceState>) => {
    if (patch.theme) persistTheme(patch.theme);
    dispatch({ type: 'MERGE_STUDIO_SURFACE', patch });
  };

  return {
    setStudioSurface,
    toggleTheme: (current: CalmTheme) => setStudioSurface({ theme: current === 'dark' ? 'light' : 'dark' }),
    openArtifactPrModal: (artifactPrModal: ArtifactPrModalDraft | null) => setStudioSurface({ artifactPrModal }),

    upsertAgentDefinition: async (body: Partial<AgentDefinition> & { name: string }): Promise<AgentDefinition | null> => {
      let saved: AgentDefinition | null = null;
      await tracked(coreDispatch, 'agentDefinitions', '/context-api/agent-definitions', async () => {
        const res = await contextApi.upsertAgentDefinition(body);
        const agentDefinitions = await contextApi.listAgentDefinitions(body.namespace ?? 'local');
        return { res, agentDefinitions };
      }, ({ res, agentDefinitions }) => {
        saved = res;
        coreDispatch({ type: 'MERGE_STATE', patch: { agentDefinitions } });
        toast(coreDispatch, 'success', `Published agent ${res.name}@${res.version} to Org Registry`);
      });
      return saved;
    },

    updateProjectConfig: async (projectId: string, body: UpdateProjectConfigRequest): Promise<Project | null> => {
      let updated: Project | null = null;
      await tracked(coreDispatch, 'projects', `/api/projects/${projectId}/config`, async () => {
        const project = await orchestratorApi.updateProjectConfig(projectId, body);
        const projects = await orchestratorApi.listProjects();
        return { project, projects };
      }, ({ project, projects }) => {
        updated = project;
        coreDispatch({ type: 'MERGE_STATE', patch: { projects } });
        toast(coreDispatch, 'success', `Saved bindings for ${project.name}`);
      });
      return updated;
    },

    removeProjectRepo: (projectId: string, repo: string): Promise<boolean> =>
      tracked(coreDispatch, 'projects', `/api/projects/${projectId}/repos/${encodeURIComponent(repo)}`, async () => {
        await orchestratorApi.removeProjectRepo(projectId, repo);
        return orchestratorApi.listProjects();
      }, (projects) => {
        coreDispatch({ type: 'MERGE_STATE', patch: { projects } });
        toast(coreDispatch, 'info', `Detached ${repo} from project`);
      }),

    refreshFilteredJiraIssues: async (projectId: string): Promise<FilteredJiraIssuesResponse | null> => {
      let payload: FilteredJiraIssuesResponse | null = null;
      await tracked(coreDispatch, 'github', `/api/projects/${projectId}/jira-issues?applyFilter=true`,
        () => githubApi.listFilteredJiraIssues(projectId),
        (res) => { payload = res; setStudioSurface({ filteredJiraIssues: res.issues }); });
      return payload;
    },

    runJiraIssue: async (projectId: string, key: string, body: RunJiraIssueRequest = {}): Promise<RunJiraIssueResponse | null> => {
      let launched: RunJiraIssueResponse | null = null;
      await tracked(coreDispatch, 'runs', `/api/projects/${projectId}/jira-issues/${key}/run`, async () => {
        const res = await githubApi.runJiraIssue(projectId, key, body);
        const [runs, tasks] = await Promise.all([
          orchestratorApi.listRuns({ limit: 50 }),
          orchestratorApi.listTasks({ limit: 100 }),
        ]);
        return { res, runs, tasks };
      }, ({ res, runs, tasks }) => {
        launched = res;
        coreDispatch({ type: 'MERGE_STATE', patch: { runs, tasks } });
        coreDispatch({ type: 'SET_SELECTION', patch: { runId: res.run_id } });
        toast(coreDispatch, 'success', `Started session ${res.run_id.slice(0, 8)} for ${key}`);
      });
      return launched;
    },

    createArtifactPr: async (fullName: string, body: CreateArtifactPrRequest): Promise<CreateArtifactPrResponse | null> => {
      let created: CreateArtifactPrResponse | null = null;
      await tracked(coreDispatch, 'github', `/api/github/${fullName}/artifact-pr`,
        () => githubApi.createArtifactPr(fullName, body),
        (res) => {
          created = res;
          setStudioSurface({ artifactPrModal: null });
          toast(coreDispatch, 'success', `Opened PR for ${res.path} on ${fullName}`);
        });
      return created;
    },
  };
}

export type StudioActions = ReturnType<typeof buildStudioActions>;
