import type { LogLine } from './logCoalesce';

export interface LogSelection {
  node: string;
  stream: string;
  cycle: string;
}

export const ALL = 'all';

export interface StepRef {
  nodeName: string;
  cycleNumber?: number | null;
}

/** Chunks carry only a node name, so a cycle's logs are the logs of the nodes that ran in it. */
export function nodesOfCycle(steps: StepRef[], cycle: string): Set<string> | null {
  if (cycle === ALL) return null;
  const nodes = steps.filter((s) => String(s.cycleNumber) === cycle).map((s) => s.nodeName);
  return new Set(nodes);
}

export function selectLogLines(lines: LogLine[], selection: LogSelection, steps: StepRef[]): LogLine[] {
  const cycleNodes = nodesOfCycle(steps, selection.cycle);
  return lines.filter((l) =>
    (selection.node === ALL || l.node === selection.node)
    && (selection.stream === ALL || l.stream === selection.stream)
    && inCycle(l, selection.cycle, cycleNodes));
}

/** A recorded cycle is authoritative; only rows stored before cycles were recorded fall back to step to node. */
function inCycle(line: LogLine, cycle: string, cycleNodes: Set<string> | null): boolean {
  if (cycle === ALL) return true;
  return line.cycle !== null ? String(line.cycle) === cycle : Boolean(cycleNodes?.has(line.node));
}

/** True when a cycle filter is active and some matching lines were placed by node name, not by a recorded cycle. */
export function cycleFilterIsApproximate(lines: LogLine[], selection: LogSelection): boolean {
  return selection.cycle !== ALL && lines.some((l) => l.cycle === null);
}

export function distinctCycles(steps: StepRef[], lines: LogLine[] = []): number[] {
  const numbers = [...steps.map((s) => s.cycleNumber), ...lines.map((l) => l.cycle)].filter((n): n is number => typeof n === 'number');
  return Array.from(new Set(numbers)).sort((a, b) => a - b);
}

export function distinctValues(lines: LogLine[], pick: (l: LogLine) => string): string[] {
  return Array.from(new Set(lines.map(pick).filter(Boolean)));
}

/** Pre-transcript runs only have the flat agentOutput string; show it as one stream. */
export function fallbackToLines(output: string | null | undefined): LogLine[] {
  if (!output) return [];
  return output.split('\n').map((text, i) => ({ seq: i + 1, stream: 'stdout', node: 'run', text, cycle: null })).filter((l) => l.text.trim());
}
