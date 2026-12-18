export * from './triggerTypes';
import type { SandboxMode } from './platformTypes';
import type { JiraIntakeFilter } from './studioTypes';

export type ProjectStatus = 'Active' | 'Archived';

export type RunStatus =
  | 'Queued'
  | 'Running'
  | 'WaitingGate'
  | 'Completed'
  | 'Failed'
  | 'Cancelled';

export type FactoryTaskStatus =
  | 'Queued'
  | 'Hold'
  | 'Running'
  | 'Completed'
  | 'Failed'
  | 'Cancelled';

export type TaskPriority = 'Low' | 'Normal' | 'High' | 'Critical';

export interface ProjectRepo {
  projectId: string;
  repo: string;
  repoUrl?: string | null;
  techStack?: string | null;
  conventions?: string | null;
}

export interface Project {
  id: string;
  name: string;
  description: string;
  status: ProjectStatus;
  settings: string;
  jiraProjectKey?: string | null;
  defaultLoopRef?: string | null;
  defaultEngine?: string | null;
  slotOverrides?: Record<string, unknown>;
  intakeFilter?: JiraIntakeFilter;
  createdAt: string;
  updatedAt: string;
  repos: ProjectRepo[];
}

export interface CreateProjectRequest {
  name: string;
  description?: string;
  jiraProjectKey?: string;
  repo?: { repo: string; repoUrl?: string; techStack?: string };
}

/** Where a rerun begins: a fresh branch from main, or the work the last run pushed. */
export type RerunStart = 'Main' | 'SavedWork';

export interface FactoryTask {
  id: string;
  triggerFiringId?: string | null;
  title: string;
  description: string;
  repo: string;
  repoUrl?: string | null;
  loopRef?: string | null;
  loopParamsJson?: Record<string, unknown> | null;
  priority: TaskPriority;
  status: FactoryTaskStatus;
  createdAt: string;
  updatedAt: string;
  projectId?: string | null;
  projectName?: string | null;
  goalId?: string | null;
  createdBy: string;
  githubIssueNumber?: number | null;
  jiraIssueKey?: string | null;
  phaseName?: string | null;
  sourceBranch?: string | null;
  taskNumber?: number | null;
  sourceRunId?: string | null;
  /** Why the task ended Failed without ever starting a run (its loop could not be pinned). */
  failureReason?: string | null;
}

export interface RunStep {
  id: string;
  runId: string;
  nodeName: string;
  status: string;
  startedAt?: string | null;
  completedAt?: string | null;
  output?: string | null;
  commitSha?: string | null;
  metadata?: string | null;
  cycleNumber?: number | null;
}

export interface RunCycle {
  runId: string;
  cycleNumber: number;
  status: string;
  terminationReason?: string | null;
  error?: string | null;
  terminalNode?: string | null;
  convergenceMetric?: string | null;
  convergenceValue?: number | null;
  droppedEvents: number;
  startedAt: string;
  completedAt?: string | null;
  currentNodeId?: string | null;
  stateJson?: string | null;
  nodeSequence: string;
  leaseOwner?: string | null;
  leaseExpiresAt?: string | null;
  leaseAttempts: number;
}

export interface Run {
  id: string;
  taskId: string;
  status: RunStatus;
  attempt: number;
  prUrl?: string | null;
  keptSandboxName?: string | null;
  keptSandboxExpiresAt?: string | null;
  error?: string | null;
  processId?: number | null;
  containerId?: string | null;
  startedAt: string;
  completedAt?: string | null;
  agentOutput?: string | null;
  graphSnapshot?: Record<string, unknown> | null;
  rewoundFromRunId?: string | null;
  rewindToSha?: string | null;
  startNode?: string | null;
  parentRunId?: string | null;
  pinId?: string | null;
  pinContentHash?: string | null;
  droppedEvents?: number | null;
  cyclesCompleted?: number | null;
  terminationReason?: string | null;
  failureReason?: Record<string, unknown> | null;
  task?: FactoryTask | null;
  steps: RunStep[];
}

export interface RunTreeNode {
  run: Run;
  children: RunTreeNode[];
}

export interface RunOutputChunk {
  seq: number;
  stream: string;
  content: string;
  node: string;
  /** The run cycle that produced the chunk; absent on chunks stored before cycles were recorded. */
  cycle_number?: number | null;
}

export interface SubmitRunRequest {
  project: string;
  task_id?: string | null;
  task?: string | null;
  repo?: string | null;
  loop?: string | null;
  namespace?: string;
  params?: Record<string, unknown> | null;
  sandbox_mode?: SandboxMode | null;
  engine?: string | null;
  github_issue_number?: number | null;
  jira_issue_key?: string | null;
}

export interface SubmitRunResponse {
  run_id: string;
  task_id: string;
  dashboard_url: string;
}

export interface PrSummary {
  title: string;
  branch: string;
  additions: number;
  deletions: number;
  changedFiles: number;
  url?: string;
}
