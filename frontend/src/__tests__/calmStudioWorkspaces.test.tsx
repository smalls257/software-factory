import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { CalmTopbar } from '../calm-studio/CalmTopbar';
import { ProjectScopeTab } from '../calm-studio/intake/ProjectScopeTab';
import { SessionDetailDrawer } from '../calm-studio/sessions/SessionDetailDrawer';
import { SessionsWorkspace } from '../calm-studio/sessions/SessionsWorkspace';
import { serializeAgentDefinition, toAgentForm } from '../calm-studio/studio/agentFormSerializer';
import { DagLoopCanvas } from '../calm-studio/studio/DagLoopCanvas';
import { LoopsStudioTab } from '../calm-studio/studio/LoopsStudioTab';
import { StudioWorkspace } from '../calm-studio/studio/StudioWorkspace';
import { TypedNodeInspector } from '../calm-studio/studio/TypedNodeInspector';
import type { AgentDefinition, PinRecord } from '../core/catalogTypes';
import { createEmptyJiraIntakeFilter } from '../core/studioTypes';
import { createInitialFactoryState } from '../state/storeReducer';
import type { FactoryActions, FactoryContextValue, FactoryState } from '../state/storeTypes';
import { STARTER_ACTIONS, STARTER_LOOPS, starterLoopName } from '../core/starterLibrary';

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

function makeContext(statePatch?: Partial<FactoryState>): FactoryContextValue {
  const base = createInitialFactoryState('sessions');
  const state: FactoryState = {
    ...base,
    projects: [{
      id: 'p-pay', name: 'payments-service', description: '', status: 'Active',
      settings: '{}', jiraProjectKey: 'PAY', defaultLoopRef: STARTER_LOOPS.deliverFeature,
      slotOverrides: { stack: 'python', prod_health_url: 'https://pay.internal/health' },
      intakeFilter: createEmptyJiraIntakeFilter(),
      createdAt: '', updatedAt: '',
      repos: [{ projectId: 'p-pay', repo: 'org/payments' }],
    }],
    loops: [
      { id: 'l-macro', namespace: 'local', name: starterLoopName(STARTER_LOOPS.deliverFeature), description: 'Macro pipeline', is_active: true, latest_version: Number(STARTER_LOOPS.deliverFeature.split('@')[1]) },
      { id: 'l-obs', namespace: 'local', name: starterLoopName(STARTER_LOOPS.watchHealth), description: 'Prod observer', is_active: true, latest_version: Number(STARTER_LOOPS.watchHealth.split('@')[1]) },
    ],
    catalogNodes: [{
      id: 'cn-1', name: STARTER_ACTIONS.checkHealthUrl, version: 1, description: 'HTTP probe', tags: [], author: 'sys',
      node_type: 'action', function_ref: `factory.catalog_nodes.${STARTER_ACTIONS.checkHealthUrl}.NODE_IMPL.run`,
      reads: ['url', 'timeout_seconds'], writes: ['healthy'], operation_summary: '',
      gate_policy: 'fail_closed', is_active: true, created_at: '', updated_at: '',
    }],
    ...statePatch,
  };
  const actions = {
    switchShell: vi.fn(),
    updateSelection: vi.fn(),
    setCommandPaletteOpen: vi.fn(),
    setGoalModalOpen: vi.fn(),
    refreshLoopDetail: vi.fn().mockResolvedValue(undefined),
    approveGate: vi.fn().mockResolvedValue(true),
    rejectGate: vi.fn().mockResolvedValue(true),
    resolveAttention: vi.fn().mockResolvedValue(true),
    approveTriggerFiring: vi.fn().mockResolvedValue(true),
    rejectTriggerFiring: vi.fn().mockResolvedValue(true),
    publishLoop: vi.fn().mockResolvedValue({ name: 'published', version: 1 }),
    loadPin: vi.fn().mockResolvedValue(null),
    rewindRun: vi.fn().mockResolvedValue(null),
    cancelRun: vi.fn().mockResolvedValue(true),
    createStateField: vi.fn().mockResolvedValue(true),
    upsertAgentProfile: vi.fn().mockResolvedValue(true),
    harnessActions: {
      refreshFleetTelemetry: vi.fn().mockResolvedValue(undefined),
      queryRunsHistory: vi.fn().mockResolvedValue(undefined),
      requeueTask: vi.fn().mockResolvedValue(true),
      retryEscalatedTask: vi.fn().mockResolvedValue(true),
      releaseHeldTasks: vi.fn().mockResolvedValue(true),
      validatePinDryRun: vi.fn().mockResolvedValue(null),
      loadComparisonPin: vi.fn().mockResolvedValue(null),
      previewCompiledContext: vi.fn().mockResolvedValue(null),
    },
    studioActions: {
      setStudioSurface: vi.fn((patch) => {
        state.studioSurface = { ...state.studioSurface!, ...patch };
      }),
      openArtifactPrModal: vi.fn(),
      upsertAgentDefinition: vi.fn().mockResolvedValue(null),
      updateProjectConfig: vi.fn().mockResolvedValue(state.projects[0]),
      refreshFilteredJiraIssues: vi.fn().mockResolvedValue({ jql: 'project = "PAY"', issues: [] }),
      runJiraIssue: vi.fn().mockResolvedValue(null),
    },
  } as unknown as FactoryActions;
  return { state, actions };
}

describe('Calm Studio Sessions, Macro->Child Loop Authoring, Typed Slots, and Jira JQL', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('groups Sessions by decision priority and triggers inline Approve, Reject, and Acknowledge actions', () => {
    const ctx = makeContext({
      tasks: [
        { id: 't-gate', title: 'Stripe idempotency fix', description: '', repo: 'org/payments', loopRef: STARTER_LOOPS.buildFeature, priority: 'High', status: 'Running', projectId: 'p-pay', jiraIssueKey: 'PAY-412', createdAt: '', updatedAt: '', createdBy: 'op' },
        { id: 't-obs', title: 'Health probe', description: '', repo: 'observer/none', loopRef: STARTER_LOOPS.watchHealth, priority: 'Normal', status: 'Running', projectId: 'p-pay', createdAt: '', updatedAt: '', createdBy: 'op' },
      ],
      runs: [
        { id: 'run-gate-1', taskId: 't-gate', status: 'WaitingGate', attempt: 1, startedAt: '', steps: [] },
        { id: 'run-obs-1', taskId: 't-obs', status: 'Running', attempt: 1, startedAt: '', steps: [] },
      ],
      attention: [
        { id: 'att-9', runId: '', taskId: 't-obs', node: 'ask_for_help', eventType: 'AlertRaised', message: 'Checkout latency p99 > 850ms', resolved: false, createdAt: '' },
      ],
    });
    mockUseFactory.mockReturnValue(ctx);

    render(<SessionsWorkspace />);
    expect(screen.getByText('Needs Your Decision (2)')).toBeInTheDocument();
    expect(screen.getByText('Prod Observers (Read-Only) (1)')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Approve' }));
    expect(ctx.actions.approveGate).toHaveBeenCalledWith('run-gate-1');

    fireEvent.click(screen.getByRole('button', { name: 'Reject' }));
    expect(ctx.actions.rejectGate).toHaveBeenCalledWith('run-gate-1');

    fireEvent.click(screen.getByRole('button', { name: 'Acknowledge' }));
    expect(ctx.actions.resolveAttention).toHaveBeenCalledWith('att-9');
  });

  it('drills from MacroLifecycleView stage into Child Loop DAG and opens Git PR modal', async () => {
    const ctx = makeContext();
    mockUseFactory.mockReturnValue(ctx);

    render(<LoopsStudioTab />);
    expect(screen.getByText('1. Discovery')).toBeInTheDocument();
    expect(screen.getByText('4. Observe')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Publish + Open Git PR' }));
    await waitFor(() => expect(ctx.actions.studioActions?.openArtifactPrModal).toHaveBeenCalledWith(
      expect.objectContaining({ path: `loops/${starterLoopName(STARTER_LOOPS.deliverFeature)}.json` }),
    ));

    const openButtons = screen.getAllByRole('button', { name: 'Open Child Loop →' });
    fireEvent.click(openButtons[3]);
    expect(ctx.actions.studioActions?.setStudioSurface).toHaveBeenCalledWith(
      expect.objectContaining({
        loopBreadcrumbs: [expect.objectContaining({ loopName: starterLoopName(STARTER_LOOPS.deliverFeature), stageTitle: '4. Observe' })],
      }),
    );
  });

  it('binds one-click project value in TypedNodeInspector and displays Git implementation path', () => {
    const onPatchNode = vi.fn();
    const ctx = makeContext();

    render(
      <TypedNodeInspector
        draft={{ name: starterLoopName(STARTER_LOOPS.watchHealth), version: 2, description: '', executionMode: 'observer', maxCycles: 1, outputs: ['error'], isMacro: false, phases: [], nodes: [], edges: [] }}
        selectedNode={{ id: 'probe', kind: 'action', ref: `${STARTER_ACTIONS.checkHealthUrl}@1`, params: {}, x: 60, y: 120 }}
        selectedEdge={null}
        catalogNodes={ctx.state.catalogNodes}
        agentDefinitions={[]}
        tools={[]}
        stateFields={[]}
        childLoopVersion={null}
        projectSlotKeys={['prod_health_url', 'stack']}
        onPatchNode={onPatchNode}
        onRemoveNode={vi.fn()}
        onPatchEdge={vi.fn()}
        onRemoveEdge={vi.fn()}
        onPatchLoopMeta={vi.fn()}
        onOpenChildLoop={vi.fn()}
      />,
    );

    expect(screen.getByText(`factory/catalog_nodes/${STARTER_ACTIONS.checkHealthUrl}.py`)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Use the project value/ }));
    expect(onPatchNode).toHaveBeenCalledWith('probe', { params: { url: '${prod_health_url}' } });
  });

  it('updates live Sub-task JQL preview and saves project config in ProjectScopeTab', () => {
    const ctx = makeContext();
    mockUseFactory.mockReturnValue(ctx);

    render(<ProjectScopeTab />);
    fireEvent.click(screen.getByRole('button', { name: 'Sub-task' }));
    fireEvent.click(screen.getByRole('button', { name: 'Ready for Dev' }));
    fireEvent.change(screen.getByLabelText('Parent Epic Key'), { target: { value: 'PAY-400' } });

    expect(screen.getByTestId('live-jql-preview')).toHaveTextContent(
      'project = "PAY" AND issuetype in ("Sub-task") AND status in ("Ready for Dev") AND parent = "PAY-400" ORDER BY created DESC',
    );

    fireEvent.click(screen.getByRole('button', { name: 'Save Project Bindings' }));
    expect(ctx.actions.studioActions?.updateProjectConfig).toHaveBeenCalledWith(
      'p-pay',
      expect.objectContaining({
        jiraProjectKey: 'PAY',
        intakeFilter: expect.objectContaining({ issueTypes: ['Sub-task'], parentEpic: 'PAY-400' }),
      }),
    );

    const serializedAgent = serializeAgentDefinition({
      name: 'reviewer', version: 1, description: 'PR reviewer', providerId: 'local-host', modelId: 'coder-32b',
      readonly: true,
      skills: ['pr-security'], prompts: [], mcpServers: ['repo-mcp'], plugins: [],
      systemPrompt: 'Review diff', taskTemplate: '{{ task }}',
    });
    expect(serializedAgent.execution_environment?.readonly).toEqual(['.']);
    expect(serializedAgent.model_binding).toEqual({
      provider_id: 'local-host',
      provider: 'local-host',
      model: 'coder-32b',
    });
  });

  it('preserves scoped readonlyPaths, unix_user, max_retries, pi_extension, submit_tool, params, and output_contract on agent save', () => {
    const existingCoder: AgentDefinition = {
      namespace: 'local',
      name: 'coder',
      version: 2,
      description: 'Implementation agent',
      prompt: { system: 'Write clean code', task_template: '{{ task }}', role_tag: 'impl' },
      params: [{ name: 'target_dir', type: 'string' }],
      model_binding: { provider_id: 'local-host', model: 'coder-32b', temperature: 0.1 },
      skills: {
        pi_extension: 'factory_coder_ext',
        submit_tool: 'submit_patch',
        names: ['tdd-loop'],
      },
      output_contract: { required: ['commit_sha'] },
      execution_environment: {
        sandbox_mode: 'docker',
        container_image: 'software-factory-sandbox-${stack}:latest',
        readonly: ['tests/'],
        unix_user: 'sandbox',
        max_retries: 2,
      },
      derived_from: { seed: 'builtin' },
      is_active: true,
    };

    const form = toAgentForm(existingCoder, []);
    expect(form.readonly).toBe(false);
    expect(form.readonlyPaths).toEqual(['tests/']);

    const saved = serializeAgentDefinition({ ...form, skills: ['tdd-loop', 'clean-diff'] }, existingCoder);
    expect(saved.execution_environment).toEqual({
      readonly: ['tests/'],
      unix_user: 'sandbox',
      max_retries: 2,
    });
    expect(saved.skills).toMatchObject({
      pi_extension: 'factory_coder_ext',
      submit_tool: 'submit_patch',
      names: ['tdd-loop', 'clean-diff'],
    });
    expect(saved.params).toEqual([{ name: 'target_dir', type: 'string' }]);
    expect(saved.output_contract).toEqual({ required: ['commit_sha'] });
    expect(saved.model_binding).toMatchObject({
      provider_id: 'local-host',
      provider: 'local-host',
      model: 'coder-32b',
      temperature: 0.1,
    });
  });

  it('shows why a Failed task with no run could not start, and nothing extra when no reason is recorded', () => {
    const base = { description: '', repo: 'org/payments', loopRef: STARTER_LOOPS.buildFeature, priority: 'Normal' as const, status: 'Failed' as const, projectId: 'p-pay', createdAt: '', updatedAt: '', createdBy: 'op' };
    mockUseFactory.mockReturnValue(makeContext({
      tasks: [
        { ...base, id: 't-why', title: 'Unpinnable task', failureReason: "agent 'coder' declares no model" },
        { ...base, id: 't-legacy', title: 'Legacy failure' },
      ],
    }));

    render(<SessionsWorkspace />);
    expect(screen.getByText('Failed to Start (1)')).toBeInTheDocument();
    expect(screen.getByText("agent 'coder' declares no model")).toBeInTheDocument();
    expect(screen.getByText('Unpinnable task')).toBeInTheDocument();
    expect(screen.queryByText('Legacy failure')).not.toBeInTheDocument();
  });

  it('shows no Failed to Start card when no failed task carries a reason', () => {
    mockUseFactory.mockReturnValue(makeContext({ tasks: [], runs: [] }));
    render(<SessionsWorkspace />);
    expect(screen.queryByText(/Failed to Start/)).not.toBeInTheDocument();
  });

  it('separates Failed runs, surfaces awaiting_approval trigger firings, shows held tasks, and reports truthful topbar health', () => {
    const ctx = makeContext({
      orchestratorHealth: { status: 'degraded' },
      tasks: [
        { id: 't-fail', title: 'Migration rollback', description: '', repo: 'org/payments', loopRef: STARTER_LOOPS.buildFeature, priority: 'High', status: 'Failed', projectId: 'p-pay', createdAt: '', updatedAt: '', createdBy: 'op' },
        { id: 't-hold', title: 'Deferred schema drop', description: '', repo: 'org/payments', loopRef: STARTER_LOOPS.buildFeature, priority: 'Normal', status: 'Hold', projectId: 'p-pay', createdAt: '', updatedAt: '', createdBy: 'op' },
      ],
      runs: [
        {
          id: 'run-fail-1', taskId: 't-fail', status: 'Failed', attempt: 1, startedAt: '',
          terminationReason: 'MaxCyclesExceeded', failureReason: { reason: 'Unit tests failed in billing' }, steps: [],
        },
      ],
      triggers: [
        {
          trigger: {
            id: 'trig-1', project_id: 'p-pay', name: 'Deploy Webhook', loop_ref: STARTER_LOOPS.runGithubDeploy,
            repo: 'org/payments', bindings: {}, firing: { kind: 'alert_webhook' },
            state: 'active', approval: 'before_start', concurrency: 'serialize',
          },
          last_firing: {
            id: 'fire-77', received_at: '', source: 'webhook', event_payload: {},
            outcome: 'awaiting_approval', outcome_detail: 'Prod deploy queued',
          },
        },
      ],
    });
    mockUseFactory.mockReturnValue(ctx);

    render(
      <>
        <CalmTopbar decisionCount={1} runningCount={0} observerCount={0} />
        <SessionsWorkspace />
      </>,
    );

    const statusPill = screen.getByRole('status', { name: 'Workspace health summary' });
    expect(statusPill).toHaveTextContent('1 need your decision · 0 running');
    expect(statusPill).toHaveTextContent('orchestrator degraded');

    expect(screen.getByText('Failed & Cancelled (1)')).toBeInTheDocument();
    expect(screen.queryByText(/MaxCyclesExceeded: Unit tests failed in billing/)).toBeNull();
    fireEvent.click(within(screen.getByRole('region', { name: 'Failed & Cancelled' })).getByRole('button', { name: 'Details' }));
    expect(screen.getByText(/MaxCyclesExceeded: Unit tests failed in billing/)).toBeInTheDocument();
    expect(screen.getByText('Needs Your Decision (1)')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Approve' }));
    expect(ctx.actions.approveTriggerFiring).toHaveBeenCalledWith('trig-1', 'fire-77');

    fireEvent.click(screen.getByRole('button', { name: 'Release Held Tasks' }));
    expect(ctx.actions.harnessActions?.releaseHeldTasks).toHaveBeenCalledWith('p-pay');
  });

  it('renders enriched SessionDetailDrawer overview with trace link, post-mortem actions, recipe link and recipe diff', () => {
    const basePin: PinRecord = {
      id: 'pin-new', namespace: 'local', loop_version_id: 'lv-2', loop_name: starterLoopName(STARTER_LOOPS.buildFeature), loop_version: 2,
      bound_params: { stack: 'python' }, content_hash: 'abcdef1234567890',
      closure: { nodes: [{ ref: 'coder@2', kind: 'agent', name: 'coder', version: 2 }], edges: [] },
    };
    const oldPin: PinRecord = {
      id: 'pin-old', namespace: 'local', loop_version_id: 'lv-1', loop_name: starterLoopName(STARTER_LOOPS.buildFeature), loop_version: 1,
      bound_params: { stack: 'node' }, content_hash: '1111112222223333',
      closure: { nodes: [{ ref: 'coder@1', kind: 'agent', name: 'coder', version: 1 }], edges: [] },
    };

    const ctx = makeContext({
      selection: {
        projectId: 'p-pay', runId: 'run-fail-9', loopName: null, loopVersion: null,
        entityKind: null, entityId: null,
      },
      selectedPin: basePin,
      tasks: [{
        id: 't-9', title: 'Fix ledger rounding', description: 'Fix rounding edge case',
        repo: 'org/payments', loopRef: STARTER_LOOPS.buildFeature, priority: 'High', status: 'Failed',
        projectId: 'p-pay', createdAt: '', updatedAt: '', createdBy: 'op',
      }],
      runs: [{
        id: 'run-fail-9', taskId: 't-9', status: 'Failed', attempt: 1, pinId: 'pin-new',
        error: 'AssertionError in ledger test', startedAt: '2026-12-13T10:00:00Z', steps: [],
      }],
      selectedRunSteps: [{
        id: 'st-1', runId: 'run-fail-9', nodeName: 'coder', status: 'Completed',
        startedAt: '2026-12-13T10:00:00Z', completedAt: '2026-12-13T10:00:12Z', commitSha: '9a8b7c6d5e',
        metadata: JSON.stringify({ resolved_model: 'coder-32b', total_tokens: 4200, turns: 5, trace_id: 'tr-555' }),
      }],
    });
    ctx.state.hubSurface = {
      ...ctx.state.hubSurface!,
      observability: {
        log_level: 'INFO', log_format: 'json', log_to_file: false, log_file_path: '',
        log_retention_days: 7, langfuse_enabled: true, langfuse_base_url: 'http://langfuse:3000',
        langfuse_public_key_secret: '', langfuse_secret_key_secret: '',
      },
    };
    ctx.state.studioSurface = { ...ctx.state.studioSurface!, comparePin: oldPin };
    mockUseFactory.mockReturnValue(ctx);

    render(<SessionDetailDrawer />);
    expect(screen.getByText('Execution Steps')).toBeInTheDocument();
    expect(screen.getByText('Loop Recipe')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'About Loop Recipe' })).toHaveAccessibleDescription(/locked to when it started/);
    expect(screen.getByText('12.0s')).toBeInTheDocument();
    expect(screen.getByText('coder-32b')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open Trace ↗' })).toHaveAttribute(
      'href',
      'http://localhost:3002/trace/tr-555',
    );

    expect(screen.getByLabelText('Pin diff summary')).toHaveTextContent('coder: @1→@2');

    fireEvent.click(screen.getByRole('button', { name: 'Continue Saved Work' }));
    expect(ctx.actions.harnessActions?.requeueTask).toHaveBeenCalledWith('t-9', 'SavedWork');
    fireEvent.click(screen.getByRole('button', { name: 'Start Over from Main' }));
    expect(ctx.actions.harnessActions?.requeueTask).toHaveBeenCalledWith('t-9', 'Main');

    fireEvent.click(screen.getByRole('button', { name: 'Replay with Tweaks…' }));
    expect(ctx.actions.setGoalModalOpen).toHaveBeenCalledWith(true);

    fireEvent.click(screen.getByRole('button', { name: 'Open in Studio' }));
    expect(ctx.actions.updateSelection).toHaveBeenCalledWith({ loopName: starterLoopName(STARTER_LOOPS.buildFeature), loopVersion: 2 });
    expect(ctx.actions.switchShell).toHaveBeenCalledWith('studio');
  });

  it('deduplicates DagLoopCanvas palette clicks, uses v2 child loop refs, routes entityKind=agent, and registers state fields', async () => {
    const onUpdateDraft = vi.fn();
    const onSelectNode = vi.fn();
    const ctx = makeContext({
      selection: {
        projectId: 'p-pay', runId: null, loopName: null, loopVersion: null,
        entityKind: 'agent', entityId: 'reviewer',
      },
      agentDefinitions: [
        {
          namespace: 'local', name: 'coder', version: 1, description: '', prompt: null, params: null,
          model_binding: null, skills: null, output_contract: null, execution_environment: null,
          derived_from: null, is_active: true,
        },
        {
          namespace: 'local', name: 'reviewer', version: 2, description: 'Reviewer', prompt: null, params: null,
          model_binding: null, skills: null, output_contract: null, execution_environment: { readonly: true },
          derived_from: null, is_active: true,
        },
      ],
    });
    mockUseFactory.mockReturnValue(ctx);

    render(
      <DagLoopCanvas
        draft={{
          name: 'custom_dag', version: 1, description: '', executionMode: 'standard',
          maxCycles: 1, outputs: ['error'], isMacro: false, phases: [],
          nodes: [{ id: 'probe_existing', kind: 'action', ref: `${STARTER_ACTIONS.checkHealthUrl}@1`, params: {}, x: 80, y: 100 }],
          edges: [],
        }}
        loops={ctx.state.loops}
        agents={[]}
        catalogNodes={ctx.state.catalogNodes}
        selectedNodeId={null}
        selectedEdgeId={null}
        onSelectNode={onSelectNode}
        onSelectEdge={vi.fn()}
        onUpdateDraft={onUpdateDraft}
        inspector={<div />}
      />,
    );

    expect(screen.getByRole('button', { name: new RegExp(`\\+ ${STARTER_LOOPS.watchHealth}`) })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`\\+ ${STARTER_ACTIONS.checkHealthUrl}`) }));
    expect(onUpdateDraft).not.toHaveBeenCalled();
    expect(onSelectNode).toHaveBeenCalledWith('probe_existing');

    render(<StudioWorkspace />);
    expect(ctx.actions.studioActions?.setStudioSurface).toHaveBeenCalledWith(
      expect.objectContaining({ studioTab: 'agents', agentDraftName: 'reviewer' }),
    );
    expect(ctx.actions.updateSelection).toHaveBeenCalledWith({ entityKind: null });

    fireEvent.click(screen.getByRole('button', { name: /State Fields \(0\)/ }));
    fireEvent.change(screen.getByLabelText('State field name'), { target: { value: 'deploy_verified' } });
    fireEvent.click(screen.getByRole('button', { name: '+ Register State Field' }));
    await vi.waitFor(() => {
      expect(ctx.actions.createStateField).toHaveBeenCalledWith({
        name: 'deploy_verified',
        field_type: 'string',
        description: undefined,
      });
      expect(screen.getByLabelText('State field name')).toHaveValue('');
    });
  });
});
