import type { GitHubDeployment, GitHubWorkflowJob, GitHubWorkflowRun, JiraIssueSummary } from './cicdTypes';
import type { DiscoveryResult } from './registryTypes';

export type ArtifactSourceKind = 'git_repo' | 'external_plugin';
export type ArtifactAuthMode = 'none' | 'github_token' | 'secret_ref';
export type RegistryPluginKind = 'git_bundle' | 'external';
export type LogLevel = 'DEBUG' | 'INFO' | 'WARNING' | 'ERROR';
export type LogFormat = 'text' | 'json';

export interface ArtifactSource {
  id: string;
  name: string;
  kind: ArtifactSourceKind;
  repo_url: string;
  branch: string;
  path_prefix: string;
  auth_mode: ArtifactAuthMode;
  auth_secret_ref?: string | null;
  enabled: boolean;
  last_synced_at?: string | null;
  last_commit_sha?: string | null;
  last_sync_status?: string | null;
  last_sync_error?: string | null;
}

export interface UpsertArtifactSourceRequest {
  name: string;
  kind: ArtifactSourceKind;
  repo_url: string;
  branch?: string;
  path_prefix?: string;
  auth_mode?: ArtifactAuthMode;
  auth_secret_ref?: string | null;
  enabled?: boolean;
}

export interface RegistrySkill {
  id: string;
  name: string;
  version: number;
  description: string;
  instructions: string;
  tools: string[];
  tags: string[];
  source_id?: string | null;
  source_path?: string | null;
  source_commit_sha?: string | null;
  is_active: boolean;
}

export interface UpsertRegistrySkillRequest {
  name: string;
  description?: string;
  instructions?: string;
  tools?: string[];
  tags?: string[];
}

export interface RegistryPrompt {
  id: string;
  name: string;
  version: number;
  description: string;
  template: string;
  parameters: Array<string | Record<string, unknown>>;
  tags: string[];
  source_id?: string | null;
  source_path?: string | null;
  source_commit_sha?: string | null;
  is_active: boolean;
}

export interface UpsertRegistryPromptRequest {
  name: string;
  description?: string;
  template?: string;
  parameters?: Array<string | Record<string, unknown>>;
  tags?: string[];
}

export interface RegistryPlugin {
  id: string;
  name: string;
  version: string;
  kind: RegistryPluginKind;
  description: string;
  manifest: Record<string, unknown>;
  source_url?: string | null;
  source_id?: string | null;
  source_path?: string | null;
  source_commit_sha?: string | null;
  enabled: boolean;
}

export interface UpsertRegistryPluginRequest {
  name: string;
  version?: string;
  kind?: RegistryPluginKind;
  description?: string;
  manifest?: Record<string, unknown>;
  source_url?: string | null;
  enabled?: boolean;
}

export interface ObservabilitySettings {
  log_level: LogLevel;
  log_format: LogFormat;
  log_to_file: boolean;
  log_file_path: string;
  log_retention_days: number;
  langfuse_enabled: boolean;
  langfuse_base_url: string;
  langfuse_public_key_secret: string;
  langfuse_secret_key_secret: string;
}

export interface LangfuseTestResult {
  ok: boolean;
  status_code: number | null;
  detail: string;
  checked_url: string;
}

export interface GitHubStatus {
  connected: boolean;
  mode: 'app' | 'pat' | 'unconfigured';
  login?: string | null;
  repo_count?: number | null;
  error?: string | null;
}

export interface GitHubRepo {
  full_name: string;
  default_branch: string;
  private: boolean;
  html_url: string;
}

export type GitHubIssueLabel = string | { name: string; color?: string };

export interface GitHubIssue {
  number: number;
  title: string;
  body?: string | null;
  state: 'open' | 'closed' | string;
  labels: GitHubIssueLabel[];
  html_url: string;
  user?: string | { login: string } | null;
  created_at: string;
  updated_at: string;
}

export interface OpenGitHubIssueRequest { title: string; body: string; labels?: string[]; }
export interface RunGitHubIssueRequest { project: string; loop: string; params?: Record<string, unknown> | null; sandbox_mode?: string | null; engine?: string | null; post_comment?: boolean; }
export interface RunGitHubIssueResponse { run_id: string; task_id: string; dashboard_url: string; issue_number: number; }
export interface McpDiscoverySnapshot { serverName: string; result: DiscoveryResult; discoveredAt: string; }

export interface HubSurfaceState {
  sources: ArtifactSource[];
  registrySkills: RegistrySkill[];
  registryPrompts: RegistryPrompt[];
  registryPlugins: RegistryPlugin[];
  lastMcpDiscovery: McpDiscoverySnapshot | null;
  observability: ObservabilitySettings | null;
  langfuseTest: LangfuseTestResult | null;
  githubStatus: GitHubStatus | null;
  githubRepos: GitHubRepo[];
  githubIssues: GitHubIssue[];
  selectedGitHubRepo: string;
  workflowRuns: GitHubWorkflowRun[];
  workflowJobs: GitHubWorkflowJob[];
  selectedWorkflowRunId: number | null;
  deployments: GitHubDeployment[];
  /** Why deployments could not be read (e.g. a missing GitHub App permission); null when the last load succeeded. */
  deploymentsUnavailable: string | null;
  jiraIssues: JiraIssueSummary[];
}

export function createInitialHubSurfaceState(): HubSurfaceState {
  return {
    sources: [], registrySkills: [], registryPrompts: [], registryPlugins: [],
    lastMcpDiscovery: null, observability: null, langfuseTest: null,
    githubStatus: null, githubRepos: [], githubIssues: [], selectedGitHubRepo: '',
    workflowRuns: [], workflowJobs: [], selectedWorkflowRunId: null, deployments: [], deploymentsUnavailable: null, jiraIssues: [],
  };
}
