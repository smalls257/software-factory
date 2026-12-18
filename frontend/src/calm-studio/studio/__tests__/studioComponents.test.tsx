import React, { useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { AgentDefinition, CatalogNode } from '../../../core/catalogTypes';
import { AgentListRail } from '../AgentListRail';
import { CatalogNodeRail } from '../CatalogNodeRail';
import { ChipListInput } from '../ChipListInput';
import { GrowTextarea } from '../GrowTextarea';

const agent = (name: string, version: number): AgentDefinition => ({ name, version, is_active: true } as unknown as AgentDefinition);
const catalog = (name: string, node_type: string): CatalogNode => ({ name, version: 1, node_type, description: `${name} desc` } as unknown as CatalogNode);

describe('AgentListRail', () => {
  it('renders one row per agent at its newest version only, and opens that version', () => {
    const onSelect = vi.fn();
    const agents = [agent('coder', 1), agent('coder', 2), agent('coder', 3), agent('reviewer', 1)];
    const { container } = render(<AgentListRail agents={agents} activeName="coder" onCreate={vi.fn()} onSelect={onSelect} />);
    expect(container.querySelectorAll('.versioned-row')).toHaveLength(2);
    expect(container.querySelectorAll('.versioned-row.active')).toHaveLength(1);
    expect(screen.queryByRole('button', { name: 'Version of coder' })).toBeNull();
    expect(screen.getByText('v3')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'coder' }));
    expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ name: 'coder', version: 3 }));
  });
});

describe('CatalogNodeRail', () => {
  it('filters by search text and groups by kind', () => {
    render(<CatalogNodeRail nodes={[catalog('open_pr', 'action'), catalog('lint_gate', 'gate')]} activeName="" onCreate={vi.fn()} onSelect={vi.fn()} />);
    expect(screen.getByText('action (1)')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Search nodes'), { target: { value: 'lint' } });
    expect(screen.queryByText('open_pr')).not.toBeInTheDocument();
    expect(screen.getByText('lint_gate')).toBeInTheDocument();
  });
});

describe('ChipListInput', () => {
  const Harness: React.FC = () => {
    const [values, setValues] = useState<string[]>(['a']);
    return <ChipListInput id="x" label="Items" values={values} onChange={setValues} />;
  };
  it('commits a chip on Enter and removes it on click', () => {
    render(<Harness />);
    const input = screen.getByLabelText('Items');
    fireEvent.change(input, { target: { value: 'b' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(screen.getByText('b')).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText('Remove a'));
    expect(screen.queryByText('a')).not.toBeInTheDocument();
  });
});

describe('GrowTextarea', () => {
  it('opens the shared content viewer for pop-out', () => {
    render(<GrowTextarea id="p" label="System Prompt" value={'line one\nline two'} onChange={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Pop out System Prompt' }));
    expect(screen.getByRole('dialog', { name: 'System Prompt' })).toBeInTheDocument();
  });
});
