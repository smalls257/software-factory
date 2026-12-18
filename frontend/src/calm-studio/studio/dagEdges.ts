import type { Edge } from '@xyflow/react';
import { formatConditionLabel, type StudioDagEdgeDraft, type StudioEdgeConditionKind } from '../../core/loopDslGenerator';

export type EdgeTone = 'success' | 'error' | 'conditional';

export interface DagEdgeData extends Record<string, unknown> {
  text: string;
  rawLabel: string;
  tone: EdgeTone;
  selected: boolean;
  /** Only the first labeled edge into a step draws the step's chip (see targetChips). */
  showLabel: boolean;
}

export const EDGE_TONE_COLORS: Record<EdgeTone, string> = { success: '#94a3b8', error: '#dc2626', conditional: '#d97706' };
export const SELECTED_EDGE_COLOR = '#2563eb';

function toneOf(kind: StudioEdgeConditionKind): EdgeTone {
  if (kind === 'on_error') return 'error';
  return kind === 'field_eq' || kind === 'field_neq' ? 'conditional' : 'success';
}

/** Plain-language label; the raw condition stays available as a tooltip. A plain success edge gets
 *  no chip: grey already says "on success" (see the legend), and a chip on every edge buried the rest. */
function readableLabel(edge: StudioDagEdgeDraft): string {
  if (edge.conditionKind === 'on_success') return '';
  if (edge.conditionKind === 'on_error') return 'on error';
  return shortConditionLabel(edge.conditionKind, edge.field, edge.value);
}

/** The value alone usually says it ("passed", "python"); a true/false flag reads as the flag's name.
 *  The full condition stays in the chip's tooltip. */
export function shortConditionLabel(kind: StudioEdgeConditionKind, field: string, value: string): string {
  const negated = kind === 'field_neq';
  if (value === 'true' || value === 'false') return (value === 'true') !== negated ? field : `not ${field}`;
  return negated ? `not ${value}` : value || field;
}

/** Steps whose failure is routed elsewhere, by source step. Most loops send every step's failure
 *  to the same one or two handlers, so drawing each route as a line crosses the whole canvas. */
export function failureTargetsBySource(edges: StudioDagEdgeDraft[]): Map<string, string[]> {
  const targets = new Map<string, string[]>();
  for (const e of edges.filter((edge) => edge.conditionKind === 'on_error')) {
    targets.set(e.source, [...(targets.get(e.source) ?? []), e.target]);
  }
  return targets;
}

/** Hidden failure routes are listed on their source step instead (see failureTargetsBySource). */
export function edgesToDraw(edges: StudioDagEdgeDraft[], showFailureRoutes: boolean): StudioDagEdgeDraft[] {
  return showFailureRoutes ? edges : edges.filter((e) => e.conditionKind !== 'on_error');
}

interface TargetChip { ownerId: string; text: string; detail: string }

/** One chip per step, on the short line just above it that every edge into the step shares. Separate
 *  chips there stacked up onto the joins, so distinct conditions read "a or b" (any of them leads here),
 *  and the tooltip says which step sends which condition. */
function targetChips(edges: StudioDagEdgeDraft[]): Map<string, TargetChip> {
  const chips = new Map<string, TargetChip>();
  for (const e of edges.filter((edge) => readableLabel(edge))) {
    const detail = `${e.source}: ${formatConditionLabel(e.conditionKind, e.field, e.value)}`;
    const chip = chips.get(e.target);
    if (!chip) { chips.set(e.target, { ownerId: e.id, text: readableLabel(e), detail }); continue; }
    const texts = chip.text.split(' or ');
    chips.set(e.target, { ...chip, text: texts.includes(readableLabel(e)) ? chip.text : `${chip.text} or ${readableLabel(e)}`, detail: `${chip.detail}\n${detail}` });
  }
  return chips;
}

export function toReactFlowEdges(edges: StudioDagEdgeDraft[], selectedEdgeId: string | null): Edge[] {
  const chips = targetChips(edges);
  return edges.map((e) => {
    const chip = chips.get(e.target);
    const owns = chip?.ownerId === e.id;
    const data: DagEdgeData = {
      text: owns ? chip.text : readableLabel(e), rawLabel: owns ? chip.detail : formatConditionLabel(e.conditionKind, e.field, e.value),
      tone: toneOf(e.conditionKind), selected: e.id === selectedEdgeId, showLabel: owns,
    };
    return { id: e.id, source: e.source, target: e.target, type: 'calmDagEdge', selected: data.selected, data };
  });
}
