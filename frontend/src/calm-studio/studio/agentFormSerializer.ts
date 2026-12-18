import type { AgentDefinition } from '../../core/catalogTypes';
import type { Provider } from '../../core/platformTypes';

// C8 neutral tool names; the worker maps them to each engine's own flags.
export const NEUTRAL_TOOL_NAMES = ['read', 'grep', 'find', 'ls', 'bash', 'edit', 'write', 'notebook', 'web'] as const;

export interface AgentFormDraft {
  name: string;
  version: number;
  description: string;
  providerId: string;
  modelId: string;
  readonly: boolean;
  readonlyPaths?: string[];
  skills: string[];
  prompts: string[];
  mcpServers: string[];
  plugins: string[];
  tools?: string[];
  maxRetries?: number;
  submitTool?: string;
  outputFile?: string;
  outputSchema?: string;
  acceptAnyReply?: boolean;
  paramsJson?: string;
  systemPrompt: string;
  taskTemplate: string;
}

// `version` is absent: the server numbers every publish (C9), so the client never claims one.
export type AgentWriteBody = Omit<AgentDefinition, 'created_at' | 'updated_at' | 'version'> & { version?: undefined };

export function serializeAgentDefinition(form: AgentFormDraft, existing?: AgentDefinition | null): AgentWriteBody {
  return {
    namespace: existing?.namespace ?? 'local',
    name: form.name.trim() || 'custom-agent',
    // Explicitly undefined, not absent: contextApi.upsertAgentDefinition spreads a `version: 1` default
    // under the body, and only an own undefined property overrides it before JSON drops the key.
    version: undefined,
    description: form.description.trim(),
    prompt: { ...(existing?.prompt ?? {}), system: form.systemPrompt, task_template: form.taskTemplate },
    params: parseParams(form.paramsJson) ?? existing?.params ?? [],
    model_binding: {
      ...(existing?.model_binding ?? {}),
      provider_id: form.providerId,
      provider: form.providerId,
      model: form.modelId,
    },
    skills: serializeSkills(form, existing),
    output_contract: serializeOutputContract(form, existing),
    execution_environment: serializeEnvironment(form, existing),
    derived_from: existing?.derived_from ?? { source: 'calm-studio' },
    is_active: existing?.is_active ?? true,
  };
}

function serializeSkills(form: AgentFormDraft, existing?: AgentDefinition | null): Record<string, unknown> {
  const { tools: _carried, ...kept } = withoutRetiredAttachmentKeys(existing?.skills ?? {});
  const tools = form.tools ?? [];
  return {
    ...kept,
    names: form.skills,
    prompts: form.prompts,
    mcp_servers: form.mcpServers,
    plugins: form.plugins,
    ...(tools.length > 0 ? { tools } : {}),
  };
}

// The empty object is "declared, and empty": the user ticked "accept any reply".
function serializeOutputContract(form: AgentFormDraft, existing?: AgentDefinition | null): Record<string, unknown> {
  const declared: Record<string, unknown> = { ...(existing?.output_contract ?? {}) };
  const fields = { submit_tool: form.submitTool, output_file: form.outputFile, json_schema: parseSchema(form.outputSchema) };
  for (const [key, value] of Object.entries(fields)) {
    if (value === undefined || value === '') delete declared[key];
    else declared[key] = value;
  }
  return declared;
}

// sandbox_mode and container_image are dropped: nothing at run time reads them.
function serializeEnvironment(form: AgentFormDraft, existing?: AgentDefinition | null): Record<string, unknown> {
  const { sandbox_mode: _mode, container_image: _image, ...kept } = existing?.execution_environment ?? {};
  const retries = form.maxRetries === undefined ? {} : { max_retries: form.maxRetries };
  return { ...kept, ...retries, readonly: resolveReadonlyPaths(form) };
}

function parseSchema(raw: string | undefined): unknown {
  const text = (raw ?? '').trim();
  if (text === '') return undefined;
  try { return JSON.parse(text); } catch { return undefined; }
}

function parseParams(raw: string | undefined): Array<Record<string, unknown>> | null {
  if (raw === undefined || raw.trim() === '') return null;
  try {
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as Array<Record<string, unknown>>) : null;
  } catch { return null; }
}

// Problems that must stop a publish; each names the field so the user can fix it.
export function validateAgentForm(form: AgentFormDraft, existing?: AgentDefinition | null): string[] {
  const problems: string[] = [];
  if (!form.providerId) problems.push('Choose a provider.');
  if (!form.modelId.trim()) problems.push('Choose a model: an agent with no model cannot be pinned.');
  if (isBadJson(form.outputSchema, 'object')) problems.push('Output JSON schema is not valid JSON.');
  if (isBadJson(form.paramsJson, 'array')) problems.push('Params must be a JSON list.');
  const contract = serializeOutputContract(form, existing);
  if (Object.keys(contract).length === 0 && !form.acceptAnyReply) {
    problems.push('Declare an output contract (submit tool, output file or schema), or tick "accept any reply".');
  }
  return problems;
}

function isBadJson(raw: string | undefined, shape: 'object' | 'array'): boolean {
  const text = (raw ?? '').trim();
  if (text === '') return false;
  try {
    const parsed: unknown = JSON.parse(text);
    return shape === 'array' ? !Array.isArray(parsed) : typeof parsed !== 'object' || parsed === null;
  } catch { return true; }
}

// ["."] means the whole workspace; the backend rejects booleans (a boolean once crashed the worker).
function resolveReadonlyPaths(form: AgentFormDraft): string[] {
  return form.readonly ? ['.'] : (form.readonlyPaths ?? []);
}

// The backend refuses these keys on write because nothing reads them.
function withoutRetiredAttachmentKeys(skills: Record<string, unknown>): Record<string, unknown> {
  const { attached_skills: _skills, attached_prompts: _prompts, ...kept } = skills;
  return kept;
}

function readonlyHasWholeWorkspace(readonly: unknown): boolean {
  return readonly === true || (Array.isArray(readonly) && readonly.includes('.'));
}

function readStringArray(obj: Record<string, unknown> | null, key: string): string[] {
  const val = obj?.[key];
  return Array.isArray(val) ? val.map(String) : [];
}

function resolveModelBinding(def: AgentDefinition | null, providers: Provider[]) {
  const defaultProvider = providers.find((p) => p.is_default) || providers[0];
  const rawProv = def?.model_binding?.provider_id || def?.model_binding?.provider;
  const providerId = String(rawProv || defaultProvider?.id || '');
  const activeProv = providers.find((p) => p.id === providerId) || defaultProvider;
  const modelId = String(def?.model_binding?.model || activeProv?.available_models[0]?.id || '');
  return { providerId, modelId };
}

function toContractFields(def: AgentDefinition | null) {
  const contract = def?.output_contract ?? null;
  const schema = contract?.json_schema;
  return {
    submitTool: String(contract?.submit_tool ?? ''),
    outputFile: String(contract?.output_file ?? ''),
    outputSchema: schema === undefined ? '' : JSON.stringify(schema, null, 2),
    acceptAnyReply: contract !== null && Object.keys(contract).length === 0,
  };
}

export function toAgentForm(def: AgentDefinition | null, providers: Provider[]): AgentFormDraft {
  const { providerId, modelId } = resolveModelBinding(def, providers);
  const env = def?.execution_environment ?? {};
  const skills = def?.skills ?? null;
  return {
    name: def?.name || 'coder',
    version: def?.version || 1,
    description: def?.description || 'Scoped implementation agent following repository conventions',
    providerId,
    modelId,
    readonly: readonlyHasWholeWorkspace(env.readonly),
    readonlyPaths: Array.isArray(env.readonly) ? env.readonly.map(String).filter((p) => p !== '.') : [],
    skills: readStringArray(skills, 'names'),
    prompts: readStringArray(skills, 'prompts'),
    mcpServers: readStringArray(skills, 'mcp_servers'),
    plugins: readStringArray(skills, 'plugins'),
    tools: readStringArray(skills, skills?.tools ? 'tools' : 'pi_tools'),
    maxRetries: typeof env.max_retries === 'number' ? env.max_retries : undefined,
    ...toContractFields(def),
    paramsJson: def?.params?.length ? JSON.stringify(def.params, null, 2) : '',
    systemPrompt: String(def?.prompt?.system || 'Implement the requested task cleanly with focused helpers and unit tests.'),
    taskTemplate: String(def?.prompt?.task_template || 'Complete task:\n{{ task }}'),
  };
}
