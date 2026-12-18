import { describe, expect, it } from 'vitest';
import { extractInlineJson, prettyJson, tokenizeJsonLine } from '../jsonFormat';
import { coalesceChunks, classifyLevel } from '../logCoalesce';
import { cycleFilterIsApproximate, distinctCycles, selectLogLines } from '../logFilter';
import { truncationNotice } from '../logTruncation';
import { applyMarks, findMatches, stepIndex } from '../searchMarks';
import { filterViewLines, jsonToViewLines, logToViewLines } from '../viewLines';

const chunk = (seq: number, content: string, stream = 'stdout', node = 'coder', cycle_number?: number) => ({ seq, stream, content, node, cycle_number });

describe('coalesceChunks', () => {
  it('joins per-token fragments of one stream into whole lines', () => {
    const tokens = ['The', ' skills', ' I', ' was', '\n', 'Next'].map((t, i) => chunk(i, t));
    expect(coalesceChunks(tokens).map((l) => l.text)).toEqual(['The skills I was', 'Next']);
  });

  it('does not merge across different streams or nodes', () => {
    const lines = coalesceChunks([chunk(1, 'a'), chunk(2, 'b', 'tool'), chunk(3, 'c', 'stdout', 'gate')]);
    expect(lines.map((l) => l.text)).toEqual(['a', 'b', 'c']);
  });

  it('keeps already-whole lines intact and drops blank ones', () => {
    const lines = coalesceChunks([chunk(1, 'one\n'), chunk(2, '\n'), chunk(3, 'two\n')]);
    expect(lines.map((l) => l.text)).toEqual(['one', 'two']);
  });
});

describe('JSON formatting', () => {
  it('pretty-prints objects and refuses scalars and prose', () => {
    expect(prettyJson('{"a":1}')).toBe('{\n  "a": 1\n}');
    expect(prettyJson('42')).toBeNull();
    expect(prettyJson('not json')).toBeNull();
  });

  it('tokenizes keys, strings, numbers, booleans and null distinctly', () => {
    const kinds = tokenizeJsonLine('  "k": "v", "n": 1.5, "b": true, "z": null').filter((t) => t.kind !== 'punct').map((t) => t.kind);
    expect(kinds).toEqual(['key', 'string', 'key', 'number', 'key', 'boolean', 'key', 'null']);
  });

  it('tokens reproduce the original line', () => {
    const line = '  "a b": [1, -2e3, "x\\"y"],';
    expect(tokenizeJsonLine(line).map((t) => t.text).join('')).toBe(line);
  });

  it('finds JSON embedded in a log line', () => {
    const inline = extractInlineJson('result: {"ok":true}');
    expect(inline?.prefix).toBe('result: ');
    expect(inline?.pretty).toContain('"ok": true');
    expect(extractInlineJson('plain {broken')).toBeNull();
  });
});

describe('view lines', () => {
  it('colors by level and stream', () => {
    const [err] = logToViewLines([{ seq: 1, stream: 'stdout', node: 'n', text: 'Traceback (most recent call last)', cycle: null }]);
    const [tool] = logToViewLines([{ seq: 2, stream: 'tool', node: 'n', text: 'ls /', cycle: null }]);
    expect(err.tone).toBe('error');
    expect(tool.tone).toBe('tool');
    expect(classifyLevel({ seq: 3, stream: 'stdout', node: 'n', text: 'warning: slow', cycle: null })).toBe('warn');
  });

  it('expands inline JSON into multiple pretty lines and filters by search', () => {
    const lines = logToViewLines([{ seq: 1, stream: 'tool', node: 'n', text: 'out {"a":{"b":2}}', cycle: null }]);
    expect(lines.length).toBeGreaterThan(3);
    expect(filterViewLines(jsonToViewLines({ alpha: 1, beta: 2 }), 'beta')).toHaveLength(1);
  });

  it('selects by step, stream and cycle', () => {
    const lines = coalesceChunks([chunk(1, 'a\n'), chunk(2, 'b\n', 'stdout', 'gate')]);
    const steps = [{ nodeName: 'gate', cycleNumber: 2 }, { nodeName: 'coder', cycleNumber: 1 }];
    expect(selectLogLines(lines, { node: 'all', stream: 'all', cycle: '2' }, steps).map((l) => l.text)).toEqual(['b']);
  });
});

describe('real cycle filtering', () => {
  const steps = [{ nodeName: 'coder', cycleNumber: 1 }, { nodeName: 'coder', cycleNumber: 2 }];
  const sel = (cycle: string) => ({ node: 'all', stream: 'all', cycle });

  it('uses the recorded cycle even when the same node ran in several cycles', () => {
    const lines = coalesceChunks([chunk(1, 'first\n', 'stdout', 'coder', 1), chunk(2, 'second\n', 'stdout', 'coder', 2)]);
    expect(selectLogLines(lines, sel('2'), steps).map((l) => l.text)).toEqual(['second']);
    expect(cycleFilterIsApproximate(lines, sel('2'))).toBe(false);
    expect(distinctCycles([], lines)).toEqual([1, 2]);
  });

  it('falls back to step names for old rows and says the filter is approximate', () => {
    const lines = coalesceChunks([chunk(1, 'old\n'), chunk(2, 'new\n', 'stdout', 'coder', 2)]);
    expect(selectLogLines(lines, sel('1'), steps).map((l) => l.text)).toEqual(['old']);
    expect(cycleFilterIsApproximate(lines, sel('1'))).toBe(true);
    expect(cycleFilterIsApproximate(lines, sel('all'))).toBe(false);
  });

  it('does not merge fragments across cycles', () => {
    const lines = coalesceChunks([chunk(1, 'a', 'stdout', 'coder', 1), chunk(2, 'b', 'stdout', 'coder', 2)]);
    expect(lines.map((l) => l.text)).toEqual(['a', 'b']);
  });
});

describe('truncation notice', () => {
  it('reports shown versus stored when the API gives a total', () => {
    expect(truncationNotice(500, 1200)).toBe('Showing the first 500 of 1,200 stored chunks.');
    expect(truncationNotice(1200, 1200)).toBeNull();
  });

  it('flags a full last page when no total is known', () => {
    expect(truncationNotice(1000, null)).toContain('more may not be loaded');
    expect(truncationNotice(229, null)).toBeNull();
  });
});

describe('search marks', () => {
  const lines = jsonToViewLines({ alpha: 'beta', gamma: 'beta' });

  it('keeps every line and marks each hit, even across token boundaries', () => {
    const matches = findMatches(lines, 'BETA');
    expect(matches).toHaveLength(2);
    const marked = applyMarks(lines, matches, 1);
    expect(marked).toHaveLength(lines.length);
    expect(marked.flatMap((l) => l.segments).filter((s) => s.mark === 'current').map((s) => s.text)).toEqual(['beta']);
    expect(marked[1].segments.map((s) => s.text).join('')).toBe(lines[1].text);
  });

  it('wraps around when stepping through matches', () => {
    expect(stepIndex(1, 2, 1)).toBe(0);
    expect(stepIndex(0, 2, -1)).toBe(1);
  });
});

describe('mirrored tool banners in old runs', () => {
  const chunk = (seq: number, stream: string, content: string) => ({ seq, stream, content, node: 'agent', cycle_number: 1 });

  it('drops a stderr line that repeats the tool line right before it', () => {
    const lines = coalesceChunks([chunk(1, 'tool', '→ ls: /\n'), chunk(2, 'stderr', '→ ls: /\n'), chunk(3, 'tool', 'file\n')]);
    expect(lines.map((l) => `${l.stream}:${l.text}`)).toEqual(['tool:→ ls: /', 'tool:file']);
  });

  it('keeps a genuine stderr line that differs from the tool line', () => {
    const lines = coalesceChunks([chunk(1, 'tool', '→ ls: /\n'), chunk(2, 'stderr', 'boom\n')]);
    expect(lines).toHaveLength(2);
  });
});
