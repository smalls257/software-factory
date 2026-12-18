import { extractInlineJson, stringifyPretty, tokenizeJsonLine } from './jsonFormat';
import { classifyLevel, type LogLine } from './logCoalesce';

export type SegmentKind =
  | 'key' | 'string' | 'number' | 'boolean' | 'null' | 'punct' | 'text' | 'source';

export type LineTone = 'plain' | 'agent' | 'tool' | 'system' | 'thinking' | 'error' | 'warn';

export interface Segment {
  text: string;
  kind: SegmentKind;
  /** Set by search: every hit is a match; the one being navigated is current. */
  mark?: 'match' | 'current';
}

export interface ViewLine {
  id: string;
  tone: LineTone;
  segments: Segment[];
  text: string;
}

function toneForStream(stream: string): LineTone {
  if (stream === 'tool') return 'tool';
  if (stream === 'stderr') return 'system';
  return stream === 'thinking' ? 'thinking' : 'agent';
}

function toneForLine(line: LogLine): LineTone {
  const level = classifyLevel(line);
  return level === 'info' ? toneForStream(line.stream) : level;
}

function jsonViewLine(id: string, text: string, tone: LineTone, lead: Segment[] = []): ViewLine {
  const segments = [...lead, ...tokenizeJsonLine(text)];
  return { id, tone, segments, text: segments.map((s) => s.text).join('') };
}

export function jsonToViewLines(value: unknown): ViewLine[] {
  return stringifyPretty(value).split('\n').map((text, i) => jsonViewLine(`j${i}`, text, 'plain'));
}

function sourceLabel(line: LogLine): string {
  const stream = line.stream && line.stream !== 'stdout' ? `:${line.stream}` : '';
  return `[${line.node}${stream}] `;
}

function plainViewLine(line: LogLine, tone: LineTone): ViewLine {
  const label = sourceLabel(line);
  const segments: Segment[] = [{ text: label, kind: 'source' }, { text: line.text, kind: 'text' }];
  return { id: `l${line.seq}`, tone, segments, text: label + line.text };
}

function inlineJsonViewLines(line: LogLine, tone: LineTone): ViewLine[] | null {
  const inline = extractInlineJson(line.text);
  if (!inline) return null;
  const head: Segment = { text: sourceLabel(line) + inline.prefix, kind: 'source' };
  return inline.pretty.split('\n').map((text, i) =>
    jsonViewLine(`l${line.seq}.${i}`, text, tone, i === 0 ? [head] : []));
}

export function logLineToViewLines(line: LogLine): ViewLine[] {
  const tone = toneForLine(line);
  return inlineJsonViewLines(line, tone) ?? [plainViewLine(line, tone)];
}

export function logToViewLines(lines: LogLine[]): ViewLine[] {
  return lines.flatMap(logLineToViewLines);
}

export function filterViewLines(lines: ViewLine[], query: string): ViewLine[] {
  const needle = query.trim().toLowerCase();
  return needle ? lines.filter((l) => l.text.toLowerCase().includes(needle)) : lines;
}

export function viewLinesToText(lines: ViewLine[]): string {
  return lines.map((l) => l.text).join('\n');
}
