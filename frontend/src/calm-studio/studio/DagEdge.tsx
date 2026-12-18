import React from 'react';
import { BaseEdge, EdgeLabelRenderer, getSmoothStepPath, type EdgeProps } from '@xyflow/react';
import { EDGE_TONE_COLORS, SELECTED_EDGE_COLOR, type DagEdgeData } from './dagEdges';

/** Right-angled edge (bezier curves through a layered layout read as tangled wire); a label, when the
 *  edge has one, sits on an opaque chip on the line and hover reveals the full condition. */
export const DagEdge: React.FC<EdgeProps> = (props) => {
  const d = props.data as DagEdgeData;
  const [path, midX, midY] = getSmoothStepPath({ ...props, borderRadius: 10, offset: 18 });
  const stroke = d.selected ? SELECTED_EDGE_COLOR : EDGE_TONE_COLORS[d.tone];
  // Flow runs downward, so an edge that climbs is a loop back (rework, retry); dashing it separates it from the main path.
  const loopsBack = props.targetY < props.sourceY;
  const label = loopsBack ? { x: midX, y: midY } : aboveTarget(props);
  return (
    <>
      <BaseEdge id={props.id} path={path} style={{ stroke, strokeWidth: d.selected ? 2.4 : 1.7, strokeDasharray: loopsBack ? '6 4' : undefined }} markerEnd={props.markerEnd} />
      {d.text && d.showLabel && <EdgeLabelRenderer>
        <div
          className={`dag-edge-label tone-${d.tone}${d.selected ? ' selected' : ''}`} title={d.rawLabel}
          style={{ transform: `translate(-50%, -50%) translate(${label.x}px, ${label.y}px)` }}
        >
          {d.text}
        </div>
      </EdgeLabelRenderer>}
    </>
  );
};

/** A downward step edge drops from the source, runs sideways, then drops into the target. The path's
 *  own midpoint is on the sideways run, which edges share and where they join, and a point partway
 *  down a long drop floats beside unrelated steps. Every edge into a step ends on the same short line
 *  above it, so the step's one chip sits there. */
function aboveTarget(p: EdgeProps): { x: number; y: number } {
  return { x: p.targetX, y: p.targetY - 16 };
}

export const DAG_EDGE_TYPES = { calmDagEdge: DagEdge };

const LEGEND_ITEMS: ReadonlyArray<{ tone: keyof typeof EDGE_TONE_COLORS; text: string }> = [
  { tone: 'success', text: 'Grey: runs after the step succeeds, or always' },
  { tone: 'error', text: 'Red: runs only when the step fails' },
  { tone: 'conditional', text: 'Amber: runs when a state field matches' },
];

// Collapsed by default: open, it covered the top of the flow, where the canvas starts.
export const DagEdgeLegend: React.FC = () => (
  <details className="dag-legend-toggle">
    <summary className="btn btn-sm">Line key</summary>
    <ul className="dag-legend" aria-label="Edge color legend">
      {LEGEND_ITEMS.map((item) => (
        <li key={item.tone}><span className="dag-legend-swatch" style={{ background: EDGE_TONE_COLORS[item.tone] }} />{item.text}</li>
      ))}
      <li><span className="dag-legend-swatch" style={{ background: `repeating-linear-gradient(90deg, ${EDGE_TONE_COLORS.success} 0 5px, transparent 5px 8px)` }} />Dashed: loops back to an earlier step</li>
    </ul>
  </details>
);
