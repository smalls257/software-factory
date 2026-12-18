import React, { useMemo } from 'react';
import { InfoTip } from '../../components/shared/InfoTip';
import type { AgentDefinition, CatalogNode, Loop } from '../../core/catalogTypes';
import { latestLoopRef, type StudioDagNodeDraft } from '../../core/loopDslGenerator';
import { groupByName, type VersionedItem } from './versionGroups';
import { VersionedRow } from './VersionedRow';

export interface DagPaletteProps {
  currentLoopName: string;
  loops: Loop[];
  agents: AgentDefinition[];
  catalogNodes: CatalogNode[];
  onAdd: (kind: StudioDagNodeDraft['kind'], ref: string) => void;
}

interface GroupSectionProps<T extends VersionedItem> {
  heading: string;
  items: T[];
  kindOf: (item: T) => StudioDagNodeDraft['kind'];
  badgeOf: (item: T) => string;
  onAdd: DagPaletteProps['onAdd'];
}

function GroupSection<T extends VersionedItem>({ heading, items, kindOf, badgeOf, onAdd }: GroupSectionProps<T>) {
  const groups = useMemo(() => groupByName(items), [items]);
  return (
    <div className="palette-section">
      <div className="palette-heading">{heading} ({groups.length})</div>
      {groups.map((g) => {
        const shown = g.versions[0];
        return (
          <VersionedRow
            key={g.name} name={g.name} actionPrefix="+ " version={shown.version} badge={badgeOf(shown)}
            onActivate={() => onAdd(kindOf(shown), `${shown.name}@${shown.version}`)}
          />
        );
      })}
    </div>
  );
}

const SubLoopSection: React.FC<Pick<DagPaletteProps, 'currentLoopName' | 'loops' | 'onAdd'>> = ({ currentLoopName, loops, onAdd }) => (
  <div className="palette-section">
    <div className="palette-heading" title="Child loops (loop_ref): run another loop as one step">Sub-loops<InfoTip about="sub-loops" text="Other published loops you can drop in as a single step. The child loop runs to completion, then this loop continues. Nesting is limited to three levels." /></div>
    {loops.filter((l) => l.name !== currentLoopName).map((l) => {
      const ref = latestLoopRef(l);
      return (
        <button key={l.name} type="button" className="palette-chip" disabled={!ref} title={ref ?? 'No published version yet'} onClick={() => ref && onAdd('loop', ref)}>
          <span className="palette-chip-label">+ {ref ?? l.name}</span><span className="pill">{ref ? 'loop' : 'unpublished'}</span>
        </button>
      );
    })}
  </div>
);

export const DagPalette: React.FC<DagPaletteProps> = ({ currentLoopName, loops, agents, catalogNodes, onAdd }) => (
  <aside className="studio-palette" aria-label="Node palette">
    <SubLoopSection currentLoopName={currentLoopName} loops={loops} onAdd={onAdd} />
    <GroupSection heading="Agents" items={agents} kindOf={() => 'agent'} badgeOf={() => 'agent'} onAdd={onAdd} />
    <GroupSection
      heading="Git Tools & Gates" items={catalogNodes} badgeOf={(n) => n.node_type}
      kindOf={(n) => (n.node_type === 'gate' ? 'gate' : 'action')} onAdd={onAdd}
    />
  </aside>
);
