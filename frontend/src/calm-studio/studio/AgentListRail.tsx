import React, { useMemo } from 'react';
import type { AgentDefinition } from '../../core/catalogTypes';
import { groupByName } from './versionGroups';
import { VersionedRow } from './VersionedRow';

interface AccessBadge { label: string; explanation: string }

export function describeWorkspaceAccess(ag: AgentDefinition): AccessBadge {
  const ro = ag.execution_environment?.readonly;
  if (ro === true) return { label: 'Read-only', explanation: 'Observer: can read the workspace but never change it.' };
  if (Array.isArray(ro)) return { label: 'Tests protected', explanation: 'Read/write, except the listed protected paths (such as tests).' };
  return { label: 'Read/write', explanation: 'Full read/write access to its sandbox workspace.' };
}

export interface AgentListRailProps {
  agents: AgentDefinition[];
  activeName: string;
  onCreate: () => void;
  onSelect: (ag: AgentDefinition) => void;
}

export const AgentListRail: React.FC<AgentListRailProps> = ({ agents, activeName, onCreate, onSelect }) => {
  const groups = useMemo(() => groupByName(agents), [agents]);
  return (
    <aside className="studio-list-rail" aria-label="Org agents list">
      <button type="button" className="btn btn-primary btn-sm studio-rail-create" onClick={onCreate}>+ New Agent</button>
      {groups.map((group) => {
        const isActive = group.name === activeName;
        const shown = group.versions[0];
        const access = describeWorkspaceAccess(shown);
        return (
          <VersionedRow
            key={group.name} name={group.name} version={shown.version} active={isActive} badge={access.label} badgeTitle={access.explanation}
            onActivate={() => onSelect(shown)}
          />
        );
      })}
    </aside>
  );
};
