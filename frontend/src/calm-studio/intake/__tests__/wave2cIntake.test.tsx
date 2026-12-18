import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { AutomationTriggersTab } from '../AutomationTriggersTab';
import { ProjectIntakeWorkspace } from '../ProjectIntakeWorkspace';
import { ProjectScopeTab } from '../ProjectScopeTab';
import { createInitialFactoryState } from '../../../state/storeReducer';
import type { FactoryActions, FactoryContextValue, FactoryState } from '../../../state/storeTypes';
import { STARTER_LOOPS } from '../../../core/starterLibrary';
import { optionLabels } from '../../../__tests__/chooseOption';

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../../../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

function makeContext(statePatch?: Partial<FactoryState>): FactoryContextValue {
  const base = createInitialFactoryState('intake');
  const state: FactoryState = {
    ...base,
    loops: PUBLISHED_LOOPS,
    projects: [{
      id: 'proj-1', name: 'payments-core', description: '', status: 'Active',
      settings: '{}', jiraProjectKey: 'PAY', defaultLoopRef: STARTER_LOOPS.deliverFeature,
      slotOverrides: { stack: 'python', custom_region: 'eu-west-1' },
      createdAt: '', updatedAt: '',
      repos: [{ projectId: 'proj-1', repo: 'org/payments-core', techStack: 'python' }],
    }],
    harness: {
      ...base.harness!,
      repoTreePaths: ['AGENTS.md', 'services/ledger/main.py', 'docs'],
      qualitySnapshots: [{
        id: 'qs-1', runId: 'r-1', taskId: 't-1', projectId: 'proj-1', repo: 'org/payments-core',
        overallScore: 93, avgComplexity: 3.1, maxComplexity: 9, maintainabilityIndex: 88,
        totalViolations: 2, violations: '[]', filesAnalyzed: 41, createdAt: '2026-12-13T10:00:00Z',
      }],
    },
    ...statePatch,
  };

  const actions = {
    switchShell: vi.fn(),
    updateSelection: vi.fn(),
    loadTriggerFirings: vi.fn().mockResolvedValue(undefined),
    approveTriggerFiring: vi.fn().mockResolvedValue(true),
    rejectTriggerFiring: vi.fn().mockResolvedValue(true),
    createTrigger: vi.fn().mockResolvedValue(true),
    loadProjectTriggers: vi.fn().mockResolvedValue(true),
    pauseTrigger: vi.fn().mockResolvedValue(true),
    resumeTrigger: vi.fn().mockResolvedValue(true),
    fireTrigger: vi.fn().mockResolvedValue(true),
    deleteTrigger: vi.fn().mockResolvedValue(true),
    hubActions: {
      refreshGitHubRepos: vi.fn().mockResolvedValue(true),
      refreshGitHubIssues: vi.fn().mockResolvedValue(true),
      attachRepoToProject: vi.fn().mockResolvedValue(true),
    },
    studioActions: {
      updateProjectConfig: vi.fn().mockResolvedValue(state.projects[0]),
      removeProjectRepo: vi.fn().mockResolvedValue(true),
      refreshFilteredJiraIssues: vi.fn().mockResolvedValue(null),
      runJiraIssue: vi.fn().mockResolvedValue(null),
    },
    harnessActions: {
      loadRepoTree: vi.fn().mockResolvedValue(['AGENTS.md', 'services/ledger']),
      loadAgentsMd: vi.fn().mockResolvedValue({
        repo: 'org/payments-core', path: 'AGENTS.md', content: '# Root Rules', sha: 'abc1234def',
      }),
      openAgentsMdPr: vi.fn().mockResolvedValue('https://github.com/org/payments-core/pull/77'),
      refreshFleetTelemetry: vi.fn().mockResolvedValue(undefined),
    },
  } as unknown as FactoryActions;

  return { state, actions };
}

const loopName = (ref: string) => ref.slice(0, ref.lastIndexOf('@'));
const refVersion = (ref: string) => Number(ref.slice(ref.lastIndexOf('@') + 1));
// Registry rows for two starter loops at their current versions, as GET /loops returns them.
const PUBLISHED_LOOPS = [STARTER_LOOPS.buildFeature, STARTER_LOOPS.deliverFeature].map((ref) => ({
  id: loopName(ref), namespace: 'local', name: loopName(ref), description: '', is_active: true,
  latest_version: refVersion(ref), published_versions: [refVersion(ref)],
}));

describe('Wave 2C Intake: AGENTS.md Guardrail Studio, Custom Slots, Quality Card, and Trigger Firings', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('opens AgentsMdGuardrailModal from repo pill, switches subdirectories, and opens an AGENTS.md PR', async () => {
    const ctx = makeContext();
    mockUseFactory.mockReturnValue(ctx);

    render(<ProjectScopeTab />);
    expect(screen.getByText('Overall Score (↑)')).toBeInTheDocument();
    expect(screen.getByText('93')).toBeInTheDocument();
    expect(ctx.actions.harnessActions?.refreshFleetTelemetry).toHaveBeenCalledWith('proj-1');

    fireEvent.click(screen.getByRole('button', { name: 'Edit AGENTS.md guardrails for org/payments-core' }));
    await waitFor(() => {
      expect(ctx.actions.harnessActions?.loadRepoTree).toHaveBeenCalledWith('org/payments-core');
      expect(ctx.actions.harnessActions?.loadAgentsMd).toHaveBeenCalledWith('org/payments-core', undefined);
    });

    const editor = screen.getByLabelText('Markdown Guardrail Rules');
    await waitFor(() => expect(editor).toHaveValue('# Root Rules'));

    fireEvent.change(screen.getByLabelText('Subdirectory Path'), { target: { value: 'services/ledger' } });
    fireEvent.click(screen.getByRole('button', { name: 'Load' }));
    await waitFor(() => {
      expect(ctx.actions.harnessActions?.loadAgentsMd).toHaveBeenCalledWith('org/payments-core', 'services/ledger');
    });

    fireEvent.change(editor, { target: { value: '# Ledger Guardrails\n- Enforce double-entry invariants.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Open AGENTS.md PR' }));

    await waitFor(() => {
      expect(ctx.actions.harnessActions?.openAgentsMdPr).toHaveBeenCalledWith(
        'org/payments-core',
        '# Ledger Guardrails\n- Enforce double-entry invariants.',
        'abc1234def',
        'services/ledger',
      );
      expect(screen.getByText('https://github.com/org/payments-core/pull/77')).toBeInTheDocument();
    });
  });

  it('edits custom ${slot} overrides and includes @2 loops in ProjectScopeTab', async () => {
    const ctx = makeContext();
    mockUseFactory.mockReturnValue(ctx);

    render(<ProjectScopeTab />);
    const optionValues = optionLabels('Default Delivery Loop');
    expect(optionValues).toEqual(expect.arrayContaining([STARTER_LOOPS.buildFeature, STARTER_LOOPS.deliverFeature]));
    expect(optionValues).toContain(`${loopName(STARTER_LOOPS.buildFeature)} · always newest (v${refVersion(STARTER_LOOPS.buildFeature)})`);

    expect(screen.getByLabelText('Slot value custom_region')).toHaveValue('eu-west-1');
    fireEvent.change(screen.getByLabelText('Custom slot key'), { target: { value: 'canary_weight' } });
    fireEvent.change(screen.getByLabelText('Custom slot value'), { target: { value: '10%' } });
    fireEvent.click(screen.getByRole('button', { name: '+ Slot' }));

    fireEvent.click(screen.getByRole('button', { name: 'Save Project Bindings' }));
    await waitFor(() => {
      expect(ctx.actions.studioActions?.updateProjectConfig).toHaveBeenCalledWith(
        'proj-1',
        expect.objectContaining({
          slotOverrides: expect.objectContaining({
            stack: 'python',
            custom_region: 'eu-west-1',
            canary_weight: '10%',
          }),
        }),
      );
    });
  });

  it('auto-switches to triggers tab on trigger selection and renders Firings Approve/Reject ledger', () => {
    const ctx = makeContext({
      selection: { ...createInitialFactoryState('intake').selection, entityKind: 'trigger', projectId: 'proj-1' },
      triggers: [{
        trigger: {
          id: 'trig-1', project_id: 'proj-1', name: 'gated-deploy', loop_ref: STARTER_LOOPS.runGithubDeploy,
          repo: 'org/payments-core', bindings: {}, firing: { kind: 'branch_merge' },
          state: 'active', approval: 'before_start', concurrency: 'serialize',
        },
        update_available: true,
        latest_version: 2,
      }],
      triggerFirings: {
        'trig-1': [{
          id: 'fir-9', received_at: '2026-12-13T11:00:00Z', source: 'github', event_payload: {},
          outcome: 'awaiting_approval', outcome_detail: 'Waiting on operator approval',
          superseded_by: 'fir-10',
        }],
      },
    });
    mockUseFactory.mockReturnValue(ctx);

    render(<ProjectIntakeWorkspace />);
    expect(ctx.actions.updateSelection).toHaveBeenCalledWith({ entityKind: null });
    expect(screen.getByText('update @2')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Firings' }));
    expect(ctx.actions.loadTriggerFirings).toHaveBeenCalledWith('trig-1');
    expect(screen.getByText('Waiting on operator approval')).toBeInTheDocument();
    expect(screen.getByText('superseded by fir-10')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Approve' }));
    expect(ctx.actions.approveTriggerFiring).toHaveBeenCalledWith('trig-1', 'fir-9');

    fireEvent.click(screen.getByRole('button', { name: 'Reject' }));
    expect(ctx.actions.rejectTriggerFiring).toHaveBeenCalledWith('trig-1', 'fir-9');
  });

  it('offers known loops and repos as select options on AutomationTriggersTab', () => {
    const ctx = makeContext();
    mockUseFactory.mockReturnValue(ctx);
    render(<AutomationTriggersTab />);
    const loops = optionLabels('Target Loop');
    expect(loops).toContain(STARTER_LOOPS.buildFeature);
    const repos = optionLabels('Repository');
    expect(repos).toContain('org/payments-core');
  });
});
