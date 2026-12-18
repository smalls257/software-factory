import React, { useMemo, useState } from 'react';
import type { CatalogNode, NodeType } from '../../core/catalogTypes';
import { groupByName } from './versionGroups';
import { VersionedRow } from './VersionedRow';

const KIND_ORDER: NodeType[] = ['action', 'gate', 'evaluator', 'agent'];

export interface CatalogNodeRailProps {
  nodes: CatalogNode[];
  activeName: string;
  onCreate: () => void;
  onSelect: (node: CatalogNode) => void;
}

function matchesQuery(node: CatalogNode, query: string): boolean {
  const needle = query.trim().toLowerCase();
  return !needle || node.name.toLowerCase().includes(needle) || (node.description ?? '').toLowerCase().includes(needle);
}

export const CatalogNodeRail: React.FC<CatalogNodeRailProps> = ({ nodes, activeName, onCreate, onSelect }) => {
  const [query, setQuery] = useState('');
  const visible = useMemo(() => nodes.filter((n) => matchesQuery(n, query)), [nodes, query]);
  return (
    <aside className="studio-list-rail" aria-label="Catalog nodes list">
      <button type="button" className="btn btn-primary btn-sm studio-rail-create" onClick={onCreate}>+ Scaffold New Node</button>
      <input className="input studio-rail-search" type="search" aria-label="Search nodes" placeholder={`Search ${groupByName(nodes).length} nodes…`} value={query} onChange={(e) => setQuery(e.target.value)} />
      {KIND_ORDER.map((kind) => {
        const groups = groupByName(visible.filter((n) => n.node_type === kind));
        if (groups.length === 0) return null;
        return (
          <section key={kind} aria-label={`${kind} nodes`}>
            <div className="palette-heading">{kind} ({groups.length})</div>
            {groups.map((g) => {
              const shown = g.versions[0];
              return (
                <VersionedRow
                  key={g.name} name={g.name} version={shown.version}
                  active={g.name === activeName}
                  onActivate={() => onSelect(shown)}
                />
              );
            })}
          </section>
        );
      })}
    </aside>
  );
};
