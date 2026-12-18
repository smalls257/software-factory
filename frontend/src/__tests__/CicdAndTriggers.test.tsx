import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { githubApi } from '../api/githubApi';
import { AutomationTriggersTab } from '../calm-studio/intake/AutomationTriggersTab';
import { ProjectIntakeWorkspace } from '../calm-studio/intake/ProjectIntakeWorkspace';
import { GoalSubmitModal } from '../components/shared/GoalSubmitModal';
import { createInitialHubSurfaceState } from '../core/registrySourceTypes';
import { TRIGGER_FIRING_KINDS } from '../core/triggerFiring';
import { buildRegistryActions } from '../state/storeRegistryActions';
import { createInitialFactoryState, factoryReducer, type StoreAction } from '../state/storeReducer';
import type { FactoryActions, FactoryContextValue, FactoryState } from '../state/storeTypes';
import { STARTER_LOOPS, starterLoopName } from '../core/starterLibrary';
import { chooseOption, optionLabels } from './chooseOption';
import { FIRING_KIND_LABELS } from '../calm-studio/intake/triggerChoices';

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

function makeHubActions() {
  return {
    refreshRegistry: vi.fn().mockResolvedValue(undefined),
    createSource: vi.fn().mockResolvedValue(true),
    deleteSource: vi.fn().mockResolvedValue(true),
    syncSource: vi.fn().mockResolvedValue(true),
    createSkill: vi.fn().mockResolvedValue(true),
    deleteSkill: vi.fn().mockResolvedValue(true),
    createPrompt: vi.fn().mockResolvedValue(true),
    deletePrompt: vi.fn().mockResolvedValue(true),
    createPlugin: vi.fn().mockResolvedValue(true),
    deletePlugin: vi.fn().mockResolvedValue(true),
    togglePlugin: vi.fn().mockResolvedValue(true),
    discoverMcpServer: vi.fn().mockResolvedValue(true),
    refreshObservability: vi.fn().mockResolvedValue(true),
    updateObservability: vi.fn().mockResolvedValue(true),
    testLangfuse: vi.fn().mockResolvedValue(null),
    refreshGitHubStatus: vi.fn().mockResolvedValue(true),
    refreshGitHubRepos: vi.fn().mockResolvedValue(true),
    refreshGitHubIssues: vi.fn().mockResolvedValue(true),
    openGitHubIssue: vi.fn().mockResolvedValue(true),
    runGitHubIssue: vi.fn().mockResolvedValue(null),
    attachRepoToProject: vi.fn().mockResolvedValue(true),
    refreshCicd: vi.fn().mockResolvedValue(true),
    refreshWorkflowJobs: vi.fn().mockResolvedValue(true),
    dispatchWorkflow: vi.fn().mockResolvedValue(true),
    refreshJiraIssues: vi.fn().mockResolvedValue(true),
  };
}

function makeContext(statePatch?: Partial<FactoryState>, actionsPatch?: Partial<FactoryActions>, hubOverride?: ReturnType<typeof makeHubActions>): FactoryContextValue {
  const state: FactoryState = {
    ...createInitialFactoryState('intake'),
    projects: [{
      id: 'proj-1', name: 'ops-api', description: '', status: 'Active',
      settings: '{}', jiraProjectKey: 'OPS', createdAt: '', updatedAt: '',
      repos: [{ projectId: 'proj-1', repo: 'org/ops-api' }],
    }],
    loops: [{ id: 'l-1', namespace: 'local', name: starterLoopName(STARTER_LOOPS.runGithubDeploy), description: '', is_active: true }],
    ...statePatch,
  };
  const actions = {
    switchShell: vi.fn(),
    updateSelection: vi.fn(),
    setCommandPaletteOpen: vi.fn(),
    setGoalModalOpen: vi.fn(),
    dismissToast: vi.fn(),
    clearError: vi.fn(),
    submitRun: vi.fn().mockResolvedValue({ run_id: 'run-1', task_id: 'task-1', dashboard_url: '/runs/run-1' }),
    approveGate: vi.fn().mockResolvedValue(true),
    rejectGate: vi.fn().mockResolvedValue(true),
    createTrigger: vi.fn().mockResolvedValue(true),
    loadProjectTriggers: vi.fn().mockResolvedValue(true),
    pauseTrigger: vi.fn().mockResolvedValue(true),
    resumeTrigger: vi.fn().mockResolvedValue(true),
    fireTrigger: vi.fn().mockResolvedValue(true),
    deleteTrigger: vi.fn().mockResolvedValue(true),
    hubActions: hubOverride ?? makeHubActions(),
    studioActions: {
      refreshFilteredJiraIssues: vi.fn().mockResolvedValue(null),
      runJiraIssue: vi.fn().mockResolvedValue({ run_id: 'run-7', task_id: 'task-7', dashboard_url: '/runs/run-7', jira_issue_key: 'OPS-42' }),
      updateProjectConfig: vi.fn().mockResolvedValue(null),
    },
    ...actionsPatch,
  } as unknown as FactoryActions;
  return { state, actions };
}

describe('Calm Studio CI/CD, Jira Intake, Observer Submit, and 8 Trigger Kinds', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders CI/CD Runs, Job Gates, Cloud Deployments, and Jira launch inside ProjectIntakeWorkspace', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const body = String(input).endsWith('/branches') ? [{ name: 'main' }] : [{ name: 'CI', path: '.github/workflows/ci.yml', file: 'ci.yml', state: 'active' }];
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
    });
    const hubActions = makeHubActions();
    const ctx = makeContext({
      runs: [{
        id: 'gate-run-1', taskId: 't-1', status: 'WaitingGate', attempt: 1, startedAt: '2026-12-12T00:00:00Z',
        steps: [], task: {
          id: 't-1', title: 'Deploy to cloud prod', description: '', repo: 'org/ops-api',
          loopRef: STARTER_LOOPS.runGithubDeploy, priority: 'High', status: 'Running', createdAt: '', updatedAt: '',
          createdBy: 'operator',
        },
      }],
      hubSurface: {
        ...createInitialHubSurfaceState(),
        selectedGitHubRepo: 'org/ops-api',
        workflowRuns: [{
          id: 501, name: 'Gated CI/CD', display_title: 'Deploy v1.2', head_branch: 'main', head_sha: 'deadbeef1234',
          status: 'completed', conclusion: 'success', event: 'workflow_dispatch', run_number: 18, html_url: 'https://github.com/org/ops-api/actions/runs/501',
          created_at: '2026-12-12T00:00:00Z', updated_at: '2026-12-12T00:05:00Z', actor: 'alice',
        }],
        selectedWorkflowRunId: 501,
        workflowJobs: [{
          id: 901, run_id: 501, name: 'deploy-ecs', status: 'waiting', conclusion: null, runner_name: 'ubuntu-latest',
          steps: [{ number: 1, name: 'Approve ECS deploy', status: 'in_progress', conclusion: null }],
        }],
        deployments: [{
          id: 701, sha: 'deadbeef1234', ref: 'main', environment: 'production', state: 'success',
          creator: 'factory-bot', status_description: 'ECS task healthy', created_at: '', updated_at: '',
          target_url: 'https://ecs.example.test/prod',
        }],
        jiraIssues: [{ key: 'OPS-42', summary: 'Investigate ECS 5xx spike', issueType: 'Sub-task', parentKey: 'OPS-10', status: 'Ready for Dev' }],
      },
    }, undefined, hubActions);
    mockUseFactory.mockReturnValue(ctx);

    render(<ProjectIntakeWorkspace />);
    fireEvent.click(screen.getByRole('tab', { name: /CI\/CD & Cloud Deploys/ }));

    expect(screen.getByText('Deploy to cloud prod')).toBeInTheDocument();
    expect(screen.getByText('#18 Deploy v1.2')).toBeInTheDocument();
    expect(screen.getByText('deploy-ecs')).toBeInTheDocument();
    expect(screen.getByText('production')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Refresh CI/CD' }));
    expect(hubActions.refreshCicd).toHaveBeenCalledWith('org/ops-api');

    await waitFor(() => expect(screen.getByRole('button', { name: 'Dispatch Workflow' })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: 'Dispatch Workflow' }));
    expect(hubActions.dispatchWorkflow).toHaveBeenCalledWith('org/ops-api', 'ci.yml', { ref: 'main' });

    fireEvent.click(screen.getByRole('button', { name: 'Approve Gate' }));
    expect(ctx.actions.approveGate).toHaveBeenCalledWith('gate-run-1');

    fireEvent.click(screen.getByRole('tab', { name: /All Issues/ }));
    expect(screen.getByText('OPS-42')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Start session for OPS-42' }));
    expect(ctx.actions.studioActions?.runJiraIssue).toHaveBeenCalledWith('proj-1', 'OPS-42', { sandbox_mode: 'Docker' });
  });

  it('forwards sandbox_mode, pre-fills project slots, and supports optional repo in observer mode inside GoalSubmitModal', async () => {
    const ctx = makeContext({
      goalModalOpen: true,
      sandboxMode: 'Codespaces',
      projects: [{
        id: 'proj-1', name: 'ops-api', description: '', status: 'Active',
        settings: '{}', defaultLoopRef: STARTER_LOOPS.deliverFeature,
        slotOverrides: { stack: 'python' }, createdAt: '', updatedAt: '',
        repos: [{ projectId: 'proj-1', repo: 'org/ops-api' }],
      }],
    });
    mockUseFactory.mockReturnValue(ctx);
    render(<GoalSubmitModal />);

    fireEvent.change(screen.getByLabelText('Repository'), { target: { value: '' } });
    fireEvent.change(screen.getByLabelText('Goal / Task Description'), { target: { value: 'Observe prod metrics' } });
    fireEvent.click(screen.getByRole('button', { name: 'Submit Run' }));
    expect(screen.getByText('Repo, exact loop@version, and task description are required.')).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText('Observer run (optional repo)'));
    fireEvent.click(screen.getByRole('button', { name: 'Submit Run' }));
    await waitFor(() => {
      expect(ctx.actions.submitRun).toHaveBeenCalledWith({
        project: 'ops-api',
        task: 'Observe prod metrics',
        repo: 'observer/none',
        loop: STARTER_LOOPS.deliverFeature,
        params: { stack: 'python' },
        sandbox_mode: 'Codespaces',
      });
    });
  });

  it('shows the server reason in the dialog when the submitted run is refused', async () => {
    const reason = "loop test_live_check@1 did not resolve to a pin: unresolved ref: agent 'a' declares no model";
    const ctx = makeContext({
      goalModalOpen: true,
      errors: { runs: { status: 422, endpoint: '/api/runs', detail: reason, occurredAt: '' } },
      projects: [{
        id: 'proj-1', name: 'ops-api', description: '', status: 'Active',
        settings: '{}', defaultLoopRef: STARTER_LOOPS.deliverFeature,
        slotOverrides: {}, createdAt: '', updatedAt: '',
        repos: [{ projectId: 'proj-1', repo: 'org/ops-api' }],
      }],
    }, { submitRun: vi.fn().mockResolvedValue(null) });
    mockUseFactory.mockReturnValue(ctx);
    render(<GoalSubmitModal />);
    expect(screen.queryByText(reason)).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Goal / Task Description'), { target: { value: 'Fix it' } });
    fireEvent.click(screen.getByRole('button', { name: 'Submit Run' }));

    expect(await screen.findByText(reason)).toBeInTheDocument();
  });

  it('lets the user pick Local and sends it as sandbox_mode', async () => {
    const ctx = makeContext({
      goalModalOpen: true,
      projects: [{
        id: 'proj-1', name: 'ops-api', description: '', status: 'Active',
        settings: '{}', defaultLoopRef: STARTER_LOOPS.deliverFeature,
        slotOverrides: {}, createdAt: '', updatedAt: '',
        repos: [{ projectId: 'proj-1', repo: 'org/ops-api' }],
      }],
    });
    mockUseFactory.mockReturnValue(ctx);
    render(<GoalSubmitModal />);

    chooseOption('Sandbox Mode', 'Local');
    expect(screen.queryByText(/pi agents only/)).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Goal / Task Description'), { target: { value: 'Fix it' } });
    fireEvent.click(screen.getByRole('button', { name: 'Submit Run' }));
    await waitFor(() => {
      expect(ctx.actions.submitRun).toHaveBeenCalledWith(expect.objectContaining({ sandbox_mode: 'Local' }));
    });
  });

  it('wires all 8 FiringSpec kinds in AutomationTriggersTab', () => {
    const ctx = makeContext();
    mockUseFactory.mockReturnValue(ctx);

    render(<AutomationTriggersTab />);
    expect(optionLabels('Fires when')).toHaveLength(TRIGGER_FIRING_KINDS.length);

    fireEvent.change(screen.getByLabelText('Trigger Name'), { target: { value: 'nightly-obs' } });
    chooseOption('Fires when', FIRING_KIND_LABELS.cron);
    fireEvent.change(screen.getByLabelText('Cron Schedule (UTC)'), { target: { value: '0 */4 * * *' } });
    fireEvent.change(screen.getByLabelText('Timezone (optional)'), { target: { value: 'UTC' } });
    fireEvent.click(screen.getByRole('button', { name: '+ Create Trigger' }));

    expect(ctx.actions.createTrigger).toHaveBeenCalledWith('proj-1', expect.objectContaining({
      firing: { kind: 'cron', schedule: '0 */4 * * *', timezone: 'UTC' },
    }));
  });

  it('surfaces CI/CD API errors loudly in store.errors.github without silent fallback', async () => {
    let state = createInitialFactoryState('intake');
    const dispatch = (action: StoreAction) => { state = factoryReducer(state, action); };
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () =>
      new Response(JSON.stringify({ error: 'GitHub token lacks actions:read' }), { status: 502 }),
    );
    const actions = buildRegistryActions(dispatch);
    const ok = await actions.refreshCicd('org/ops-api');
    expect(ok).toBe(false);
    expect(state.errors.github?.status).toBe(502);
    expect(state.errors.github?.detail).toContain('GitHub token lacks actions:read');
    expect(state.hubSurface?.workflowRuns).toEqual([]);
  });

  it('calls exact GitHub Actions, Deployments, Workflow Dispatch, Filtered Jira, and Artifact PR API routes', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async () =>
      new Response(JSON.stringify([]), { status: 200, headers: { 'Content-Type': 'application/json' } }),
    );
    await githubApi.listWorkflowRuns('org/ops-api', { branch: 'main', perPage: 20 });
    await githubApi.listWorkflowJobs('org/ops-api', 42);
    await githubApi.listDeployments('org/ops-api', { environment: 'production' });
    await githubApi.dispatchWorkflow('org/ops-api', 'aws-cicd-gated.yml', { ref: 'main' });
    await githubApi.listFilteredJiraIssues('proj-1');
    await githubApi.runJiraIssue('proj-1', 'OPS-42', { post_comment: true });
    await githubApi.createArtifactPr('org/assets', { path: 'loops/custom.py', content: 'x' });

    expect(fetchSpy.mock.calls.map((c) => c[0])).toEqual([
      '/api/github/org/ops-api/actions/runs?branch=main&perPage=20',
      '/api/github/org/ops-api/actions/runs/42/jobs',
      '/api/github/org/ops-api/deployments?environment=production',
      '/api/github/org/ops-api/actions/workflows/aws-cicd-gated.yml/dispatch',
      '/api/projects/proj-1/jira-issues?applyFilter=true',
      '/api/projects/proj-1/jira-issues/OPS-42/run',
      '/api/github/org/assets/artifact-pr',
    ]);
  });
});
