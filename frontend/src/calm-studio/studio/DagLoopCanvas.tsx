import React, { useMemo, useState } from 'react';
import {
  Background, Controls, Handle, Position, ReactFlow,
  type Connection, type Node, type NodeProps, type OnNodesChange,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import type { AgentDefinition, CatalogNode, Loop, LoopVersion } from '../../core/catalogTypes';
import { type StudioDagEdgeDraft, type StudioDagNodeDraft, type StudioLoopDraft } from '../../core/loopDslGenerator';
import { toReactFlowNodes, type DagFlowNodeData } from './dagFlowAdapters';
import { edgesToDraw, failureTargetsBySource, toReactFlowEdges } from './dagEdges';
import { DAG_EDGE_TYPES, DagEdgeLegend } from './DagEdge';
import { DagPalette } from './DagPalette';
import { layoutLoopGraph } from '../../core/loopGraphLayout';
import { ResizableColumns } from '../layout/ResizableColumns';
import { STUDIO_INSPECTOR_PANEL, STUDIO_PALETTE_PANEL } from '../layout/panelSpecs';

const CalmDagNode: React.FC<NodeProps> = ({ data }) => {
  const d = data as DagFlowNodeData;
  return (
    <div className={`dag-rf-node${d.selected ? ' selected' : ''}`}>
      <Handle type="target" position={Position.Top} aria-label={`${d.id} input port`} />
      <span className={`dag-node-kind kind-${d.kind}`}>{d.kind}</span>
      <div className="dag-node-name">{d.id}</div>
      <div className="dag-node-sub">{d.ref}</div>
      {d.failureTargets.length > 0 && <div className="dag-node-failure">on error → {d.failureTargets.join(', ')}</div>}
      <Handle type="source" position={Position.Bottom} aria-label={`${d.id} output port`} />
    </div>
  );
};

const NODE_TYPES = { calmDagNode: CalmDagNode };

// Fitting a whole long loop shrinks its text past reading, so the canvas opens on the first steps
// of the flow at a readable zoom; the rest is a scroll or the fit-view control away.
const OPENING_STEP_COUNT = 7;

function openingNodes(nodes: StudioDagNodeDraft[]): Array<{ id: string }> {
  return [...nodes].sort((a, b) => a.y - b.y).slice(0, OPENING_STEP_COUNT).map((n) => ({ id: n.id }));
}

export interface DagLoopCanvasProps {
  draft: StudioLoopDraft;
  loops: Loop[];
  agents: AgentDefinition[];
  catalogNodes: CatalogNode[];
  knownLoopVersions?: Record<string, LoopVersion>;
  selectedNodeId: string | null;
  selectedEdgeId: string | null;
  onSelectNode: (id: string | null) => void;
  onSelectEdge: (id: string | null) => void;
  onUpdateDraft: (next: StudioLoopDraft) => void;
  inspector: React.ReactNode;
}

export const DagLoopCanvas: React.FC<DagLoopCanvasProps> = ({
  draft, loops, agents, catalogNodes,
  selectedNodeId, selectedEdgeId, onSelectNode, onSelectEdge, onUpdateDraft, inspector,
}) => {
  const [showFailureRoutes, setShowFailureRoutes] = useState(false);
  // React Flow fits the view only on mount, so a new loop or a re-arrange remounts it to fit again.
  const [arrangeCount, setArrangeCount] = useState(0);
  const failureTargets = useMemo(() => (showFailureRoutes ? new Map<string, string[]>() : failureTargetsBySource(draft.edges)), [draft.edges, showFailureRoutes]);
  const rfNodes = useMemo(() => toReactFlowNodes(draft.nodes, selectedNodeId, failureTargets), [draft.nodes, selectedNodeId, failureTargets]);
  const rfEdges = useMemo(() => toReactFlowEdges(edgesToDraw(draft.edges, showFailureRoutes), selectedEdgeId), [draft.edges, showFailureRoutes, selectedEdgeId]);

  const addPaletteNode = (kind: StudioDagNodeDraft['kind'], ref: string) => {
    const duplicate = draft.nodes.find((n) => n.kind === kind && n.ref === ref);
    if (duplicate) {
      onSelectEdge(null);
      onSelectNode(duplicate.id);
      return;
    }

    const base = ref.split('@')[0].replace(/[^a-zA-Z0-9_]/g, '_') || 'node';
    let candidate = base;
    let suffix = 2;
    while (draft.nodes.some((n) => n.id === candidate)) {
      candidate = `${base}_${suffix}`;
      suffix += 1;
    }

    const nextNode: StudioDagNodeDraft = {
      id: candidate, kind, ref, params: {},
      x: 70 + (draft.nodes.length % 4) * 220,
      y: 100 + Math.floor(draft.nodes.length / 4) * 150,
    };
    const nextEdges = [...draft.edges];
    const prevNode = draft.nodes[draft.nodes.length - 1];
    if (prevNode) {
      nextEdges.push({ id: `e-${Date.now()}`, source: prevNode.id, target: candidate, conditionKind: 'on_success', field: '', value: '' });
    }
    onUpdateDraft({ ...draft, nodes: [...draft.nodes, nextNode], edges: nextEdges });
    onSelectEdge(null);
    onSelectNode(candidate);
  };

  const handleNodesChange: OnNodesChange<Node<DagFlowNodeData>> = (changes) => {
    const list = Array.from(changes);
    let changed = false;
    const nextNodes = draft.nodes.map((node) => {
      const posChange = list.find((c) => c.type === 'position' && c.id === node.id && c.position);
      if (!posChange || posChange.type !== 'position' || !posChange.position) return node;
      changed = true;
      return { ...node, x: Math.round(posChange.position.x), y: Math.round(posChange.position.y) };
    });
    if (changed) onUpdateDraft({ ...draft, nodes: nextNodes });
  };

  const handleConnect = (conn: Connection) => {
    if (!conn.source || !conn.target || conn.source === conn.target) return;
    const newEdge: StudioDagEdgeDraft = {
      id: `e-${Date.now()}`, source: conn.source, target: conn.target,
      conditionKind: 'on_success', field: '', value: '',
    };
    onUpdateDraft({ ...draft, edges: [...draft.edges, newEdge] });
    onSelectNode(null);
    onSelectEdge(newEdge.id);
  };

  return (
    <ResizableColumns className="studio-body" left={STUDIO_PALETTE_PANEL} right={STUDIO_INSPECTOR_PANEL}>
      <DagPalette currentLoopName={draft.name} loops={loops} agents={agents} catalogNodes={catalogNodes} onAdd={addPaletteNode} />

      <div className="dag-flow-host" data-testid="dag-flow-canvas" style={{ width: '100%', height: '100%', minHeight: 520 }}>
        <ReactFlow
          key={`${draft.name}@${draft.version}#${arrangeCount}`}
          nodes={rfNodes} edges={rfEdges} nodeTypes={NODE_TYPES} edgeTypes={DAG_EDGE_TYPES}
          onNodesChange={handleNodesChange} onConnect={handleConnect}
          onNodeClick={(_, node) => { onSelectEdge(null); onSelectNode(node.id); }}
          onEdgeClick={(_, edge) => { onSelectNode(null); onSelectEdge(edge.id); }}
          onPaneClick={() => { onSelectNode(null); onSelectEdge(null); }}
          fitView fitViewOptions={{ padding: 0.1, maxZoom: 1, nodes: openingNodes(draft.nodes) }} minZoom={0.2} panOnScroll
        >
          <Background gap={22} size={1} />
          <Controls showInteractive={false} />
        </ReactFlow>
        <div className="dag-canvas-tools">
          <div style={{ display: 'flex', gap: 6, alignItems: 'flex-start' }}>
            <button type="button" className="btn btn-sm" aria-pressed={showFailureRoutes} title="Failure routes are listed on each step; show them as red lines instead" onClick={() => setShowFailureRoutes((shown) => !shown)}>
              {showFailureRoutes ? 'Hide failure lines' : 'Show failure lines'}
            </button>
            <DagEdgeLegend />
            <button type="button" className="btn btn-sm" title="Arrange steps top to bottom in flow order" onClick={() => { onUpdateDraft({ ...draft, nodes: layoutLoopGraph(draft.nodes, draft.edges) }); setArrangeCount((n) => n + 1); }}>Auto-arrange</button>
          </div>
        </div>
      </div>

      {inspector}
    </ResizableColumns>
  );
};
