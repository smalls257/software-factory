import type { Dispatch } from 'react';
import { contextApi } from '../api/contextApi';
import { contextPlatformApi, type McpServerCreateBody, type McpServerUpdateBody } from '../api/contextPlatformApi';
import { ApiError } from '../api/httpClient';
import { githubApi } from '../api/githubApi';
import { orchestratorApi } from '../api/orchestratorApi';
import { registryApi } from '../api/registryApi';
import type { WorkflowDispatchRequest } from '../core/cicdTypes';
import type {
  HubSurfaceState,
  LangfuseTestResult,
  ObservabilitySettings,
  OpenGitHubIssueRequest,
  RunGitHubIssueRequest,
  RunGitHubIssueResponse,
  UpsertArtifactSourceRequest,
  UpsertRegistryPluginRequest,
  UpsertRegistryPromptRequest,
  UpsertRegistrySkillRequest,
} from '../core/registrySourceTypes';
import type { StoreAction } from './storeReducer';
import { toast, tracked } from './storeActions';
import type { ResourceKey } from './storeTypes';

function mergeHub(dispatch: Dispatch<StoreAction>, patch: Partial<HubSurfaceState>) {
  dispatch({ type: 'MERGE_HUB_SURFACE', patch });
}

// Explicit default, never an implicit fallback: callers pass the namespace the user selected.
export const DEFAULT_REGISTRY_NAMESPACE = 'local';

const PERMISSION_MISSING_REASON = 'github_permission_missing';

// A refused permission is an installation setting the owner can fix, not a failed request, so it is
// shown in the panel; every other failure still rethrows into the error channel.
async function loadDeployments(fullName: string): Promise<Pick<HubSurfaceState, 'deployments' | 'deploymentsUnavailable'>> {
  try {
    return { deployments: await githubApi.listDeployments(fullName), deploymentsUnavailable: null };
  } catch (err) {
    if (!(err instanceof ApiError) || err.status !== 403 || err.body?.reason !== PERMISSION_MISSING_REASON) throw err;
    const permission = typeof err.body.permission === 'string' ? err.body.permission : null;
    return { deployments: [], deploymentsUnavailable: permission ?? 'deployments=read' };
  }
}

export function buildRegistryActions(dispatch: Dispatch<StoreAction>) {
  const hubSync = <T>(
    resource: ResourceKey,
    endpoint: string,
    fn: () => Promise<T>,
    toPatch: (v: T) => Partial<HubSurfaceState>,
    successMsg?: string,
    tone: 'info' | 'success' = 'success',
  ) => tracked(dispatch, resource, endpoint, fn, (v) => {
    mergeHub(dispatch, toPatch(v));
    if (successMsg) toast(dispatch, tone, successMsg);
  });

  const refreshSources = () => hubSync('sources', '/context-api/api/sources', () => registryApi.listSources(), (sources) => ({ sources }));
  const refreshSkills = () => hubSync('skills', '/context-api/api/skills', () => registryApi.listSkills(), (registrySkills) => ({ registrySkills }));
  const refreshPrompts = () => hubSync('prompts', '/context-api/api/prompts', () => registryApi.listPrompts(), (registryPrompts) => ({ registryPrompts }));
  const refreshPlugins = () => hubSync('plugins', '/context-api/api/plugins', () => registryApi.listPlugins(), (registryPlugins) => ({ registryPlugins }));

  return {
    refreshRegistry: async () => { await Promise.all([refreshSources(), refreshSkills(), refreshPrompts(), refreshPlugins()]); },
    createSource: (body: UpsertArtifactSourceRequest) => hubSync('sources', '/context-api/api/sources',
      async () => { await registryApi.createSource(body); return registryApi.listSources(); },
      (sources) => ({ sources }), `Added source "${body.name}"`),
    deleteSource: (name: string) => hubSync('sources', `/context-api/api/sources/${name}`,
      async () => { await registryApi.deleteSource(name); return registryApi.listSources(); },
      (sources) => ({ sources }), `Removed source "${name}"`, 'info'),
    syncSource: (name: string, namespace: string = DEFAULT_REGISTRY_NAMESPACE) => tracked(dispatch, 'sources', `/context-api/api/sources/${name}/sync`, async () => {
      await registryApi.syncSource(name);
      const [sources, registrySkills, registryPrompts, registryPlugins, mcpServers, loops, agentDefinitions] = await Promise.all([
        registryApi.listSources(), registryApi.listSkills(), registryApi.listPrompts(),
        registryApi.listPlugins(), contextPlatformApi.listMcpServers(), contextApi.listLoops(namespace),
        contextApi.listAgentDefinitions(namespace),
      ]);
      return { sources, registrySkills, registryPrompts, registryPlugins, mcpServers, loops, agentDefinitions };
    }, ({ sources, registrySkills, registryPrompts, registryPlugins, mcpServers, loops, agentDefinitions }) => {
      mergeHub(dispatch, { sources, registrySkills, registryPrompts, registryPlugins });
      dispatch({ type: 'MERGE_STATE', patch: { mcpServers, loops, agentDefinitions } });
      toast(dispatch, 'success', `Synced "${name}"`);
    }),

    createSkill: (body: UpsertRegistrySkillRequest) => hubSync('skills', '/context-api/api/skills',
      async () => { await registryApi.createSkill(body); return registryApi.listSkills(); },
      (registrySkills) => ({ registrySkills }), `Saved skill "${body.name}"`),
    deleteSkill: (name: string) => hubSync('skills', `/context-api/api/skills/${name}`,
      async () => { await registryApi.deleteSkill(name); return registryApi.listSkills(); },
      (registrySkills) => ({ registrySkills })),

    createPrompt: (body: UpsertRegistryPromptRequest) => hubSync('prompts', '/context-api/api/prompts',
      async () => { await registryApi.createPrompt(body); return registryApi.listPrompts(); },
      (registryPrompts) => ({ registryPrompts }), `Saved prompt "${body.name}"`),
    deletePrompt: (name: string) => hubSync('prompts', `/context-api/api/prompts/${name}`,
      async () => { await registryApi.deletePrompt(name); return registryApi.listPrompts(); },
      (registryPrompts) => ({ registryPrompts })),

    createPlugin: (body: UpsertRegistryPluginRequest) => hubSync('plugins', '/context-api/api/plugins',
      async () => { await registryApi.createPlugin(body); return registryApi.listPlugins(); },
      (registryPlugins) => ({ registryPlugins }), `Saved plugin "${body.name}"`),
    deletePlugin: (name: string) => hubSync('plugins', `/context-api/api/plugins/${name}`,
      async () => { await registryApi.deletePlugin(name); return registryApi.listPlugins(); },
      (registryPlugins) => ({ registryPlugins })),
    togglePlugin: (name: string) => hubSync('plugins', `/context-api/api/plugins/${name}/toggle`,
      async () => { await registryApi.togglePlugin(name); return registryApi.listPlugins(); },
      (registryPlugins) => ({ registryPlugins })),

    createMcpServer: (body: McpServerCreateBody) => tracked(dispatch, 'mcpServers', '/context-api/api/mcp-servers', async () => {
      await contextPlatformApi.createMcpServer(body);
      return contextPlatformApi.listMcpServers();
    }, (mcpServers) => dispatch({ type: 'MERGE_STATE', patch: { mcpServers } })),
    updateMcpServer: (name: string, body: McpServerUpdateBody) => tracked(dispatch, 'mcpServers', `/context-api/api/mcp-servers/${name}`, async () => {
      await contextPlatformApi.updateMcpServer(name, body);
      return contextPlatformApi.listMcpServers();
    }, (mcpServers) => {
      dispatch({ type: 'MERGE_STATE', patch: { mcpServers } });
      toast(dispatch, 'success', `Saved MCP server "${name}"`);
    }),
    discoverMcpServer: (name: string) => tracked(dispatch, 'tools', `/context-api/api/mcp-servers/${name}/discover`, async () => {
      const result = await contextPlatformApi.discoverMcpTools(name);
      const tools = await contextPlatformApi.listTools();
      return { result, tools };
    }, ({ result, tools }) => {
      dispatch({ type: 'MERGE_STATE', patch: { tools } });
      mergeHub(dispatch, { lastMcpDiscovery: { serverName: name, result, discoveredAt: new Date().toISOString() } });
      toast(dispatch, 'success', `${name}: +${result.created.length} / ~${result.updated.length} / -${result.removed.length} tools`);
    }),

    refreshObservability: () => hubSync('observability', '/context-api/api/platform-settings/observability',
      () => registryApi.getObservability(), (observability) => ({ observability })),
    updateObservability: (body: ObservabilitySettings) => hubSync('observability', '/context-api/api/platform-settings/observability',
      () => registryApi.updateObservability(body), (observability) => ({ observability }), 'Observability settings saved'),
    testLangfuse: async (baseUrl?: string): Promise<LangfuseTestResult | null> => {
      let tested: LangfuseTestResult | null = null;
      await tracked(dispatch, 'observability', '/context-api/api/platform-settings/observability/test-langfuse',
        () => registryApi.testLangfuse(baseUrl), (langfuseTest) => { tested = langfuseTest; mergeHub(dispatch, { langfuseTest }); });
      return tested;
    },

    refreshGitHubStatus: () => hubSync('github', '/api/github/status', () => githubApi.getStatus(), (githubStatus) => ({ githubStatus })),
    refreshGitHubRepos: () => hubSync('github', '/api/github/repos', () => githubApi.listRepos(), (githubRepos) => ({ githubRepos })),
    refreshGitHubIssues: (fullName: string, state = 'open', labels?: string) => hubSync('github', `/api/github/${fullName}/issues`,
      () => githubApi.listIssues(fullName, { state, labels }), (githubIssues) => ({ githubIssues, selectedGitHubRepo: fullName })),
    openGitHubIssue: (fullName: string, body: OpenGitHubIssueRequest) => hubSync('github', `/api/github/${fullName}/issues`,
      async () => { await githubApi.openIssue(fullName, body); return githubApi.listIssues(fullName, { state: 'open' }); },
      (githubIssues) => ({ githubIssues }), `Opened issue on ${fullName}`),
    runGitHubIssue: async (fullName: string, issueNumber: number, body: RunGitHubIssueRequest): Promise<RunGitHubIssueResponse | null> => {
      let launched: RunGitHubIssueResponse | null = null;
      await tracked(dispatch, 'runs', `/api/github/${fullName}/issues/${issueNumber}/run`, async () => {
        const res = await githubApi.runIssue(fullName, issueNumber, body);
        return { res, runs: await orchestratorApi.listRuns({ limit: 50 }) };
      }, ({ res, runs }) => {
        launched = res;
        dispatch({ type: 'MERGE_STATE', patch: { runs } });
        dispatch({ type: 'SET_SELECTION', patch: { runId: res.run_id } });
        toast(dispatch, 'success', `Started run ${res.run_id.slice(0, 8)} for #${issueNumber}`);
      });
      return launched;
    },
    attachRepoToProject: (projectId: string, repo: string, repoUrl?: string) => tracked(dispatch, 'projects', `/api/projects/${projectId}/repos`, async () => {
      await orchestratorApi.addProjectRepo(projectId, { repo, repoUrl });
      return orchestratorApi.listProjects();
    }, (projects) => { dispatch({ type: 'MERGE_STATE', patch: { projects } }); toast(dispatch, 'success', `Attached ${repo} to project`); }),

    refreshCicd: async (fullName: string): Promise<boolean> => {
      const [runsOk, depsOk] = await Promise.all([
        hubSync('github', `/api/github/${fullName}/actions/runs`,
          () => githubApi.listWorkflowRuns(fullName),
          (workflowRuns) => ({ workflowRuns, selectedGitHubRepo: fullName })),
        hubSync('github', `/api/github/${fullName}/deployments`,
          () => loadDeployments(fullName),
          (loaded) => loaded),
      ]);
      return runsOk && depsOk;
    },
    refreshWorkflowJobs: (fullName: string, runId: number) => hubSync('github', `/api/github/${fullName}/actions/runs/${runId}/jobs`,
      () => githubApi.listWorkflowJobs(fullName, runId), (workflowJobs) => ({ workflowJobs, selectedWorkflowRunId: runId })),
    dispatchWorkflow: (fullName: string, workflow: string, body: WorkflowDispatchRequest) => hubSync(
      'github', `/api/github/${fullName}/actions/workflows/${workflow}/dispatch`,
      async () => { await githubApi.dispatchWorkflow(fullName, workflow, body); return githubApi.listWorkflowRuns(fullName); },
      (workflowRuns) => ({ workflowRuns }), `Dispatched ${workflow} on ${body.ref}`),
    refreshJiraIssues: (projectId: string) => hubSync('github', `/api/projects/${projectId}/jira-issues`,
      () => githubApi.listJiraIssues(projectId), (jiraIssues) => ({ jiraIssues })),
  };
}

export type RegistryHubActions = ReturnType<typeof buildRegistryActions>;
