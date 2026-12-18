import React, { useMemo, useState } from 'react';
import { InfoTip } from '../../components/shared/InfoTip';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { ViewerPane } from '../../components/shared/ViewerPane';
import type { RunCycle, RunOutputChunk, RunStep } from '../../core/executionTypes';
import {
  ALL, cycleFilterIsApproximate, distinctCycles, distinctValues, fallbackToLines, selectLogLines, type LogSelection,
} from '../../core/logFilter';
import { coalesceChunks } from '../../core/logCoalesce';
import { filterViewLines, logToViewLines } from '../../core/viewLines';
import { LogTruncationNotice } from './LogTruncationNotice';

export interface RunLogsViewerProps {
  chunks: RunOutputChunk[];
  steps: RunStep[];
  cycles: RunCycle[];
  runStatus: string;
  fallbackOutput?: string | null;
  total: number | null;
  onLoadMore: () => void;
}

const FilterSelect: React.FC<{ label: string; value: string; options: Array<[string, string]>; onChange: (v: string) => void }> = (
  { label, value, options, onChange },
) => (
  <ChoiceSelect
    className="choice-select__button--tiny" label={`Filter logs by ${label}`} value={value} onChange={onChange}
    options={[{ value: ALL, label: `${label}: all` }, ...options.map(([v, text]) => ({ value: v, label: text }))]}
  />
);

function logsHeading(runStatus: string, lineCount: number): string {
  const live = runStatus === 'Running' || runStatus === 'Queued' || runStatus === 'WaitingGate';
  return live ? `Live Run Logs (${lineCount} lines)` : `Run Log History (${lineCount} lines)`;
}

export const RunLogsViewer: React.FC<RunLogsViewerProps> = ({
  chunks, steps, cycles, runStatus, fallbackOutput, total, onLoadMore,
}) => {
  const [selection, setSelection] = useState<LogSelection>({ node: ALL, stream: ALL, cycle: ALL });
  const [search, setSearch] = useState('');
  const allLines = useMemo(() => (chunks.length > 0 ? coalesceChunks(chunks) : fallbackToLines(fallbackOutput)), [chunks, fallbackOutput]);
  const viewLines = useMemo(
    () => filterViewLines(logToViewLines(selectLogLines(allLines, selection, steps)), search),
    [allLines, selection, steps, search],
  );
  const zeroBased = cycles.some((c) => c.cycleNumber === 0) || steps.some((s) => s.cycleNumber === 0);
  const set = (patch: Partial<LogSelection>) => setSelection((prev) => ({ ...prev, ...patch }));
  const nodes = distinctValues(allLines, (l) => l.node).map((n): [string, string] => [n, n]);
  const cycleOptions = distinctCycles(steps, allLines).map((n): [string, string] => [String(n), `#${zeroBased ? n + 1 : n}`]);

  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6, marginBottom: 6, flexWrap: 'wrap' }}>
        <span className="field-label" style={{ margin: 0 }}>
          {logsHeading(runStatus, allLines.length)}
          <InfoTip about="run logs" text="Everything the run's agents and tools printed. Stream: agent is what the model wrote, tool is each tool call, system is worker messages. Pop out opens a full-size view." />
        </span>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          {cycleOptions.length > 1 && <FilterSelect label="Cycle" value={selection.cycle} options={cycleOptions} onChange={(cycle) => set({ cycle })} />}
          <FilterSelect label="Step" value={selection.node} options={nodes} onChange={(node) => set({ node })} />
          <FilterSelect label="Stream" value={selection.stream} options={[['stdout', 'agent'], ['tool', 'tool'], ['stderr', 'system']]} onChange={(stream) => set({ stream })} />
          <input className="input" aria-label="Search worker logs" style={{ width: 130, padding: '3px 7px', fontSize: 11.5 }} value={search} placeholder="Search logs…" onChange={(e) => setSearch(e.target.value)} />
        </div>
      </div>
      <LogTruncationNotice loaded={chunks.length} total={total} onLoadMore={onLoadMore} />
      {cycleFilterIsApproximate(allLines, selection) && (
        <div className="cv-hint">Some older lines have no recorded cycle; they are placed by step name, so this cycle filter is approximate for them.</div>
      )}
      <ViewerPane title="Run logs" lines={viewLines} maxHeight={360} emptyText={allLines.length ? 'No log lines match the active filters.' : 'No worker output recorded for this run.'} />
    </div>
  );
};
