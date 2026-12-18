import { describe, expect, it } from 'vitest';
import { emptyMcpFormValues, mcpFormProblems } from '../mcpFormModel';

const withHeaders = (headersText: string, envText = '') => ({ ...emptyMcpFormValues(), headersText, envText });

describe('mcpFormProblems', () => {
  it('refuses a literal header value and says to use a secret reference', () => {
    expect(mcpFormProblems(withHeaders('Authorization: Bearer abc'))).toEqual([
      'Header Authorization: use secret://<name>',
    ]);
  });

  it('refuses a literal env value', () => {
    expect(mcpFormProblems(withHeaders('', 'API_TOKEN=abc123'))).toEqual(['Env API_TOKEN: use secret://<name>']);
  });

  it('accepts whole-value secret references', () => {
    expect(mcpFormProblems(withHeaders('Authorization: secret://mcp_token', 'API_TOKEN=secret://api_token'))).toEqual([]);
    expect(mcpFormProblems(withHeaders('X-Key: secret://mcp_key'))).toEqual([]);
  });

  it('refuses a Bearer scheme wrapped around a reference, because the API stores the whole value as the reference', () => {
    expect(mcpFormProblems(withHeaders('Authorization: Bearer secret://mcp_token'))).toHaveLength(1);
  });

  it('refuses a token-shaped value under an innocent key', () => {
    expect(mcpFormProblems(withHeaders('X-Trace: ghp_abcdefghijklmnop'))).toEqual(['Header X-Trace: use secret://<name>']);
  });

  it('lets non-secret-shaped keys keep literal values', () => {
    expect(mcpFormProblems(withHeaders('Accept: application/json', 'LOG_LEVEL=debug'))).toEqual([]);
  });

  it.each([
    'acme-coder-30b-a3b-instruct-fp8-dynamic',
    'Acme2.5-Coder-32B-Instruct-GGUF-q4_k_m',
    'some-org/model-name-v2-2024-11-20',
    'Acme3-Coder-480B-A35B-Instruct-FP8-Dynamic-Long-Context',
    '0123456789abcdef0123456789abcdef',
  ])('lets a model or session id %s keep its literal value', (id) => {
    expect(mcpFormProblems(withHeaders('', `PI_MODEL=${id}`))).toEqual([]);
  });

  it.each([
    ['base62', 'aZ3kQ9xLm2PqR7sT4vW8yB1cD5eF6gH0jK2nM9pQ'],
    ['jwt', 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyMSJ9.c2lnbmF0dXJlLXZhbHVl'],
    ['hex64', 'a3f1c9e07b5d2486'.repeat(4)],
  ])('refuses a %s key under a non-secret name', (_shape, value) => {
    expect(mcpFormProblems(withHeaders('', `NOTE=${value}`))).toEqual(['Env NOTE: use secret://<name>']);
  });
});
