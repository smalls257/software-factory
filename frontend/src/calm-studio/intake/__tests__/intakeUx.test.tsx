import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { AllIssuesTab } from '../AllIssuesTab';
import { ProjectScopeTab } from '../ProjectScopeTab';
import { ProjectReposPanel } from '../ProjectReposPanel';
import { TriggerCreateForm } from '../TriggerCreateForm';
import { WorkflowDispatchForm } from '../../../components/shared/WorkflowDispatchForm';
import { createInitialFactoryState } from '../../../state/storeReducer';
import type { FactoryActions, FactoryContextValue, FactoryState } from '../../../state/storeTypes';
import type { Project } from '../../../core/executionTypes';
import { chooseOption, optionLabels } from '../../../__tests__/chooseOption';

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../../../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

const listIssues = vi.fn();
const listWorkflows = vi.fn();
const listBranches = vi.fn();
vi.mock('../../../api/githubApi', () => ({
  githubApi: {
    listIssues: (...a: unknown[]) => listIssues(...a),
    listWorkflows: (...a: unknown[]) => listWorkflows(...a),
    listBranches: (...a: unknown[]) => listBranches(...a),
  },
}));

const bareProject = (patch: Partial<Project> = {}): Project => ({
  id: 'p1', name: 'todo', description: '', status: 'Active', settings: '{}',
  createdAt: '', updatedAt: '', slotOverrides: {},
  repos: [{ projectId: 'p1', repo: 'acme/api' }, { projectId: 'p1', repo: 'acme/web' }], ...patch,
});

function makeContext(project: Project, statePatch?: Partial<FactoryState>): FactoryContextValue {
  const base = createInitialFactoryState('intake');
  const state: FactoryState = { ...base, projects: [project], ...statePatch };
  const actions = {
    updateSelection: vi.fn(), createTrigger: vi.fn().mockResolvedValue(true),
    hubActions: {
      refreshGitHubRepos: vi.fn().mockResolvedValue(true), refreshGitHubIssues: vi.fn().mockResolvedValue(true),
      refreshJiraIssues: vi.fn().mockResolvedValue(true), runGitHubIssue: vi.fn().mockResolvedValue(null),
    },
    studioActions: {
      updateProjectConfig: vi.fn().mockResolvedValue(project), removeProjectRepo: vi.fn().mockResolvedValue(true),
      refreshFilteredJiraIssues: vi.fn().mockResolvedValue(null),
    },
  } as unknown as FactoryActions;
  return { state, actions };
}

beforeEach(() => {
  vi.clearAllMocks();
  listWorkflows.mockResolvedValue([]);
  listBranches.mockResolvedValue([]);
  listIssues.mockResolvedValue([]);
});

describe('Project scope defaults (IN-1, IN-2)', () => {
  it('leaves stack and deploy workflow unset instead of borrowing another project values', async () => {
    const ctx = makeContext(bareProject());
    mockUseFactory.mockReturnValue(ctx);
    render(<ProjectScopeTab />);
    expect(screen.getByLabelText('${stack}')).toHaveValue('');
    expect(screen.getByLabelText('${deploy_workflow}')).toHaveValue('');
    fireEvent.click(screen.getByRole('button', { name: 'Save Project Bindings' }));
    await waitFor(() => expect(ctx.actions.studioActions?.updateProjectConfig).toHaveBeenCalled());
    const config = vi.mocked(ctx.actions.studioActions!.updateProjectConfig).mock.calls[0][1];
    expect(config.slotOverrides).toMatchObject({ stack: '', deploy_workflow: '' });
  });

  it('hides Jira panels until a Jira key is saved', () => {
    mockUseFactory.mockReturnValue(makeContext(bareProject()));
    render(<ProjectScopeTab />);
    expect(screen.queryByTestId('live-jql-preview')).toBeNull();
    expect(screen.queryByText(/Refresh Tickets/)).toBeNull();
    expect(screen.getByText(/Connect Jira to filter by Jira issue types/)).toBeInTheDocument();
  });

  it('shows the Jira filter with selected chips marked when Jira is configured', () => {
    mockUseFactory.mockReturnValue(makeContext(bareProject({ jiraProjectKey: 'PAY' })));
    render(<ProjectScopeTab />);
    expect(screen.getByTestId('live-jql-preview')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Refresh Tickets' })).toBeInTheDocument();
    expect(screen.getAllByRole('button', { pressed: false }).length).toBeGreaterThan(0);
  });
});

describe('Repo panel (IN-4)', () => {
  it('requires a second click to detach a repo', () => {
    const ctx = makeContext(bareProject());
    mockUseFactory.mockReturnValue(ctx);
    render(<ProjectReposPanel project={ctx.state.projects[0]} />);
    fireEvent.click(screen.getByRole('button', { name: 'Detach repo acme/api' }));
    expect(ctx.actions.studioActions?.removeProjectRepo).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Yes, detach' }));
    expect(ctx.actions.studioActions?.removeProjectRepo).toHaveBeenCalledWith('p1', 'acme/api');
  });
});

describe('All issues (IN-5)', () => {
  it('aggregates every project repo with a repo column and links titles to GitHub', async () => {
    const issue = (n: number, repo: string) => ({ number: n, title: `Bug ${n}`, state: 'open', labels: [], html_url: `https://github.com/${repo}/issues/${n}`, created_at: '', updated_at: '' });
    listIssues.mockImplementation(async (repo: string) => (repo === 'acme/api' ? [issue(1, repo)] : [issue(2, repo)]));
    mockUseFactory.mockReturnValue(makeContext(bareProject()));
    render(<AllIssuesTab />);
    chooseOption('Issues repository', /^All repos/);
    const link = await screen.findByRole('link', { name: /Bug 2/ });
    expect(link).toHaveAttribute('href', 'https://github.com/acme/web/issues/2');
    expect(screen.getAllByText('acme/api').length).toBeGreaterThan(0);
    expect(screen.getAllByRole('button', { name: /Start session for/ })).toHaveLength(2);
  });

  it('reports a repo that failed to load rather than dropping it silently', async () => {
    listIssues.mockImplementation(async (repo: string) => { if (repo === 'acme/web') throw new Error('403'); return []; });
    mockUseFactory.mockReturnValue(makeContext(bareProject()));
    render(<AllIssuesTab />);
    chooseOption('Issues repository', /^All repos/);
    expect(await screen.findByRole('alert')).toHaveTextContent('acme/web (403)');
  });
});

describe('Workflow dispatch (IN-6) and trigger selects (IN-7)', () => {
  it('disables Dispatch until a real workflow file is chosen', () => {
    render(<WorkflowDispatchForm activeRepo="acme/api" busy={false} workflowFiles={['ci.yml', 'deploy.yml']} branchNames={['main']} catalogError={null} onRefreshCicd={vi.fn()} onDispatch={vi.fn().mockResolvedValue(true)} />);
    expect(screen.getByRole('button', { name: /Dispatch Workflow/ })).toBeDisabled();
    chooseOption('Workflow File', 'deploy.yml');
    expect(screen.getByRole('button', { name: /Dispatch Workflow/ })).toBeEnabled();
  });

  it('offers repo branches and PR actions as selects', async () => {
    listBranches.mockResolvedValue([{ name: 'main' }, { name: 'develop' }]);
    const ctx = makeContext(bareProject());
    mockUseFactory.mockReturnValue(ctx);
    render(<TriggerCreateForm project={ctx.state.projects[0]} loopChoices={['deliver@1']} />);
    await waitFor(() => expect(screen.getByRole('button', { name: 'Base Branch' })).toBeInTheDocument());
    expect(optionLabels('Base Branch')).toEqual(['Any', 'main', 'develop']);
    expect(screen.getByRole('button', { name: 'PR Action (optional)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Target Loop' })).toBeInTheDocument();
  });
});
