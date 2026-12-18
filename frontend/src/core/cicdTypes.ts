export interface GitHubWorkflowRun {
  id: number;
  name: string;
  display_title?: string | null;
  workflow_id?: number;
  head_branch?: string | null;
  head_sha?: string | null;
  status: string;
  conclusion?: string | null;
  event?: string | null;
  run_number?: number;
  run_attempt?: number;
  html_url: string;
  created_at: string;
  updated_at: string;
  actor?: string | null;
}

export interface GitHubWorkflowStep {
  number: number;
  name: string;
  status: string;
  conclusion?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
}

export interface GitHubWorkflowJob {
  id: number;
  run_id: number;
  name: string;
  status: string;
  conclusion?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  html_url?: string | null;
  runner_name?: string | null;
  steps: GitHubWorkflowStep[];
}

export interface GitHubDeployment {
  id: number;
  sha: string;
  ref: string;
  task?: string | null;
  environment: string;
  description?: string | null;
  creator?: string | null;
  created_at: string;
  updated_at: string;
  statuses_url?: string | null;
  state?: string | null;
  target_url?: string | null;
  status_description?: string | null;
}

export interface WorkflowDispatchRequest {
  ref: string;
  inputs?: Record<string, string>;
}

export interface WorkflowDispatchResponse {
  dispatched: boolean;
  workflow: string;
  ref: string;
}

export interface JiraIssueSummary {
  key: string;
  summary: string;
  issueType?: string;
  parentKey?: string | null;
  status?: string;
  labels?: string[];
  // Browse link built server-side from the configured Jira base URL; absent when none is configured.
  url?: string | null;
}

export interface GitHubWorkflowFile {
  name: string;
  path: string;
  /** File name accepted by the dispatch endpoint, e.g. ci.yml. */
  file: string;
  state: string;
}

export interface GitHubBranch {
  name: string;
}
