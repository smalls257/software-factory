export type JsonTokenKind = 'key' | 'string' | 'number' | 'boolean' | 'null' | 'punct';

export interface JsonToken {
  text: string;
  kind: JsonTokenKind;
}

const TOKEN_PATTERN = /("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false)\b|\bnull\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|[{}[\],:]|\s+/g;

function isStructured(value: unknown): boolean {
  return value !== null && typeof value === 'object';
}

/** Pretty-prints a JSON object/array string; null means "not structured JSON", never a fake success. */
export function prettyJson(raw: string | null | undefined): string | null {
  if (!raw) return null;
  try {
    const parsed: unknown = JSON.parse(raw.trim());
    return isStructured(parsed) ? JSON.stringify(parsed, null, 2) : null;
  } catch {
    return null;
  }
}

export function stringifyPretty(value: unknown): string {
  return typeof value === 'string' ? (prettyJson(value) ?? value) : JSON.stringify(value, null, 2) ?? '';
}

function classifyMatch(match: RegExpExecArray): JsonTokenKind {
  const [text, quoted, colon, bool] = match;
  if (quoted) return colon ? 'key' : 'string';
  if (bool) return 'boolean';
  if (text === 'null') return 'null';
  return /^[{}[\],:]$/.test(text) ? 'punct' : /^-?\d/.test(text) ? 'number' : 'punct';
}

/** Splits one pretty-printed line into colorable tokens; concatenating the tokens reproduces the input. */
export function tokenizeJsonLine(line: string): JsonToken[] {
  const tokens: JsonToken[] = [];
  const pattern = new RegExp(TOKEN_PATTERN.source, 'g');
  let cursor = 0;
  for (let match = pattern.exec(line); match; match = pattern.exec(line)) {
    if (match.index > cursor) tokens.push({ text: line.slice(cursor, match.index), kind: 'punct' });
    tokens.push(...splitKeyToken(match, classifyMatch(match)));
    cursor = pattern.lastIndex;
  }
  if (cursor < line.length) tokens.push({ text: line.slice(cursor), kind: 'punct' });
  return tokens;
}

function splitKeyToken(match: RegExpExecArray, kind: JsonTokenKind): JsonToken[] {
  if (kind !== 'key') return [{ text: match[0], kind }];
  return [{ text: match[1], kind: 'key' }, { text: match[2], kind: 'punct' }];
}

export interface InlineJson {
  prefix: string;
  pretty: string;
}

/** Finds a JSON object/array embedded in a log line, e.g. `tool result: {"a":1}`. */
export function extractInlineJson(line: string): InlineJson | null {
  const start = line.search(/[{[]/);
  if (start < 0) return null;
  const pretty = prettyJson(line.slice(start));
  return pretty ? { prefix: line.slice(0, start), pretty } : null;
}
