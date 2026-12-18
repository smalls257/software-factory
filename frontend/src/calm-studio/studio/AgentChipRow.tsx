import React from 'react';
import { useFactory } from '../../state/useFactoryStore';

export interface AgentChipRowProps {
  label: string;
  available: string[];
  selected: string[];
  onToggle: (name: string) => void;
}

const EmptyRegistryHint: React.FC = () => {
  const { actions } = useFactory();
  return (
    <span className="field-hint">
      None registered yet.{' '}
      <button type="button" className="crumb-link" onClick={() => actions.switchShell('registry')}>Open Org Registry</button>
    </span>
  );
};

export const AgentChipRow: React.FC<AgentChipRowProps> = ({ label, available, selected, onToggle }) => (
  <div className="field-group">
    <span className="field-label">{label}</span>
    <div className="chip-toggle-wrap">
      {available.length === 0 && <EmptyRegistryHint />}
      {available.map((n) => (
        <button key={n} type="button" className={`chip-toggle${selected.includes(n) ? ' on' : ''}`} onClick={() => onToggle(n)}>
          {selected.includes(n) ? '✓ ' : '+ '}{n}
        </button>
      ))}
    </div>
  </div>
);
