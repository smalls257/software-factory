import { STARTER_ACTIONS } from '../../core/starterLibrary';
import type { Node } from '@xyflow/react';
import type {
  AgentDefinition,
  CatalogNode,
  LoopVersion,
  StateFieldDef,
  ToolDef,
} from '../../core/catalogTypes';
import { type StudioDagNodeDraft } from '../../core/loopDslGenerator';

export interface TypedParamSpec {
  key: string;
  type: 'string' | 'number' | 'boolean' | 'select';
  choices?: string[];
  defaultValue: unknown;
  description: string;
  supportsSlot: boolean;
}

export interface DagFlowNodeData extends Record<string, unknown> {
  id: string;
  kind: StudioDagNodeDraft['kind'];
  ref: string;
  selected: boolean;
  /** Where this step goes when it fails, shown on the card while failure lines are hidden. */
  failureTargets: string[];
}

const BUILTIN_NODE_PARAMS: Record<string, TypedParamSpec[]> = {
  [STARTER_ACTIONS.checkHealthUrl]: [
    { key: 'url', type: 'string', defaultValue: '${prod_health_url}', description: 'HTTP health endpoint, or a project value', supportsSlot: true },
    { key: 'timeout_seconds', type: 'number', defaultValue: 10, description: 'Probe timeout in seconds', supportsSlot: false },
  ],
  [STARTER_ACTIONS.startGithubWorkflow]: [
    { key: 'workflow', type: 'string', defaultValue: '${deploy_workflow}', description: 'Workflow file name, or a project value', supportsSlot: true },
    { key: 'ref', type: 'string', defaultValue: 'main', description: 'Git branch or tag ref', supportsSlot: true },
  ],
  [STARTER_ACTIONS.waitForGithubWorkflow]: [
    { key: 'timeout_seconds', type: 'number', defaultValue: 600, description: 'Maximum poll wait (seconds)', supportsSlot: false },
  ],
  [STARTER_ACTIONS.askForHelp]: [
    { key: 'severity', type: 'select', choices: ['info', 'warning', 'critical'], defaultValue: 'warning', description: 'Alert severity', supportsSlot: false },
    { key: 'message', type: 'string', defaultValue: 'Escalated for operator review', description: 'Operator message', supportsSlot: true },
  ],
  [STARTER_ACTIONS.waitForApproval]: [
    { key: 'timeout_minutes', type: 'number', defaultValue: 60, description: 'Gate SLA timeout (minutes)', supportsSlot: false },
  ],
  [STARTER_ACTIONS.scorePullRequestRisk]: [
    { key: 'auto_merge_threshold', type: 'number', defaultValue: 0.35, description: 'Max risk score for auto-merge (0-1)', supportsSlot: false },
  ],
  [STARTER_ACTIONS.mergePullRequest]: [
    { key: 'merge_method', type: 'select', choices: ['squash', 'merge', 'rebase'], defaultValue: 'squash', description: 'Pull request merge method', supportsSlot: false },
  ],
};

export function functionRefToGitPath(functionRef?: string | null, fallbackName?: string): string {
  if (!functionRef) return `factory/catalog_nodes/${fallbackName ?? 'node'}.py`;
  const parts = functionRef.split('.');
  const pyParts = parts.filter((p) => p === p.toLowerCase() && p !== 'run');
  if (pyParts.length >= 2) return `${pyParts.slice(0, 3).join('/')}.py`;
  return `factory/catalog_nodes/${fallbackName ?? 'node'}.py`;
}

function normalizeParamType(rawType: unknown, choices?: string[]): TypedParamSpec['type'] {
  if (choices && choices.length > 0) return 'select';
  if (rawType === 'number' || rawType === 'int' || rawType === 'integer' || rawType === 'float') return 'number';
  if (rawType === 'boolean' || rawType === 'bool') return 'boolean';
  return 'string';
}

function specsFromToolSchema(tool?: ToolDef): TypedParamSpec[] {
  const props = (tool?.input_schema as { properties?: Record<string, Record<string, unknown>> } | null)?.properties;
  if (!props) return [];
  return Object.entries(props).map(([key, schema]) => {
    const choices = Array.isArray(schema.enum) ? schema.enum.map(String) : undefined;
    const type = normalizeParamType(schema.type, choices);
    return {
      key, type, choices,
      defaultValue: schema.default ?? '',
      description: String(schema.description ?? ''),
      supportsSlot: type === 'string',
    };
  });
}

function specsFromCatalogReads(cat: CatalogNode | undefined, stateFields: StateFieldDef[]): TypedParamSpec[] {
  if (!cat) return [];
  const fieldMap = new Map(stateFields.map((f) => [f.name, f]));
  return cat.reads
    .filter((r) => !['workspace', 'error', 'task', 'start_ms'].includes(r))
    .map((readName) => {
      const sf = fieldMap.get(readName);
      const enumVals = Array.isArray(sf?.constraints?.enum) ? (sf!.constraints.enum as unknown[]).map(String) : undefined;
      const type = normalizeParamType(sf?.field_type ?? 'string', enumVals);
      return {
        key: readName, type, choices: enumVals,
        defaultValue: sf?.default_value ?? '',
        description: sf?.description || `Reads state field '${readName}'`,
        supportsSlot: type === 'string',
      };
    });
}

export function deriveTypedParamSpecs(
  node: StudioDagNodeDraft,
  catalogNodes: CatalogNode[],
  agentDefs: AgentDefinition[],
  tools: ToolDef[],
  stateFields: StateFieldDef[],
  childLoopVersion: LoopVersion | null,
): TypedParamSpec[] {
  const baseName = node.ref.split('@')[0];
  const byKey = new Map<string, TypedParamSpec>();
  const addAll = (list: TypedParamSpec[]) => {
    for (const item of list) if (!byKey.has(item.key)) byKey.set(item.key, item);
  };

  if (node.kind === 'loop' && Array.isArray(childLoopVersion?.params)) {
    addAll(childLoopVersion.params.map((p) => ({
      key: p.name,
      type: normalizeParamType(p.type, p.choices ?? undefined),
      choices: p.choices ?? undefined,
      defaultValue: p.default ?? '',
      description: p.description ?? '',
      supportsSlot: true,
    })));
  }
  if (node.kind === 'agent') {
    const ag = agentDefs.find((a) => a.name === baseName);
    addAll((ag?.params ?? []).map((p) => ({
      key: String(p.name ?? 'param'),
      type: normalizeParamType(p.type),
      defaultValue: p.default ?? '',
      description: String(p.description ?? ''),
      supportsSlot: true,
    })));
  }

  addAll(BUILTIN_NODE_PARAMS[baseName] ?? []);
  addAll(specsFromToolSchema(tools.find((t) => t.name === baseName)));
  addAll(specsFromCatalogReads(catalogNodes.find((c) => c.name === baseName), stateFields));

  for (const [existingKey, existingVal] of Object.entries(node.params)) {
    if (!byKey.has(existingKey)) {
      byKey.set(existingKey, {
        key: existingKey,
        type: typeof existingVal === 'number' ? 'number' : typeof existingVal === 'boolean' ? 'boolean' : 'string',
        defaultValue: existingVal,
        description: 'Configured node parameter',
        supportsSlot: typeof existingVal !== 'boolean',
      });
    }
  }
  return Array.from(byKey.values());
}

export function toReactFlowNodes(
  nodes: StudioDagNodeDraft[], selectedNodeId: string | null, failureTargets: Map<string, string[]> = new Map(),
): Array<Node<DagFlowNodeData>> {
  return nodes.map((n) => ({
    id: n.id,
    type: 'calmDagNode',
    position: { x: n.x, y: n.y },
    data: { id: n.id, kind: n.kind, ref: n.ref, selected: n.id === selectedNodeId, failureTargets: failureTargets.get(n.id) ?? [] },
  }));
}
