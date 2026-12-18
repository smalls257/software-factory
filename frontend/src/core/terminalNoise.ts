// Lines the sandbox bootstrap prints for its own bookkeeping; users did not ask for them.
const INTERNAL_LINE_PREFIXES = ['[mcp-cache]'];

export interface NoiseSplit { visible: string; hidden: string[] }

const startsInternal = (line: string) => INTERNAL_LINE_PREFIXES.some((p) => line.startsWith(p));
// An unfinished line that could still turn into an internal one is held back so it never flashes on screen.
const couldBecomeInternal = (partial: string) =>
  INTERNAL_LINE_PREFIXES.some((p) => p.startsWith(partial) || partial.startsWith(p));

export function createTerminalNoiseFilter() {
  let pending = '';
  return {
    push(chunk: string): NoiseSplit {
      const lines = (pending + chunk).split('\n');
      const partial = lines.pop() ?? '';
      const result: NoiseSplit = { visible: '', hidden: [] };
      for (const line of lines) {
        if (startsInternal(line)) result.hidden.push(line.replace(/\r$/, ''));
        else result.visible += `${line}\n`;
      }
      const hold = partial !== '' && couldBecomeInternal(partial);
      pending = hold ? partial : '';
      if (!hold) result.visible += partial;
      return result;
    },
  };
}
