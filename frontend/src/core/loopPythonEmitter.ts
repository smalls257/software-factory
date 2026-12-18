import type { StudioDagEdgeDraft, StudioDagNodeDraft, StudioLoopDraft } from './loopDslGenerator';

export function pyIdent(raw: string): string {
  return raw.replace(/[^a-zA-Z0-9_]/g, '_').replace(/^([0-9])/, '_$1') || 'step';
}

function escapePythonString(value: string): string {
  return value
    .replace(/\\/g, '\\\\')
    .replace(/"/g, '\\"')
    .replace(/\n/g, '\\n')
    .replace(/\r/g, '\\r')
    .replace(/\t/g, '\\t');
}

export function toPythonLiteral(val: unknown): string {
  if (val === null || val === undefined) return 'None';
  if (typeof val === 'boolean') return val ? 'True' : 'False';
  if (typeof val === 'number') return Number.isFinite(val) ? String(val) : 'None';
  if (typeof val === 'string') return `"${escapePythonString(val)}"`;
  if (Array.isArray(val)) return `[${val.map(toPythonLiteral).join(', ')}]`;
  if (typeof val === 'object') {
    const entries = Object.entries(val as Record<string, unknown>)
      .filter(([, entryVal]) => entryVal !== undefined)
      .map(([k, entryVal]) => `${toPythonLiteral(k)}: ${toPythonLiteral(entryVal)}`);
    return `{${entries.join(', ')}}`;
  }
  return toPythonLiteral(String(val));
}

function pyEdgeCond(e: StudioDagEdgeDraft): string {
  if (e.conditionKind === 'on_error') return 'when("error", "is_not_null")';
  if (e.conditionKind === 'always') return 'ALWAYS';
  if (e.conditionKind === 'field_eq' || e.conditionKind === 'field_neq') {
    const op = e.conditionKind === 'field_neq' ? 'neq' : 'eq';
    const v = e.value === 'true' ? 'True' : e.value === 'false' ? 'False' : toPythonLiteral(e.value);
    return `all_of(when("error", "is_null"), when(${toPythonLiteral(e.field || 'gate_passed')}, "${op}", ${v}))`;
  }
  return 'when("error", "is_null")';
}

function generateMacroPython(draft: StudioLoopDraft, modeLine: string, outs: string): string {
  const phases = draft.phases.map((st) => {
    const env = st.environment ? `\n            environment=${toPythonLiteral(st.environment)},` : '';
    const fail = st.onFailure ? `\n            on_failure=${toPythonLiteral(st.onFailure)},` : '';
    const lc = st.slotName ? `"\${${st.slotName}}"` : toPythonLiteral(st.childLoopRef);
    return `        phase(\n            ${toPythonLiteral(st.id)},\n            type=${toPythonLiteral(st.type || st.id)},\n            name=${toPythonLiteral(st.name)},${env}\n            lifecycles=[${lc}],\n            gate=phase_gate.${pyIdent(st.gateType || 'all_tasks_completed')}(),${fail}\n        ),`;
  }).join('\n');
  const slots = draft.phases
    .filter((s) => s.slotName)
    .map((s) => `        slot(${toPythonLiteral(s.slotName)}, type="lifecycle_ref", default=${toPythonLiteral(s.childLoopRef)}),`)
    .join('\n');
  return `from factory_sdk.dsl import loop, phase, phase_gate, slot\n\n\n@loop(\n    name=${toPythonLiteral(draft.name)},\n    description=${toPythonLiteral(draft.description)},${modeLine}\n)\ndef ${pyIdent(draft.name)}():\n    return loop.phases(\n${phases}\n        slots=[\n${slots}\n        ],\n        repeat_config={"max_cycles": ${draft.maxCycles}},\n    ).outputs(${outs})\n`;
}

export function generatePythonLoopDsl(draft: StudioLoopDraft): string {
  const modeLine = draft.executionMode !== 'standard' ? `\n    execution_mode=${toPythonLiteral(draft.executionMode)},` : '';
  const outs = (draft.outputs.length ? draft.outputs : ['error']).map((o) => toPythonLiteral(o)).join(', ');
  if (draft.isMacro) return generateMacroPython(draft, modeLine, outs);
  const fnMap: Record<StudioDagNodeDraft['kind'], string> = { agent: 'agent', loop: 'loop_ref', gate: 'gate', action: 'action' };
  const decls = draft.nodes.map((n) => {
    const hasParams = Object.keys(n.params).length > 0;
    const paramsArg = hasParams ? `, params=${toPythonLiteral(n.params)}` : '';
    return `    ${pyIdent(n.id)} = ${fnMap[n.kind]}(${toPythonLiteral(n.ref)}${paramsArg})`;
  }).join('\n');
  const hasOut = new Set(draft.edges.map((e) => e.source));
  const edgeLines = draft.edges.map((e) => `            (${pyIdent(e.source)}.id, ${pyIdent(e.target)}.id, ${pyEdgeCond(e)}),`);
  for (const n of draft.nodes) {
    if (!hasOut.has(n.id)) edgeLines.push(`            (${pyIdent(n.id)}.id, "END", when("error", "is_null")),`);
  }
  const entry = draft.nodes[0] ? `${pyIdent(draft.nodes[0].id)}.id` : '"END"';
  return `from factory_sdk.dsl import ALWAYS, action, agent, all_of, build_graph, gate, loop, loop_ref, when\n\n\n@loop(\n    name=${toPythonLiteral(draft.name)},\n    description=${toPythonLiteral(draft.description)},${modeLine}\n)\ndef ${pyIdent(draft.name)}():\n${decls || '    pass'}\n\n    return build_graph(\n        entry=${entry},\n        nodes=[${draft.nodes.map((n) => pyIdent(n.id)).join(', ')}],\n        edges=[\n${edgeLines.join('\n')}\n        ],\n    ).outputs(${outs})\n`;
}
