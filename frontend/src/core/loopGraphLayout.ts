import { Graph, layout } from '@dagrejs/dagre';
import type { StudioDagEdgeDraft, StudioDagNodeDraft } from './loopDslGenerator';

// Matches the canvas node card: min-width 176px plus padding; kind chip, two text lines and the failure line.
const NODE_WIDTH = 200;
const NODE_HEIGHT = 92;
const ORIGIN = { x: 40, y: 40 };
const HANDLER_ROW_GAP = 90;

/** Layered top-to-bottom layout (the studio canvas is taller than wide; a 17-step loop laid out
 *  sideways shrank to unreadable at fit) with crossing reduction, so the main path reads in order.
 *  Failure handlers sit in their own row underneath (see failureHandlerIds). */
export function layoutLoopGraph(nodes: StudioDagNodeDraft[], edges: StudioDagEdgeDraft[]): StudioDagNodeDraft[] {
  const handlers = failureHandlerIds(nodes, edges);
  const flowNodes = nodes.filter((n) => !handlers.has(n.id));
  const graph = buildLayoutGraph(flowNodes, edges.filter((e) => e.conditionKind !== 'on_error'));
  layout(graph);
  const placed = new Map(flowNodes.map((n) => [n.id, topLeft(graph.node(n.id))]));
  placeHandlerRow(nodes.filter((n) => handlers.has(n.id)), placed);
  return nodes.map((n) => ({ ...n, ...placed.get(n.id)! }));
}

/** Steps reached only by failure routes (publish the failed work, ask a person). Every step can fail
 *  into them, so letting them take part in the layout stretched the main flow toward them. */
export function failureHandlerIds(nodes: StudioDagNodeDraft[], edges: StudioDagEdgeDraft[]): Set<string> {
  const incoming = (id: string) => edges.filter((e) => e.target === id);
  return new Set(nodes.map((n) => n.id).filter((id) => incoming(id).length > 0 && incoming(id).every((e) => e.conditionKind === 'on_error')));
}

function topLeft(center: { x: number; y: number }): { x: number; y: number } {
  return { x: Math.round(ORIGIN.x + center.x - NODE_WIDTH / 2), y: Math.round(ORIGIN.y + center.y - NODE_HEIGHT / 2) };
}

function placeHandlerRow(handlers: StudioDagNodeDraft[], placed: Map<string, { x: number; y: number }>): void {
  const positions = [...placed.values()];
  const rowY = positions.length ? Math.max(...positions.map((p) => p.y)) + NODE_HEIGHT + HANDLER_ROW_GAP : ORIGIN.y;
  const rowX = positions.length ? Math.min(...positions.map((p) => p.x)) : ORIGIN.x;
  handlers.forEach((h, i) => placed.set(h.id, { x: rowX + i * (NODE_WIDTH + 40), y: rowY }));
}

function buildLayoutGraph(nodes: StudioDagNodeDraft[], edges: StudioDagEdgeDraft[]): Graph {
  const graph = new Graph({ multigraph: true });
  graph.setGraph({ rankdir: 'TB', nodesep: 40, ranksep: 70, ranker: 'network-simplex' });
  graph.setDefaultEdgeLabel(() => ({}));
  for (const n of nodes) graph.setNode(n.id, { width: NODE_WIDTH, height: NODE_HEIGHT });
  const loopBacks = findLoopBackEdges(nodes, edges);
  for (const e of edges) {
    if (loopBacks.has(e.id) || !graph.hasNode(e.source) || !graph.hasNode(e.target)) continue;
    graph.setEdge(e.source, e.target, { weight: 2, minlen: 1 }, e.id);
  }
  return graph;
}

/** Edges that return to a step already on the current path (rework, retry). They are left out of
 *  ranking so the entry stays on top; letting the layout break cycles itself reversed arbitrary edges
 *  and put the entry step at the bottom. Success paths are walked first so they form the spine. */
export function findLoopBackEdges(nodes: StudioDagNodeDraft[], edges: StudioDagEdgeDraft[]): Set<string> {
  const outgoing = groupOutgoing(edges);
  const onPath = new Set<string>();
  const done = new Set<string>();
  const loopBacks = new Set<string>();
  const visit = (id: string): void => {
    onPath.add(id);
    for (const e of outgoing.get(id) ?? []) {
      if (onPath.has(e.target)) loopBacks.add(e.id);
      else if (!done.has(e.target)) visit(e.target);
    }
    onPath.delete(id);
    done.add(id);
  };
  for (const start of entryFirst(nodes, edges)) if (!done.has(start)) visit(start);
  return loopBacks;
}

function groupOutgoing(edges: StudioDagEdgeDraft[]): Map<string, StudioDagEdgeDraft[]> {
  const failureLast = [...edges].sort((a, b) => Number(a.conditionKind === 'on_error') - Number(b.conditionKind === 'on_error'));
  const outgoing = new Map<string, StudioDagEdgeDraft[]>();
  for (const e of failureLast) outgoing.set(e.source, [...(outgoing.get(e.source) ?? []), e]);
  return outgoing;
}

/** Steps nothing points to come first (the entry), then the rest so unreachable steps still get walked. */
function entryFirst(nodes: StudioDagNodeDraft[], edges: StudioDagEdgeDraft[]): string[] {
  const targeted = new Set(edges.map((e) => e.target));
  const ids = nodes.map((n) => n.id);
  return [...ids.filter((id) => !targeted.has(id)), ...ids.filter((id) => targeted.has(id))];
}
