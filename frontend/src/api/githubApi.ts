import type {
  GitHubBranch,
  GitHubDeployment,
  GitHubWorkflowFile,
  GitHubWorkflowJob,
  GitHubWorkflowRun,
  JiraIssueSummary,
  WorkflowDispatchRequest,
  WorkflowDispatchResponse,
} from '../core/cicdTypes';
import type {
  GitHubIssue,
  GitHubRepo,
  GitHubStatus,
  OpenGitHubIssueRequest,
  RunGitHubIssueRequest,
  RunGitHubIssueResponse,
} from '../core/registrySourceTypes';
import type {
  CreateArtifactPrRequest,
  CreateArtifactPrResponse,
  FilteredJiraIssuesResponse,
  RunJiraIssueRequest,
  RunJiraIssueResponse,
} from '../core/studioTypes';
import { buildQuery, requestJson } from './httpClient';

function splitRepo(fullName: string): [string, string] {
  const parts = fullName.split('/');
  if (parts.length !== 2 || !parts[0] || !parts[1]) {
    throw new Error(`Invalid repository full_name '${fullName}'. Expected owner/repo.`);
  }
  return [encodeURIComponent(parts[0]), encodeURIComponent(parts[1])];
}

export const githubApi = {
  getStatus(): Promise<GitHubStatus> {
    return requestJson<GitHubStatus>('/api/github/status');
  },
  listRepos(): Promise<GitHubRepo[]> {
    return requestJson<GitHubRepo[]>('/api/github/repos');
  },
  listIssues(fullName: string, params?: { state?: string; labels?: string }): Promise<GitHubIssue[]> {
    const [owner, repo] = splitRepo(fullName);
    return requestJson<GitHubIssue[]>(`/api/github/${owner}/${repo}/issues${buildQuery(params ?? {})}`);
  },
  openIssue(fullName: string, body: OpenGitHubIssueRequest): Promise<{ number: number; url?: string; html_url?: string }> {
    const [owner, repo] = splitRepo(fullName);
    return requestJson(`/api/github/${owner}/${repo}/issues`, { method: 'POST', body: JSON.stringify(body) });
  },
  runIssue(fullName: string, issueNumber: number, body: RunGitHubIssueRequest): Promise<RunGitHubIssueResponse> {
    const [owner, repo] = splitRepo(fullName);
    return requestJson<RunGitHubIssueResponse>(`/api/github/${owner}/${repo}/issues/${issueNumber}/run`, { method: 'POST', body: JSON.stringify(body) });
  },
  listWorkflows(fullName: string): Promise<GitHubWorkflowFile[]> {
    const [owner, repo] = splitRepo(fullName);
    return requestJson<GitHubWorkflowFile[]>(`/api/github/${owner}/${repo}/actions/workflows`);
  },
  listBranches(fullName: string): Promise<GitHubBranch[]> {
    const [owner, repo] = splitRepo(fullName);
    return requestJson<GitHubBranch[]>(`/api/github/${owner}/${repo}/branches`);
  },
  listWorkflowRuns(fullName: string, params?: { branch?: string; status?: string; perPage?: number }): Promise<GitHubWorkflowRun[]> {
    const [owner, repo] = splitRepo(fullName);
    return requestJson<GitHubWorkflowRun[]>(`/api/github/${owner}/${repo}/actions/runs${buildQuery(params ?? {})}`);
  },
  listWorkflowJobs(fullName: string, runId: number): Promise<GitHubWorkflowJob[]> {
    const [owner, repo] = splitRepo(fullName);
    return requestJson<GitHubWorkflowJob[]>(`/api/github/${owner}/${repo}/actions/runs/${runId}/jobs`);
  },
  listDeployments(fullName: string, params?: { environment?: string; perPage?: number }): Promise<GitHubDeployment[]> {
    const [owner, repo] = splitRepo(fullName);
    return requestJson<GitHubDeployment[]>(`/api/github/${owner}/${repo}/deployments${buildQuery(params ?? {})}`);
  },
  dispatchWorkflow(fullName: string, workflow: string, body: WorkflowDispatchRequest): Promise<WorkflowDispatchResponse> {
    const [owner, repo] = splitRepo(fullName);
    return requestJson<WorkflowDispatchResponse>(
      `/api/github/${owner}/${repo}/actions/workflows/${encodeURIComponent(workflow)}/dispatch`,
      { method: 'POST', body: JSON.stringify(body) },
    );
  },
  listJiraIssues(projectId: string): Promise<JiraIssueSummary[]> {
    return requestJson<JiraIssueSummary[]>(`/api/projects/${encodeURIComponent(projectId)}/jira-issues`);
  },
  listFilteredJiraIssues(projectId: string): Promise<FilteredJiraIssuesResponse> {
    return requestJson<FilteredJiraIssuesResponse>(
      `/api/projects/${encodeURIComponent(projectId)}/jira-issues?applyFilter=true`,
    );
  },
  runJiraIssue(
    projectId: string,
    key: string,
    body: RunJiraIssueRequest = {},
  ): Promise<RunJiraIssueResponse> {
    return requestJson<RunJiraIssueResponse>(
      `/api/projects/${encodeURIComponent(projectId)}/jira-issues/${encodeURIComponent(key)}/run`,
      { method: 'POST', body: JSON.stringify(body) },
    );
  },
  createArtifactPr(fullName: string, body: CreateArtifactPrRequest): Promise<CreateArtifactPrResponse> {
    const [owner, repo] = splitRepo(fullName);
    return requestJson<CreateArtifactPrResponse>(`/api/github/${owner}/${repo}/artifact-pr`, {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
};
