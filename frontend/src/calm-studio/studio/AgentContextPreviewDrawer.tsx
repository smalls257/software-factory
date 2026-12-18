import React, { useEffect, useState } from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import type { CompiledContextPreview } from '../../core/harnessTypes';
import { useFactory } from '../../state/useFactoryStore';
import { ResizableDrawer } from '../layout/ResizableDrawer';
import { ContextPreviewResult } from './ContextPreviewResult';

const PROFILE_STATUS_OPTIONS = [{ value: 'true', label: 'Active' }, { value: 'false', label: 'Paused' }];

export interface AgentContextPreviewDrawerProps {
  agentRole: string;
  description: string;
  systemPrompt: string;
  onClose: () => void;
}

export const AgentContextPreviewDrawer: React.FC<AgentContextPreviewDrawerProps> = ({
  agentRole,
  description,
  systemPrompt,
  onClose,
}) => {
  const { state, actions } = useFactory();
  const activeProject =
    state.projects.find((p) => p.id === state.selection.projectId) ?? state.projects[0] ?? null;
  const profile = state.agentProfiles.find((p) => p.role === agentRole) ?? null;

  const [taskTitle, setTaskTitle] = useState('Investigate latency regression and add focused unit tests');
  const [repo, setRepo] = useState(activeProject?.repos[0]?.repo ?? '');
  const [tokenBudget, setTokenBudget] = useState(8000);
  const [timeoutSeconds, setTimeoutSeconds] = useState<number>(profile?.timeout_seconds ?? 600);
  const [isActive, setIsActive] = useState<boolean>(profile?.is_active ?? true);

  useEffect(() => {
    setTimeoutSeconds(profile?.timeout_seconds ?? 600);
    setIsActive(profile?.is_active ?? true);
  }, [agentRole, profile?.timeout_seconds, profile?.is_active]);

  const compiling = Boolean(state.loading.context);
  const [result, setResult] = useState<CompiledContextPreview | null>(null);
  const [attempted, setAttempted] = useState(false);
  const [missingAction, setMissingAction] = useState(false);
  const compileError = missingAction
    ? 'Context preview is unavailable: the harness actions are not loaded.'
    : attempted && !compiling ? state.errors.context ?? null : null;

  const handleCompile = async () => {
    const compile = actions.harnessActions?.previewCompiledContext;
    setMissingAction(!compile);
    if (!compile) return;
    actions.clearError('context');
    setAttempted(true);
    setResult(null);
    setResult(await compile(buildCompileRequest()));
  };

  const buildCompileRequest = () => ({
    agent_role: agentRole,
    task: {
      id: `preview-${agentRole}`,
      title: taskTitle.trim() || 'Context preview task',
      description: taskTitle.trim(),
      repo: repo.trim() || undefined,
    },
    project_id: state.selection.projectId,
    token_budget: Math.max(500, tokenBudget || 8000),
    include_graph: true,
  });

  const handleSaveProfile = () => {
    void actions.upsertAgentProfile(agentRole, {
      display_name: profile?.display_name || agentRole,
      description: profile?.description || description,
      system_prompt: profile?.system_prompt || systemPrompt,
      timeout_seconds: Math.max(30, timeoutSeconds || 600),
      is_active: isActive,
      trigger_config: profile?.trigger_config ?? {},
    });
  };

  return (
    <ResizableDrawer storageKey="calm.panel.context-preview" label="Resize context preview panel">
    <aside className="detail-drawer" aria-label="Compiled context preview">
      <div className="drawer-head">
        <div>
          <h2 style={{ margin: 0, fontSize: 15 }}>Context &amp; Runtime Profile · {agentRole}</h2>
          <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 3 }}>
            Dry-run context compilation &amp; runtime scoring profile.
          </div>
        </div>
        <button type="button" className="drawer-close" aria-label="Close context preview" onClick={onClose}>×</button>
      </div>

      <div className="drawer-body">
        <div className="calm-card" style={{ padding: 12, marginBottom: 14, background: 'var(--surface-subtle)' }}>
          <div className="field-label" style={{ marginBottom: 8 }}>Runtime Scoring Profile</div>
          <div className="grid-2" style={{ marginBottom: 8 }}>
            <div>
              <label className="field-label" htmlFor="prof-timeout">Timeout (seconds)</label>
              <input id="prof-timeout" className="input mono" type="number" min={30} value={timeoutSeconds} onChange={(e) => setTimeoutSeconds(Number(e.target.value) || 600)} />
            </div>
            <div>
              <label className="field-label" htmlFor="prof-active">Profile Status</label>
              <ChoiceSelect id="prof-active" label="Profile Status" value={String(isActive)} options={PROFILE_STATUS_OPTIONS} onChange={(value) => setIsActive(value === 'true')} />
            </div>
          </div>
          <button type="button" className="btn btn-sm" style={{ width: '100%' }} onClick={handleSaveProfile}>
            Save Runtime Profile
          </button>
        </div>

        <div className="calm-card" style={{ padding: 12, marginBottom: 14 }}>
          <div className="field-label" style={{ marginBottom: 8 }}>Context Compiler Inputs</div>
          <div className="field-group" style={{ marginBottom: 8 }}>
            <label className="field-label" htmlFor="ctx-query">Task Title / Query</label>
            <input id="ctx-query" className="input" value={taskTitle} onChange={(e) => setTaskTitle(e.target.value)} />
          </div>
          <div className="grid-2" style={{ marginBottom: 8 }}>
            <div>
              <label className="field-label" htmlFor="ctx-repo">Repository</label>
              <input id="ctx-repo" className="input mono" placeholder="org/repo" value={repo} onChange={(e) => setRepo(e.target.value)} />
            </div>
            <div>
              <label className="field-label" htmlFor="ctx-budget">Token Budget</label>
              <input id="ctx-budget" className="input mono" type="number" min={500} value={tokenBudget} onChange={(e) => setTokenBudget(Number(e.target.value) || 8000)} />
            </div>
          </div>
          <button type="button" className="btn btn-primary btn-sm" style={{ width: '100%' }} disabled={compiling} onClick={() => void handleCompile()}>
            {compiling ? 'Compiling Context…' : 'Compile Context Preview'}
          </button>
        </div>

        <ContextPreviewResult compiling={compiling} error={compileError} preview={result} />
      </div>
    </aside>
    </ResizableDrawer>
  );
};
