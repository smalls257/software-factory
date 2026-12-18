import type { Segment, ViewLine } from './viewLines';

export interface Match {
  lineIndex: number;
  start: number;
  end: number;
}

const MAX_MATCHES = 5000;

function matchesInLine(text: string, needle: string, lineIndex: number): Match[] {
  const found: Match[] = [];
  const haystack = text.toLowerCase();
  for (let at = haystack.indexOf(needle); at >= 0; at = haystack.indexOf(needle, at + needle.length)) {
    found.push({ lineIndex, start: at, end: at + needle.length });
  }
  return found;
}

/** Every case-insensitive hit in reading order; lines themselves are never dropped, so JSON keeps its structure. */
export function findMatches(lines: ViewLine[], query: string): Match[] {
  const needle = query.trim().toLowerCase();
  if (!needle) return [];
  return lines.flatMap((line, i) => matchesInLine(line.text, needle, i)).slice(0, MAX_MATCHES);
}

function splitSegment(seg: Segment, from: number, ranges: Array<[number, number, boolean]>): Segment[] {
  const parts: Segment[] = [];
  let cursor = 0;
  for (const [start, end, isCurrent] of ranges) {
    const s = Math.max(start - from, 0);
    const e = Math.min(end - from, seg.text.length);
    if (e <= s) continue;
    if (s > cursor) parts.push({ ...seg, text: seg.text.slice(cursor, s) });
    parts.push({ ...seg, text: seg.text.slice(s, e), mark: isCurrent ? 'current' : 'match' });
    cursor = e;
  }
  if (cursor < seg.text.length) parts.push({ ...seg, text: seg.text.slice(cursor) });
  return parts;
}

function markLine(line: ViewLine, ranges: Array<[number, number, boolean]>): ViewLine {
  let offset = 0;
  const segments = line.segments.flatMap((seg) => {
    const parts = splitSegment(seg, offset, ranges);
    offset += seg.text.length;
    return parts;
  });
  return { ...line, segments };
}

export function applyMarks(lines: ViewLine[], matches: Match[], currentIndex: number): ViewLine[] {
  if (matches.length === 0) return lines;
  const byLine = new Map<number, Array<[number, number, boolean]>>();
  matches.forEach((m, i) => {
    const ranges = byLine.get(m.lineIndex) ?? [];
    ranges.push([m.start, m.end, i === currentIndex]);
    byLine.set(m.lineIndex, ranges);
  });
  return lines.map((line, i) => (byLine.has(i) ? markLine(line, byLine.get(i)!) : line));
}

export function stepIndex(current: number, total: number, direction: 1 | -1): number {
  return total === 0 ? 0 : (current + direction + total) % total;
}
