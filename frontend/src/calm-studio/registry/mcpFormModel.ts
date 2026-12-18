import type { McpServerCreateBody, McpServerUpdateBody } from '../../api/contextPlatformApi';
import type { McpServer, McpTransport } from '../../core/catalogTypes';

// Callers type a command line; the service stores binary and argv separately.
export function splitCommandLine(line: string): { command: string; args: string[] } {
  const tokens = [...line.matchAll(/"([^"]*)"|'([^']*)'|(\S+)/g)].map((m) => m[1] ?? m[2] ?? m[3]);
  return { command: tokens[0] ?? '', args: tokens.slice(1) };
}

export function joinCommandLine(command: string | null, args: string[]): string {
  const quote = (t: string) => (/\s/.test(t) ? `"${t}"` : t);
  return [command ?? '', ...args].filter(Boolean).map(quote).join(' ');
}

export function parseKeyValueLines(text: string, separator: '=' | ':'): Record<string, string> {
  const pairs: Record<string, string> = {};
  for (const line of text.split('\n')) {
    const at = line.indexOf(separator);
    if (at > 0) pairs[line.slice(0, at).trim()] = line.slice(at + 1).trim();
  }
  return pairs;
}

export function formatKeyValueLines(pairs: Record<string, string>, separator: '=' | ':'): string {
  const glue = separator === ':' ? ': ' : '=';
  return Object.entries(pairs).map(([k, v]) => `${k}${glue}${v}`).join('\n');
}

export interface McpFormValues {
  name: string; transport: McpTransport; description: string;
  endpoint: string; envText: string; headersText: string;
}

export function emptyMcpFormValues(): McpFormValues {
  return { name: '', transport: 'streamable_http', description: '', endpoint: '', envText: '', headersText: '' };
}

export function mcpFormValuesFromServer(server: McpServer): McpFormValues {
  const endpoint = server.transport === 'stdio' ? joinCommandLine(server.command, server.args) : server.url ?? '';
  return {
    name: server.name, transport: server.transport, description: server.description, endpoint,
    envText: formatKeyValueLines(server.env_vars, '='), headersText: formatKeyValueLines(server.headers, ':'),
  };
}

function endpointFields(values: McpFormValues) {
  if (values.transport !== 'stdio') return { command: null, args: [], url: values.endpoint.trim() };
  return { ...splitCommandLine(values.endpoint), url: null };
}

export function buildMcpCreateBody(values: McpFormValues): McpServerCreateBody {
  return {
    name: values.name.trim(), transport: values.transport, description: values.description.trim(),
    ...endpointFields(values),
    env_vars: parseKeyValueLines(values.envText, '='), headers: parseKeyValueLines(values.headersText, ':'),
  };
}

export function buildMcpUpdateBody(values: McpFormValues): McpServerUpdateBody {
  const { name: _name, transport: _transport, ...rest } = buildMcpCreateBody(values);
  return rest;
}

// Mirrors the API's literal refusal (context-service secret_refs.py) so the operator is told before the round trip.
const SECRET_KEY = /(^|_)(key|token|secret|password|credentials?)$|^authorization$/;
const TOKEN_PREFIXES = ['ghp_', 'github_pat_', 'gho_', 'sk-', 'AKIA', '-----BEGIN'];
const SECRET_REF = /^secret:\/\/[A-Za-z][A-Za-z0-9_]{0,63}$/;

const JWT = /^eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}$/;
const LONG_HEX = /^[0-9a-fA-F]{64,}$/;
const KEY_ALPHABET = /^[A-Za-z0-9_-]{40,}$/;
const MIN_KEY_ENTROPY_BITS = 4.0;

function shapedLikeToken(value: string): boolean {
  if (TOKEN_PREFIXES.some((p) => value.startsWith(p)) || /^(xox[abp]-|Bearer\s+\S{20,})/.test(value)) return true;
  return JWT.test(value) || LONG_HEX.test(value) || isOpaqueKey(value);
}

// Long, mixed-case, digit-bearing, barely hyphenated and high-entropy; `/` and `.` rule a value out (model ids).
function isOpaqueKey(value: string): boolean {
  if (!KEY_ALPHABET.test(value) || !/[A-Z]/.test(value) || !/[a-z]/.test(value) || !/\d/.test(value)) return false;
  const separators = [...value].filter((c) => c === '-' || c === '_').length;
  return separators * 10 <= value.length && entropyBits(value) >= MIN_KEY_ENTROPY_BITS;
}

function entropyBits(value: string): number {
  const counts = new Map<string, number>();
  for (const c of value) counts.set(c, (counts.get(c) ?? 0) + 1);
  return -[...counts.values()].reduce((sum, n) => sum + (n / value.length) * Math.log2(n / value.length), 0);
}

function needsSecretRef(key: string, value: string): boolean {
  if (!value || value === 'local' || SECRET_REF.test(value)) return false;
  return SECRET_KEY.test(key.toLowerCase().replace(/-/g, '_')) || shapedLikeToken(value);
}

function literalProblems(label: string, pairs: Record<string, string>): string[] {
  return Object.entries(pairs).filter(([k, v]) => needsSecretRef(k, v)).map(([k]) => `${label} ${k}: use secret://<name>`);
}

export function mcpFormProblems(values: McpFormValues): string[] {
  return [
    ...literalProblems('Header', parseKeyValueLines(values.headersText, ':')),
    ...literalProblems('Env', parseKeyValueLines(values.envText, '=')),
  ];
}
