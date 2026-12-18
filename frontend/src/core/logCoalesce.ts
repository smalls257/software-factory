export interface RawLogChunk {
  seq: number;
  stream: string;
  content: string;
  node: string;
  cycle_number?: number | null;
}

export interface LogLine {
  seq: number;
  stream: string;
  node: string;
  text: string;
  cycle: number | null;
}

export type LogLevel = 'error' | 'warn' | 'info';

interface Pending {
  seq: number;
  stream: string;
  node: string;
  text: string;
  cycle: number | null;
}

function sameSource(pending: Pending, chunk: RawLogChunk): boolean {
  return pending.stream === chunk.stream && pending.node === chunk.node && pending.cycle === (chunk.cycle_number ?? null);
}

function toLine(pending: Pending, text: string): LogLine {
  return { seq: pending.seq, stream: pending.stream, node: pending.node, text, cycle: pending.cycle };
}

/**
 * Runs recorded before the worker stopped mirroring tool banners to stderr hold each call
 * twice, back to back. Only an identical stderr line right after its tool line is dropped.
 */
export function dropMirroredToolLines(lines: LogLine[]): LogLine[] {
  return lines.filter((line, i) => {
    const prev = lines[i - 1];
    const mirrored = prev && line.stream === 'stderr' && prev.stream === 'tool'
      && prev.text === line.text && prev.node === line.node && prev.cycle === line.cycle;
    return !mirrored;
  });
}

/**
 * Joins consecutive chunks from one node+stream until a newline. Runs stored before the
 * worker assembled lines hold one token per chunk, so the viewer repairs them on read.
 */
export function coalesceChunks(chunks: RawLogChunk[]): LogLine[] {
  const lines: LogLine[] = [];
  let pending: Pending | null = null;
  const closePending = () => {
    if (pending && pending.text) lines.push(toLine(pending, pending.text));
    pending = null;
  };
  for (const chunk of chunks) {
    if (pending && !sameSource(pending, chunk)) closePending();
    const current: Pending = pending ?? { seq: chunk.seq, stream: chunk.stream, node: chunk.node, text: '', cycle: chunk.cycle_number ?? null };
    const parts = (current.text + chunk.content).split('\n');
    for (const done of parts.slice(0, -1)) if (done.trim()) lines.push(toLine(current, done));
    pending = { ...current, text: parts[parts.length - 1] };
  }
  closePending();
  return dropMirroredToolLines(lines);
}

const ERROR_PATTERN = /\b(error|exception|traceback|fatal|failed|failure)\b/i;
const WARN_PATTERN = /\b(warn(?:ing)?|deprecated|retry(?:ing)?)\b/i;

export function classifyLevel(line: LogLine): LogLevel {
  if (ERROR_PATTERN.test(line.text)) return 'error';
  return WARN_PATTERN.test(line.text) ? 'warn' : 'info';
}
