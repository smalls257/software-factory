import { readFileSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { serializeAgentDefinition, toAgentForm, validateAgentForm } from '../calm-studio/studio/agentFormSerializer';

// The backend test_agent_form_contract.py reads this same file, so the two packages cannot drift.
const GOLDEN = resolve(__dirname, '../../../scripts/gates/wire/agent_definition_form.golden.json');

const form = {
  name: 'reviewer', version: 1, description: 'PR reviewer', providerId: 'p', modelId: 'm',
  readonly: true, tools: ['read', 'grep'], maxRetries: 2, submitTool: 'submit_review',
  skills: ['pr-security'], prompts: ['ops/triage'], mcpServers: ['repo-mcp'], plugins: ['aws-ops'],
  systemPrompt: 's', taskTemplate: 't',
};

function wireSubset(def: ReturnType<typeof serializeAgentDefinition>) {
  return { skills: def.skills, execution_environment: def.execution_environment };
}

describe('agent form wire shape', () => {
  it('serializes to the golden file shared with the context-service', () => {
    const actual = wireSubset(serializeAgentDefinition(form));
    if (process.env.UPDATE_WIRE_GOLDEN === '1') writeFileSync(GOLDEN, JSON.stringify(actual, null, 2) + '\n');
    expect(actual).toEqual(JSON.parse(readFileSync(GOLDEN, 'utf8')));
  });

  it('writes readonly as a path list: ["."] when the toggle is on', () => {
    expect(serializeAgentDefinition(form).execution_environment?.readonly).toEqual(['.']);
  });

  it('writes the path list when the toggle is off, and [] when there is none', () => {
    const scoped = serializeAgentDefinition({ ...form, readonly: false, readonlyPaths: ['tests/'] });
    const open = serializeAgentDefinition({ ...form, readonly: false });
    expect(scoped.execution_environment?.readonly).toEqual(['tests/']);
    expect(open.execution_environment?.readonly).toEqual([]);
  });

  it('drops retired attached_* keys carried over from an existing definition', () => {
    const existing = { skills: { attached_skills: ['old'], attached_prompts: ['old'], pi_extension: 'x.ts' } } as never;
    const saved = serializeAgentDefinition(form, existing);
    expect(saved.skills).not.toHaveProperty('attached_skills');
    expect(saved.skills).not.toHaveProperty('attached_prompts');
    expect(saved.skills).toHaveProperty('pi_extension', 'x.ts');
  });

  it('reads the new keys back, and treats readonly containing "." as the toggle', () => {
    const back = toAgentForm({ ...serializeAgentDefinition(form), version: 1, created_at: null, updated_at: null }, []);
    expect(back).toMatchObject({ skills: ['pr-security'], prompts: ['ops/triage'], readonly: true });
  });

  it('writes tools, retries and the output contract, and never sandbox_mode or container_image', () => {
    const saved = serializeAgentDefinition({ ...form, outputFile: 'report.json', outputSchema: '{"type":"object"}' });
    expect(saved.skills).toMatchObject({ tools: ['read', 'grep'] });
    expect(saved.execution_environment).toEqual({ max_retries: 2, readonly: ['.'] });
    expect(saved.output_contract).toEqual({ submit_tool: 'submit_review', output_file: 'report.json', json_schema: { type: 'object' } });
  });

  it('strips sandbox keys carried over from an older definition', () => {
    const existing = { execution_environment: { sandbox_mode: 'docker', container_image: 'x', unix_user: 'u' } } as never;
    expect(serializeAgentDefinition(form, existing).execution_environment).toEqual({ unix_user: 'u', max_retries: 2, readonly: ['.'] });
  });

  it('never sends a version: the server numbers every publish', () => {
    expect(serializeAgentDefinition(form).version).toBeUndefined();
    expect(JSON.parse(JSON.stringify({ version: 1, ...serializeAgentDefinition(form) }))).not.toHaveProperty('version');
  });

  it('refuses an empty output contract unless "accept any reply" is ticked', () => {
    const bare = { ...form, submitTool: '' };
    expect(validateAgentForm(bare)).toEqual([expect.stringContaining('output contract')]);
    expect(validateAgentForm({ ...bare, acceptAnyReply: true })).toEqual([]);
    expect(serializeAgentDefinition({ ...bare, acceptAnyReply: true }).output_contract).toEqual({});
  });

  it('refuses an agent with no model', () => {
    expect(validateAgentForm({ ...form, modelId: '' }).join(' ')).toContain('no model');
  });
});
