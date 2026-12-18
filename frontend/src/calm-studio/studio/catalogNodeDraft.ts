import type { CatalogNode, GatePolicy, NodeType } from '../../core/catalogTypes';
import { STARTER_ACTIONS } from '../../core/starterLibrary';

export interface NodeSchemaDraft {
  name: string;
  version: number;
  isNew: boolean;
  nodeType: NodeType;
  gatePolicy: GatePolicy;
  description: string;
  functionRef: string;
  readsCsv: string;
  writesCsv: string;
}

export function toNodeDraft(node: CatalogNode | null): NodeSchemaDraft {
  return {
    name: node?.name ?? STARTER_ACTIONS.checkHealthUrl,
    version: node?.version ?? 1,
    isNew: !node,
    nodeType: node?.node_type ?? 'action',
    gatePolicy: node?.gate_policy ?? 'fail_closed',
    description: node?.description ?? 'Custom action node',
    functionRef: node?.function_ref ?? 'factory.catalog_nodes.custom_node.NODE_IMPL.run',
    readsCsv: (node?.reads ?? []).join(', '),
    writesCsv: (node?.writes ?? []).join(', '),
  };
}

export function parseCsv(raw: string): string[] {
  return raw.split(',').map((s) => s.trim()).filter(Boolean);
}

export function appendCsvToken(csv: string, token: string): string {
  const existing = parseCsv(csv);
  return existing.includes(token) ? csv : [...existing, token].join(', ');
}

export function generatePythonCatalogNodeScaffold(draft: NodeSchemaDraft): string {
  const reads = parseCsv(draft.readsCsv);
  const writes = parseCsv(draft.writesCsv);
  const outInit = writes.map((w) => `            "${w}": True,`).join('\n') || '            "ok": True,';
  return `"""Catalog node: ${draft.name} — ${draft.description}"""\n\nfrom __future__ import annotations\nfrom typing import Any\n\n\nclass _NodeRunner:\n    name = "${draft.name}"\n    reads = ${JSON.stringify(reads)}\n    writes = ${JSON.stringify(writes)}\n\n    async def run(self, state: dict[str, Any]) -> dict[str, Any]:\n        params = state.get("params") or {}\n        _ = params\n        return {\n${outInit}\n        }\n\n\nNODE_IMPL = _NodeRunner()\n`;
}


export const GATE_POLICY_SENTENCES: Record<GatePolicy, string> = {
  fail_closed: 'If this gate cannot decide, the run is blocked.',
  fail_open: 'If this gate cannot decide, the run continues.',
  route_to_human: 'If this gate cannot decide, a person is asked to decide.',
};

export const GATE_POLICY_LABELS: Record<GatePolicy, string> = {
  fail_closed: 'Block the run',
  fail_open: 'Let the run continue',
  route_to_human: 'Ask a person',
};
