import React, { useState } from 'react';
import { JsonPane } from '../../components/shared/JsonPane';
import type { RunCycle, RunStep } from '../../core/executionTypes';
import { WebLink } from '../../components/shared/WebLink';

function parseJsonRecord(raw?: string | null): Record<string, unknown> | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? (parsed as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

function formatStepDuration(startedAt?: string | null, completedAt?: string | null): string | null {
  if (!startedAt || !completedAt) return null;
  const ms = Date.parse(completedAt) - Date.parse(startedAt);
  if (!Number.isFinite(ms) || ms < 0) return null;
  return ms < 1000 ? `${Math.round(ms)}ms` : `${(ms / 1000).toFixed(1)}s`;
}

export function buildTraceBrowserUrl(traceId: string, rawBaseUrl?: string | null): string {
  const base = (rawBaseUrl?.trim() || 'http://localhost:3002')
    .replace(/^https?:\/\/langfuse:3000/i, 'http://localhost:3002')
    .replace(/\/+$/, '');
  return `${base}/trace/${encodeURIComponent(traceId)}`;
}

function resolveTraceId(meta: Record<string, unknown> | null, step: RunStep, cycles: RunCycle[]): string | null {
  const direct = meta?.trace_id ?? meta?.traceId;
  if (typeof direct === 'string' && direct.trim()) return direct.trim();
  const cycle = cycles.find((c) => c.cycleNumber === step.cycleNumber) ?? cycles[0];
  const stateObj = parseJsonRecord(cycle?.stateJson);
  const fromCycle = stateObj?.trace_id ?? stateObj?.traceId;
  return typeof fromCycle === 'string' && fromCycle.trim() ? fromCycle.trim() : null;
}

function extractStringField(meta: Record<string, unknown> | null, primary: string, fallback: string): string | null {
  const val = meta?.[primary] ?? meta?.[fallback];
  return typeof val === 'string' ? val : null;
}

function extractNumberField(meta: Record<string, unknown> | null, primary: string, fallback: string): number | null {
  const val = meta?.[primary] ?? meta?.[fallback];
  return typeof val === 'number' ? val : null;
}

const StepTelemetryBadges: React.FC<{
  step: RunStep; zeroBasedCycles: boolean; duration: string | null;
  model: string | null; tokens: number | null; turns: number | null;
}> = ({ step, zeroBasedCycles, duration, model, tokens, turns }) => (
  <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
    <strong style={{ fontSize: 12.5 }}>{step.nodeName}</strong>
    {step.cycleNumber != null && (
      <span className="pill mono">cycle {zeroBasedCycles ? step.cycleNumber + 1 : step.cycleNumber}</span>
    )}
    {duration && <span className="pill mono">{duration}</span>}
    {model && <span className="pill mono" title="Model used for this step">{model}</span>}
    {tokens != null && (
      <span className="pill mono">
        {tokens.toLocaleString()} tok{turns != null ? ` / ${turns} turns` : ''}
      </span>
    )}
    {step.commitSha && <span className="pill mono">{step.commitSha.slice(0, 7)}</span>}
  </div>
);

const SessionStepCard: React.FC<{
  step: RunStep; cycles: RunCycle[]; zeroBasedCycles: boolean; traceBaseUrl?: string | null;
  isOpen: boolean; onToggleOutput: () => void; onRewind: (stepId: string, nodeName: string) => void;
}> = ({ step, cycles, zeroBasedCycles, traceBaseUrl, isOpen, onToggleOutput, onRewind }) => {
  const meta = parseJsonRecord(step.metadata);
  const duration = formatStepDuration(step.startedAt, step.completedAt);
  const model = extractStringField(meta, 'resolved_model', 'model');
  const tokens = extractNumberField(meta, 'total_tokens', 'tokens');
  const turns = extractNumberField(meta, 'turns', 'num_turns');
  const traceId = resolveTraceId(meta, step, cycles);

  return (
    <div style={{ border: '1px solid var(--border)', borderRadius: 8, background: 'var(--surface-subtle)', padding: '8px 11px' }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
        <StepTelemetryBadges step={step} zeroBasedCycles={zeroBasedCycles} duration={duration} model={model} tokens={tokens} turns={turns} />
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <span className="mono" style={{ color: 'var(--muted)' }}>{step.status}</span>
          {traceId && (
            <WebLink className="btn btn-sm" href={buildTraceBrowserUrl(traceId, traceBaseUrl)}>
              Open Trace ↗
            </WebLink>
          )}
          {(step.output || meta) && (
            <button type="button" className="btn btn-sm" onClick={onToggleOutput}>
              {isOpen ? 'Hide Details' : 'Output & Metadata'}
            </button>
          )}
          {step.commitSha && (
            <button type="button" className="btn btn-sm" onClick={() => onRewind(step.id, step.nodeName)}>
              Rewind
            </button>
          )}
        </div>
      </div>
      {isOpen && meta && <JsonPane title={`${step.nodeName} metadata`} value={meta} maxHeight={160} />}
      {isOpen && step.output && (
        <JsonPane title={`${step.nodeName} output`} value={step.output} maxHeight={200} />
      )}
    </div>
  );
};

export const SessionStepsTimeline: React.FC<{
  status: string;
  steps: RunStep[];
  cycles: RunCycle[];
  traceBaseUrl?: string | null;
  onRewind: (stepId: string, nodeName: string) => void;
}> = ({ status, steps, cycles, traceBaseUrl, onRewind }) => {
  const [expandedOutputs, setExpandedOutputs] = useState<Record<string, boolean>>({});
  const zeroBasedCycles = cycles.some((c) => c.cycleNumber === 0) || steps.some((s) => s.cycleNumber === 0);

  return (
    <div className="step-timeline">
      {steps.length === 0 && (
        <div className="step-row">
          <span style={{ color: 'var(--muted)' }}>No steps recorded yet ({status}).</span>
        </div>
      )}
      {steps.map((step) => (
        <SessionStepCard
          key={step.id} step={step} cycles={cycles} zeroBasedCycles={zeroBasedCycles} traceBaseUrl={traceBaseUrl}
          isOpen={Boolean(expandedOutputs[step.id])}
          onToggleOutput={() => setExpandedOutputs((prev) => ({ ...prev, [step.id]: !prev[step.id] }))}
          onRewind={onRewind}
        />
      ))}
    </div>
  );
};
