import { describeOutcome } from '../../core/runOutcome';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import React, { useState } from 'react';
import { FieldHeading, InfoTip } from '../../components/shared/InfoTip';
import { JsonPane } from '../../components/shared/JsonPane';
import type { Run, RunCycle, RunTreeNode } from '../../core/executionTypes';

function comparisonOptions(comparableRuns: Run[]) {
  const runChoices = comparableRuns.map((r) => ({
    value: r.pinId!,
    label: `${r.task?.title || `Session ${r.id.slice(0, 8)}`} · ${r.status} · run ${r.id.slice(0, 8)}`,
  }));
  return [{ value: '', label: '(no comparison selected)' }, ...runChoices];
}

const RunHierarchyBranch: React.FC<{
  node: RunTreeNode;
  activeRunId: string;
  depth: number;
  onSelectRun: (runId: string) => void;
}> = ({ node, activeRunId, depth, onSelectRun }) => {
  const isCurrent = node.run.id === activeRunId;
  return (
    <div style={{ marginLeft: depth * 12 }}>
      <button
        type="button"
        className="palette-chip"
        style={{
          marginBottom: 4,
          borderColor: isCurrent ? 'var(--accent)' : undefined,
          background: isCurrent ? 'var(--accent-soft)' : undefined,
        }}
        onClick={() => onSelectRun(node.run.id)}
      >
        <span className="mono">
          {depth > 0 ? '↳ ' : ''}
          {node.run.task?.loopRef || node.run.task?.title || node.run.id.slice(0, 8)} ({node.run.id.slice(0, 8)})
        </span>
        <span className={`pill${node.run.status === 'Failed' ? ' pill--danger' : ''}`}>
          {node.run.status}
        </span>
      </button>
      {node.children.map((child) => (
        <RunHierarchyBranch
          key={child.run.id}
          node={child}
          activeRunId={activeRunId}
          depth={depth + 1}
          onSelectRun={onSelectRun}
        />
      ))}
    </div>
  );
};

export interface SessionCyclesTreePaneProps {
  currentRun: Run;
  allRuns: Run[];
  cycles: RunCycle[];
  runTree: RunTreeNode | null;
  comparePinId: string;
  onSelectComparePin: (pinId: string) => void;
  onSelectRun: (runId: string) => void;
}

export const SessionCyclesTreePane: React.FC<SessionCyclesTreePaneProps> = ({
  currentRun,
  allRuns,
  cycles,
  runTree,
  comparePinId,
  onSelectComparePin,
  onSelectRun,
}) => {
  const [openCycleStates, setOpenCycleStates] = useState<Record<number, boolean>>({});

  const comparableRuns = allRuns.filter(
    (r) => Boolean(r.pinId) && r.id !== currentRun.id && r.pinId !== currentRun.pinId,
  );
  const hasTree = Boolean(runTree && (runTree.children.length > 0 || runTree.run.id !== currentRun.id));

  return (
    <div>
      {comparableRuns.length > 0 && currentRun.pinId && (
        <div className="field-group" style={{ marginBottom: 12 }}>
          <label className="field-label" htmlFor="compare-pin-select">
            Compare Recipe With Another Run
            <InfoTip about="comparing recipes" text="Pick another run to see which params and node versions differ from this run's recipe. The differences show in the Loop Recipe card." />
          </label>
          <ChoiceSelect
            id="compare-pin-select"
            label="Compare Recipe With Another Run"
            value={comparePinId}
            options={comparisonOptions(comparableRuns)}
            onChange={onSelectComparePin}
          />
        </div>
      )}

      {cycles.length > 0 && (
        <div style={{ marginBottom: 16 }}>
          <FieldHeading label={`Execution Cycles (${cycles.length})`} tip="One cycle is one pass through the loop. A run repeats cycles until its work passes the checks or it reaches its cycle limit." />
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {cycles.map((cycle) => {
              const zeroBased = cycles.some((c) => c.cycleNumber === 0);
              const displayCycle = zeroBased ? cycle.cycleNumber + 1 : cycle.cycleNumber;
              const expanded = Boolean(openCycleStates[cycle.cycleNumber]);
              return (
                <div
                  key={cycle.cycleNumber}
                  style={{
                    border: '1px solid var(--border)',
                    borderRadius: 8,
                    padding: '8px 10px',
                    background: 'var(--surface-subtle)',
                    fontSize: 12,
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                      <strong>Cycle #{displayCycle}</strong>
                      <span className="pill mono">{cycle.status}</span>
                      {cycle.convergenceMetric && (
                        <span className="pill pill--accent mono">
                          {cycle.convergenceMetric}: {cycle.convergenceValue ?? '—'}
                        </span>
                      )}
                      {cycle.terminationReason && <span className="pill" title={`Engine code: ${cycle.terminationReason}`}>{describeOutcome(cycle.terminationReason)?.headline}</span>}
                      {cycle.droppedEvents > 0 && (
                        <span className="pill pill--warn">{cycle.droppedEvents} dropped</span>
                      )}
                    </div>
                    {cycle.stateJson && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() =>
                          setOpenCycleStates((prev) => ({
                            ...prev,
                            [cycle.cycleNumber]: !prev[cycle.cycleNumber],
                          }))
                        }
                      >
                        {expanded ? 'Hide State' : 'State JSON'}
                      </button>
                    )}
                  </div>
                  {expanded && cycle.stateJson && (
                    <JsonPane title={`Cycle #${displayCycle} state`} value={cycle.stateJson} maxHeight={220} />
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {hasTree && runTree && (
        <div style={{ marginBottom: 16 }}>
          <FieldHeading label="Parent and Child Runs" tip="Runs this run's loop started (child loops), and the run that started this one. Click a run to open it." />
          <RunHierarchyBranch
            node={runTree}
            activeRunId={currentRun.id}
            depth={0}
            onSelectRun={onSelectRun}
          />
        </div>
      )}
    </div>
  );
};
