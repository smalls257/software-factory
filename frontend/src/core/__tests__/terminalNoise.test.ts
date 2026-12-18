import { describe, expect, it } from 'vitest';
import { createTerminalNoiseFilter } from '../terminalNoise';

describe('createTerminalNoiseFilter', () => {
  it('hides internal lines and keeps the rest', () => {
    const f = createTerminalNoiseFilter();
    const out = f.push("[mcp-cache] Warming cache for 'x'...\r\nhello\r\n");
    expect(out.hidden).toEqual(["[mcp-cache] Warming cache for 'x'..."]);
    expect(out.visible).toBe('hello\r\n');
  });

  it('holds a split marker until the line completes', () => {
    const f = createTerminalNoiseFilter();
    expect(f.push('[mcp-ca')).toEqual({ visible: '', hidden: [] });
    expect(f.push("che] warm\nok\n")).toEqual({ visible: 'ok\n', hidden: ['[mcp-cache] warm'] });
  });

  it('passes an interactive prompt through immediately', () => {
    expect(createTerminalNoiseFilter().push('$ ')).toEqual({ visible: '$ ', hidden: [] });
  });
});
