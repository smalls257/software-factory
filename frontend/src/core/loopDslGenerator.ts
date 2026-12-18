import type { EdgeCondition, Loop, LoopDefinition, LoopGraphEdge, LoopGraphNode, LoopParamSlot, LoopPhase, LoopVersion } from './catalogTypes';
import { layoutLoopGraph } from './loopGraphLayout';
import { generatePythonLoopDsl, pyIdent, toPythonLiteral } from './loopPythonEmitter';
import { STARTER_LOOPS } from './starterLibrary';

export { generatePythonLoopDsl, toPythonLiteral };

export type StudioEdgeConditionKind = 'on_success' | 'on_error' | 'field_eq' | 'field_neq' | 'always';
export interface StudioPhaseDraft { id: string; name: string; type: string; environment: string; slotName: string; childLoopRef: string; gateType: string; onFailure: string; }
export interface StudioDagNodeDraft { id: string; kind: 'agent' | 'action' | 'gate' | 'loop'; ref: string; params: Record<string, unknown>; x: number; y: number; }
export interface StudioDagEdgeDraft { id: string; source: string; target: string; conditionKind: StudioEdgeConditionKind; field: string; value: string; }
export interface StudioLoopDraft {
  name: string; version: number; description: string; executionMode: string;
  maxCycles: number; outputs: string[]; isMacro: boolean;
  phases: StudioPhaseDraft[]; nodes: StudioDagNodeDraft[]; edges: StudioDagEdgeDraft[];
  /** Graph invented by the Studio because the real child loop was not loaded; never publish it over a real loop. */
  synthesized?: boolean;
}

/** `name@N` for the newest published version, or null when none is known. Never guesses a version. */
export function latestLoopRef(loop: Loop): string | null {
  return typeof loop.latest_version === 'number' ? `${loop.name}@${loop.latest_version}` : null;
}

export function resolveLoopExecutionMode(lv?: LoopVersion | LoopDefinition | null): string {
  return lv?.execution_mode ?? lv?.graph?.execution_mode ?? 'standard';
}

export function formatConditionLabel(kind: StudioEdgeConditionKind, field = '', value = ''): string {
  if (kind === 'on_success') return 'error is null';
  if (kind === 'on_error') return 'on_error';
  if (kind === 'field_eq') return `${field || 'field'} == ${value || 'true'}`;
  if (kind === 'field_neq') return `${field || 'field'} != ${value || 'true'}`;
  return 'always';
}

function parseQualifiedRef(raw: string): { kind: StudioDagNodeDraft['kind']; ref: string; baseName: string } {
  const colon = raw.indexOf(':');
  const kindRaw = colon > 0 ? raw.slice(0, colon) : 'action';
  const ref = colon > 0 ? raw.slice(colon + 1) : raw;
  const kind: StudioDagNodeDraft['kind'] =
    kindRaw === 'agent' || kindRaw === 'gate' || kindRaw === 'loop' ? kindRaw : 'action';
  return { kind, ref, baseName: ref.split('@')[0] || 'node' };
}

function parsePhaseDraft(phase: LoopPhase, index: number, slots: Map<string, string>): StudioPhaseDraft {
  const id = phase.id || pyIdent(phase.name.toLowerCase());
  const firstLc = phase.lifecycles?.[0];
  const rawRef = typeof firstLc === 'string' ? firstLc : (firstLc?.ref ?? '');
  const slotMatch = /^\$\{([^}]+)\}$/.exec(rawRef);
  const slotName = slotMatch ? slotMatch[1] : `${id}_loop`;
  const stripped = rawRef.startsWith('loop:') ? rawRef.slice(5) : rawRef;
  return {
    id, name: phase.name || `${index + 1}. ${id}`, type: phase.type || id,
    environment: phase.environment ?? '', slotName,
    childLoopRef: slotMatch ? (slots.get(slotName) ?? STARTER_LOOPS.buildFeature) : (stripped || STARTER_LOOPS.buildFeature),
    gateType: phase.gate_config?.type || 'all_tasks_completed', onFailure: phase.on_failure ?? '',
  };
}

export function parseEdgeCondition(cond?: EdgeCondition): { kind: StudioEdgeConditionKind; field: string; value: string } {
  if (!cond || cond.always === true) return { kind: 'always', field: '', value: '' };
  const clauses = cond.and ?? [cond];
  const fc = clauses.find((c) => c.field && c.field !== 'error');
  if (fc) return { kind: fc.op === 'neq' ? 'field_neq' : 'field_eq', field: fc.field ?? '', value: String(fc.value ?? '') };
  const ec = clauses.find((c) => c.field === 'error');
  if (ec?.op === 'is_not_null' || ec?.op === 'is_not_empty') return { kind: 'on_error', field: '', value: '' };
  return { kind: ec?.op === 'is_null' ? 'on_success' : 'always', field: '', value: '' };
}

function allocateUniqueId(candidate: string, used: Set<string>): string {
  let id = candidate;
  let suffix = 2;
  while (used.has(id)) {
    id = `${candidate}_${suffix}`;
    suffix += 1;
  }
  used.add(id);
  return id;
}

function parseDag(lv: LoopVersion): { nodes: StudioDagNodeDraft[]; edges: StudioDagEdgeDraft[] } {
  const refToId = new Map<string, string>();
  const used = new Set<string>();
  const nodes: StudioDagNodeDraft[] = (lv.graph?.nodes ?? []).map((entry, idx) => {
    const rawRef = typeof entry === 'string' ? entry : (entry.ref ?? entry.id ?? `action:step_${idx}@1`);
    const p = parseQualifiedRef(rawRef);
    const baseId = typeof entry === 'object' && entry.id ? entry.id : p.baseName;
    const id = allocateUniqueId(baseId, used);
    if (!refToId.has(rawRef)) refToId.set(rawRef, id);
    if (!refToId.has(`${p.kind}:${p.ref}`)) refToId.set(`${p.kind}:${p.ref}`, id);
    if (typeof entry === 'object' && entry.id) refToId.set(entry.id, id);
    return {
      id, kind: p.kind, ref: p.ref,
      params: typeof entry === 'object' && entry.params ? { ...entry.params } : {},
      x: 0, y: 0,
    };
  });
  const edges = (lv.graph?.edges ?? [])
    .map((e) => (Array.isArray(e) ? { source: e[0], target: e[1] } : e))
    .filter((e) => e.target !== 'END')
    .map((e, idx) => {
      const c = parseEdgeCondition(e.condition);
      return { id: `e-${idx}`, source: refToId.get(e.source) ?? e.source, target: refToId.get(e.target) ?? e.target, conditionKind: c.kind, field: c.field, value: c.value };
    });
  // Published loops carry no canvas positions, so every load lays the graph out by its flow.
  return { nodes: layoutLoopGraph(nodes, edges), edges };
}

function extractSlotMap(params: LoopVersion['params'] | undefined): Map<string, string> {
  const slotMap = new Map<string, string>();
  if (!Array.isArray(params)) return slotMap;
  for (const s of params) if (s?.name && typeof s.default === 'string') slotMap.set(s.name, s.default);
  return slotMap;
}

export function loopVersionToDraft(loopMeta: Loop | null, lv: LoopVersion | null): StudioLoopDraft {
  const rawPhases = lv?.graph?.phases ?? [];
  const isMacro = rawPhases.length > 0;
  const slotMap = extractSlotMap(lv?.params);
  const phases = isMacro ? rawPhases.map((p, i) => parsePhaseDraft(p, i, slotMap)) : [];
  const dag = lv && !isMacro ? parseDag(lv) : { nodes: [], edges: [] };
  const defaultCycles = isMacro ? 3 : 1;
  return {
    name: lv?.name || loopMeta?.name || 'custom_loop', version: lv?.version ?? 0,
    description: loopMeta?.description || '', executionMode: resolveLoopExecutionMode(lv),
    maxCycles: Number(lv?.repeat_config?.max_cycles || defaultCycles) || 1,
    outputs: lv?.outputs?.length ? [...lv.outputs] : ['error'],
    isMacro, phases, nodes: dag.nodes, edges: dag.edges,
  };
}

export function buildConditionDict(edge: StudioDagEdgeDraft): EdgeCondition {
  if (edge.conditionKind === 'always') return { always: true };
  if (edge.conditionKind === 'on_error') return { op: 'is_not_null', field: 'error' };
  if (edge.conditionKind === 'field_eq' || edge.conditionKind === 'field_neq') {
    const op = edge.conditionKind === 'field_neq' ? 'neq' : 'eq';
    const v = edge.value === 'true' ? true : edge.value === 'false' ? false : edge.value;
    return { and: [{ op: 'is_null', field: 'error' }, { op, field: edge.field || 'gate_passed', value: v }] };
  }
  return { op: 'is_null', field: 'error' };
}

function macroToDefinition(draft: StudioLoopDraft, mode?: string): LoopDefinition {
  const phases: LoopPhase[] = draft.phases.map((st, order) => ({
    id: st.id, name: st.name, type: st.type || st.id, order, environment: st.environment || null,
    lifecycles: [{ ref: st.slotName ? `\${${st.slotName}}` : `loop:${st.childLoopRef}` }],
    gate_config: { type: st.gateType || 'all_tasks_completed', params: {} }, on_failure: st.onFailure || null,
  }));
  const params: LoopParamSlot[] = draft.phases.filter((s) => s.slotName).map((s) => ({
    name: s.slotName, type: 'lifecycle_ref', default: s.childLoopRef, description: s.name,
  }));
  return {
    name: draft.name, description: draft.description, execution_mode: mode,
    graph: { phases, ...(mode ? { execution_mode: mode } : {}) },
    params, outputs: draft.outputs, repeat_config: { max_cycles: draft.maxCycles },
  };
}

const qualifiedRef = (n: StudioDagNodeDraft): string => `${n.kind}:${n.ref}`;
const SUCCESS_KINDS: StudioEdgeConditionKind[] = ['on_success', 'field_eq', 'field_neq'];
const ERROR_ROUTE_KINDS: StudioEdgeConditionKind[] = ['on_error', 'always'];

/** The worker rejects a node whose failure leads nowhere, so every success edge gets an error exit. */
function terminalAndErrorEdges(draft: StudioLoopDraft, edges: LoopGraphEdge[]): LoopGraphEdge[] {
  const extra: LoopGraphEdge[] = [];
  for (const n of draft.nodes) {
    const own = draft.edges.filter((e) => e.source === n.id);
    const q = qualifiedRef(n);
    if (own.length === 0) extra.push({ source: q, target: 'END', condition: { always: true } });
    else if (needsErrorRoute(own)) extra.push({ source: q, target: 'END', condition: { op: 'is_not_null', field: 'error' } });
  }
  return [...edges, ...extra];
}

function needsErrorRoute(own: StudioDagEdgeDraft[]): boolean {
  return own.some((e) => SUCCESS_KINDS.includes(e.conditionKind)) && !own.some((e) => ERROR_ROUTE_KINDS.includes(e.conditionKind));
}

export function draftToLoopDefinition(draft: StudioLoopDraft): LoopDefinition {
  const mode = draft.executionMode !== 'standard' ? draft.executionMode : undefined;
  if (draft.isMacro) return macroToDefinition(draft, mode);
  const idToQual = new Map(draft.nodes.map((n) => [n.id, qualifiedRef(n)]));
  const nodes: Array<string | LoopGraphNode> = draft.nodes.map((n) => (
    Object.keys(n.params).length > 0 ? { ref: qualifiedRef(n), params: n.params } : qualifiedRef(n)
  ));
  const drawn: LoopGraphEdge[] = draft.edges.map((e) => ({
    source: idToQual.get(e.source) ?? e.source, target: idToQual.get(e.target) ?? e.target, condition: buildConditionDict(e),
  }));
  return {
    name: draft.name, description: draft.description, execution_mode: mode,
    graph: { entry_node: draft.nodes[0] ? qualifiedRef(draft.nodes[0]) : undefined, nodes, edges: terminalAndErrorEdges(draft, drawn), ...(mode ? { execution_mode: mode } : {}) },
    outputs: draft.outputs, ...(draft.maxCycles > 1 ? { repeat_config: { max_cycles: draft.maxCycles } } : {}),
  };
}
