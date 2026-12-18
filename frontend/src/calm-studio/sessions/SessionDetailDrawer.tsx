import React, { useEffect, useState } from 'react';
import { GateActionBar } from '../../components/shared/GateActionBar';
import { FieldHeading } from '../../components/shared/InfoTip';
import { PinRecipeCard } from '../../components/shared/PinRecipeCard';
import type { AttentionItem, FactoryTask, PrSummary, RerunStart, Run } from '../../core/executionTypes';
import { describeAttention } from '../../core/attentionLabel';
import { useFactory } from '../../state/useFactoryStore';
import { SessionCyclesTreePane } from './SessionCyclesTreePane';
import { extractRunFailureSummary } from './SessionPriorityGroup';
import { KeptSandboxCard } from './KeptSandboxCard';
import { RunLogsViewer } from './RunLogsViewer';
import { RunFailureCard } from './RunFailureCard';
import { SessionDetailHeader } from './SessionDrawerHeader';
import { SessionStepsTimeline } from './SessionStepsTimeline';
import { SessionTechnicalDetails } from './SessionTechnicalDetails';
import { WebLink } from '../../components/shared/WebLink';

export interface SessionDetailDrawerProps {
  pinned?: boolean;
  onTogglePin?: () => void;
}

function isTerminalStatus(status: string): boolean {
  return status === 'Completed' || status === 'Failed' || status === 'Cancelled';
}

const PrAndControlCard: React.FC<{ run: Run; prSummary: PrSummary | null; onCancel: () => void }> = ({
  run, prSummary, onCancel,
}) => {
  const canCancel = !isTerminalStatus(run.status);
  if (!run.prUrl && !prSummary && !canCancel) return null;
  return (
    <div className="calm-card" style={{ marginBottom: 14, display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
      <div>
        {run.prUrl ? (
          <WebLink href={run.prUrl} className="mono" style={{ color: 'var(--accent)' }}>
            {prSummary?.title || run.prUrl}
          </WebLink>
        ) : (
          <span style={{ fontSize: 12.5, color: 'var(--muted)' }}>No Pull Request opened yet</span>
        )}
        {prSummary && (
          <div className="mono" style={{ fontSize: 11, color: 'var(--muted)', marginTop: 3 }}>
            +{prSummary.additions} / -{prSummary.deletions} ({prSummary.changedFiles} files)
          </div>
        )}
      </div>
      {canCancel && <button type="button" className="btn btn-danger btn-sm" onClick={onCancel}>Cancel Session</button>}
    </div>
  );
};

const AttentionBanner: React.FC<{ item: AttentionItem | null; onAck: (id: string) => void }> = ({ item, onAck }) => {
  if (!item) return null;
  return (
    <div className="calm-card" style={{ background: 'var(--warn-soft)', marginBottom: 14 }}>
      <div style={{ fontWeight: 600, marginBottom: 4 }} title={item.eventType}>{describeAttention(item.eventType, item.node)}</div>
      <p style={{ margin: '0 0 10px', fontSize: 13 }}>{item.message}</p>
      <button type="button" className="btn btn-primary btn-sm" onClick={() => onAck(item.id)}>Acknowledge Alert</button>
    </div>
  );
};

function buildReplayPresetFromTask(task: FactoryTask | null) {
  return {
    project: task?.projectId ?? undefined,
    repo: task?.repo,
    loopRef: task?.loopRef ?? undefined,
    taskText: task?.description || task?.title,
    paramsJson: task?.loopParamsJson ? JSON.stringify(task.loopParamsJson, null, 2) : undefined,
  };
}

const SessionActionControls: React.FC<{
  run: Run; showRetryEscalation: boolean; failureText: string | null;
  onRequeue: (startFrom: RerunStart) => void; onRetryEscalation: () => void; onReplay: () => void;
}> = ({ run, showRetryEscalation, failureText, onRequeue, onRetryEscalation, onReplay }) => (
  <>
    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 14 }}>
      <button type="button" className="btn btn-sm" title="Rerun the task on top of the work its last run pushed" onClick={() => onRequeue('SavedWork')}>Continue Saved Work</button>
      <button type="button" className="btn btn-sm" title="Rerun the task from main. Its first push replaces any saved work" onClick={() => onRequeue('Main')}>Start Over from Main</button>
      {showRetryEscalation && <button type="button" className="btn btn-sm" onClick={onRetryEscalation}>Retry Escalation</button>}
      <button type="button" className="btn btn-sm" onClick={onReplay}>Replay with Tweaks…</button>
    </div>
    {failureText && <RunFailureCard run={run} rawText={failureText} />}
    {run.status === 'WaitingGate' && (
      <div style={{ marginBottom: 14 }}>
        <FieldHeading label="Human Gate Decision" tip="The run is paused here until a person approves or rejects it." />
        <GateActionBar runId={run.id} />
      </div>
    )}
  </>
);

type FactoryStoreState = ReturnType<typeof useFactory>['state'];

function resolveActiveRun(state: FactoryStoreState, runId: string | null): Run | null {
  if (!runId) return null;
  if (state.selectedRun?.id === runId) return state.selectedRun;
  return state.runs.find((r) => r.id === runId) ?? null;
}

function deriveSessionViewContext(state: FactoryStoreState, run: Run) {
  const task = run.task ?? state.tasks.find((t) => t.id === run.taskId) ?? null;
  const steps = state.selectedRunSteps.length > 0 ? state.selectedRunSteps : (run.steps ?? []);
  const matchingAttention = state.attention.find((a) => !a.resolved && a.runId === run.id) ?? null;
  const matchedPin = run.pinId && state.selectedPin?.id === run.pinId ? state.selectedPin : null;
  const hasFailure = run.status === 'Failed' || run.status === 'Cancelled' || Boolean(run.error || run.failureReason);
  const failureText = hasFailure ? extractRunFailureSummary(run) : null;
  const showRetryEscalation = hasFailure || Boolean(matchingAttention);
  return { task, steps, matchingAttention, matchedPin, failureText, showRetryEscalation };
}

export const SessionDetailDrawer: React.FC<SessionDetailDrawerProps> = ({ pinned = false, onTogglePin }) => {
  const { state, actions } = useFactory();
  const [comparePinId, setComparePinId] = useState('');
  const runId = state.selection.runId;
  const run = resolveActiveRun(state, runId);

  useEffect(() => {
    setComparePinId('');
    actions.studioActions?.setStudioSurface({ comparePin: null });
    if (run?.pinId) void actions.loadPin(run.pinId);
  }, [run?.id, run?.pinId]);

  if (!run) return null;

  const { task, steps, matchingAttention, matchedPin, failureText, showRetryEscalation } = deriveSessionViewContext(state, run);

  const handleSelectComparePin = (pinId: string) => {
    setComparePinId(pinId);
    if (!pinId) { actions.studioActions?.setStudioSurface({ comparePin: null }); return; }
    void actions.harnessActions?.loadComparisonPin?.(pinId);
  };

  return (
    <aside className="detail-drawer" aria-label="Session detail">
      <SessionDetailHeader run={run} task={task} pinned={pinned} onTogglePin={onTogglePin} onClose={() => actions.updateSelection({ runId: null })} />
      <div className="drawer-body">
        <SessionTechnicalDetails run={run} pinHash={matchedPin?.content_hash ?? run.pinContentHash ?? null} />
        <SessionActionControls
          run={run} showRetryEscalation={showRetryEscalation} failureText={failureText}
          onRequeue={(startFrom) => void actions.harnessActions?.requeueTask?.(run.taskId, startFrom)}
          onRetryEscalation={() => void actions.harnessActions?.retryEscalatedTask?.(run.taskId)}
          onReplay={() => { actions.studioActions?.setStudioSurface({ replayPreset: buildReplayPresetFromTask(task) }); actions.setGoalModalOpen(true); }}
        />
        <KeptSandboxCard run={run} onRelease={(id) => actions.releaseKeptSandbox(id)} />
        <AttentionBanner item={matchingAttention} onAck={(id) => void actions.resolveAttention(id)} />
        <PrAndControlCard run={run} prSummary={state.selectedRunPrSummary} onCancel={() => void actions.cancelRun(run.id)} />

        <FieldHeading label="Execution Steps" tip="Each node the run executed, in order, with its time, model and token use. Rewind restarts the run from a chosen step." />
        <SessionStepsTimeline
          status={run.status} steps={steps} cycles={state.selectedRunCycles}
          traceBaseUrl={state.hubSurface?.observability?.langfuse_base_url}
          onRewind={(s, n) => void actions.rewindRun(run.id, s, n)}
        />

        <FieldHeading label="Loop Recipe" tip="The exact loop and node versions this run was locked to when it started. Editing the loop later does not change a run that already started." />
        <div style={{ marginBottom: 14 }}>
          <PinRecipeCard
            pin={matchedPin} loopRef={task?.loopRef ?? null} comparePin={state.studioSurface?.comparePin ?? null}
            onOpenInStudio={(loopName, loopVersion) => { actions.updateSelection({ loopName, loopVersion }); actions.switchShell('studio'); }}
          />
        </div>

        <SessionCyclesTreePane
          currentRun={run} allRuns={state.runs} cycles={state.selectedRunCycles} runTree={state.selectedRunTree}
          comparePinId={comparePinId} onSelectComparePin={handleSelectComparePin}
          onSelectRun={(id) => actions.updateSelection({ runId: id })}
        />

        <RunLogsViewer
          chunks={state.selectedRunOutput} steps={steps} cycles={state.selectedRunCycles}
          runStatus={run.status} fallbackOutput={run.agentOutput}
          total={state.selectedRunOutputTotal}
          onLoadMore={() => void actions.loadMoreRunOutput(run.id, state.selectedRunOutput)}
        />
      </div>
    </aside>
  );
};
