import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { GoalSubmitModal } from '../components/shared/GoalSubmitModal';
import { createInitialHubSurfaceState } from '../core/registrySourceTypes';
import { STARTER_LOOPS } from '../core/starterLibrary';
import { createInitialFactoryState } from '../state/storeReducer';
import type { FactoryActions, FactoryContextValue } from '../state/storeTypes';

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

const githubIssue = (number: number, title: string, body: string) => ({
  number, title, body, state: 'open', labels: [], html_url: `https://github.com/org/ops-api/issues/${number}`,
  created_at: '', updated_at: '',
});

function makeContext(jiraProjectKey?: string): FactoryContextValue {
  const state = {
    ...createInitialFactoryState('intake'),
    goalModalOpen: true,
    projects: [{
      id: 'proj-1', name: 'ops-api', description: '', status: 'Active', settings: '{}',
      defaultLoopRef: STARTER_LOOPS.deliverFeature, slotOverrides: {}, jiraProjectKey,
      createdAt: '', updatedAt: '', repos: [{ projectId: 'proj-1', repo: 'org/ops-api' }],
    }],
    hubSurface: {
      ...createInitialHubSurfaceState(), selectedGitHubRepo: 'org/ops-api',
      githubIssues: [githubIssue(12, 'Fix login redirect', 'Users land on a 404 after SSO.'), githubIssue(30, 'Add dark mode', '')],
      jiraIssues: [{ key: 'OPS-7', summary: 'Rotate API keys' }],
    },
  };
  const actions = {
    setGoalModalOpen: vi.fn(),
    submitRun: vi.fn().mockResolvedValue({ run_id: 'r', task_id: 't', dashboard_url: '/runs/r' }),
    hubActions: { refreshGitHubIssues: vi.fn().mockResolvedValue(true), refreshJiraIssues: vi.fn().mockResolvedValue(true) },
  } as unknown as FactoryActions;
  return { state, actions } as FactoryContextValue;
}

const pickIssue = (query: string, optionName: RegExp) => {
  const input = screen.getByLabelText('Issue');
  fireEvent.focus(input);
  fireEvent.change(input, { target: { value: query } });
  fireEvent.mouseDown(screen.getByRole('option', { name: optionName }));
};

describe('GoalSubmitModal issue prefill', () => {
  beforeEach(() => vi.restoreAllMocks());

  it('prefills the editable description from the picked issue and links to it', async () => {
    const ctx = makeContext();
    mockUseFactory.mockReturnValue(ctx);
    render(<GoalSubmitModal />);

    pickIssue('login', /#12 Fix login redirect/);

    const description = screen.getByLabelText('Goal / Task Description') as HTMLTextAreaElement;
    expect(description.value).toBe('Fix login redirect\n\nUsers land on a 404 after SSO.');
    expect(screen.getByRole('link', { name: /GitHub #12/ })).toHaveAttribute('href', 'https://github.com/org/ops-api/issues/12');

    fireEvent.change(description, { target: { value: `${description.value}\nAlso check logout.` } });
    fireEvent.click(screen.getByRole('button', { name: 'Submit Run' }));
    await waitFor(() => expect(ctx.actions.submitRun).toHaveBeenCalledWith(
      expect.objectContaining({ github_issue_number: 12, task: expect.stringContaining('Also check logout.') }),
    ));
  });

  it('uses only the title when the issue has no body', () => {
    mockUseFactory.mockReturnValue(makeContext());
    render(<GoalSubmitModal />);
    pickIssue('dark', /#30 Add dark mode/);
    expect((screen.getByLabelText('Goal / Task Description') as HTMLTextAreaElement).value).toBe('Add dark mode');
  });

  it('offers Jira issues only when the project has a Jira key and sends jira_issue_key', async () => {
    const ctx = makeContext('OPS');
    mockUseFactory.mockReturnValue(ctx);
    render(<GoalSubmitModal />);
    pickIssue('rotate', /OPS-7 Rotate API keys/);
    expect(screen.getByText('Jira OPS-7')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Submit Run' }));
    await waitFor(() => expect(ctx.actions.submitRun).toHaveBeenCalledWith(expect.objectContaining({ jira_issue_key: 'OPS-7' })));
  });

  it('hides Jira issues when Jira is not configured', () => {
    mockUseFactory.mockReturnValue(makeContext());
    render(<GoalSubmitModal />);
    const input = screen.getByLabelText('Issue');
    fireEvent.focus(input);
    expect(screen.queryByRole('option', { name: /OPS-7/ })).not.toBeInTheDocument();
  });

  it('loads open issues for the project repo through the hub actions', () => {
    const ctx = makeContext();
    mockUseFactory.mockReturnValue(ctx);
    render(<GoalSubmitModal />);
    expect(ctx.actions.hubActions?.refreshGitHubIssues).toHaveBeenCalledWith('org/ops-api', 'open');
  });
});

describe('GoalSubmitModal Jira link', () => {
  it('links the Jira key to the server-provided browse URL and shows plain text without one', () => {
    const ctx = makeContext('OPS');
    ctx.state.hubSurface!.jiraIssues = [
      { key: 'OPS-7', summary: 'Rotate API keys', url: 'https://acme.atlassian.net/browse/OPS-7' },
      { key: 'OPS-8', summary: 'Audit roles', url: null },
    ];
    mockUseFactory.mockReturnValue(ctx);
    const { unmount } = render(<GoalSubmitModal />);
    pickIssue('rotate', /OPS-7 Rotate/);
    expect(screen.getByRole('link', { name: /Jira OPS-7/ })).toHaveAttribute('href', 'https://acme.atlassian.net/browse/OPS-7');
    unmount();

    render(<GoalSubmitModal />);
    pickIssue('audit', /OPS-8 Audit/);
    expect(screen.getByText('Jira OPS-8')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Jira OPS-8/ })).not.toBeInTheDocument();
  });
});
