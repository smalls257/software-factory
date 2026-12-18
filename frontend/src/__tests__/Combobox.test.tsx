import { describe, expect, it, vi } from 'vitest';
import { useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { Combobox, filterOptions } from '../components/shared/goalSubmit/Combobox';

const OPTIONS = [
  { value: 'org/alpha', label: 'org/alpha' },
  { value: 'org/beta', label: 'org/beta' },
  { value: 'other/gamma', label: 'other/gamma' },
];

const Harness = ({ onPick }: { onPick?: (v: string) => void }) => {
  const [value, setValue] = useState('');
  return <Combobox label="Repository" value={value} options={OPTIONS} onChange={setValue} onPick={(o) => onPick?.(o.value)} />;
};

describe('Combobox', () => {
  it('is an app-styled listbox, not a browser datalist, with autofill disabled', () => {
    const { container } = render(<Harness />);
    const input = screen.getByLabelText('Repository');
    expect(input).toHaveAttribute('role', 'combobox');
    expect(input).toHaveAttribute('autocomplete', 'off');
    expect(input).not.toHaveAttribute('list');
    expect(container.querySelector('datalist')).toBeNull();
  });

  it('shows every option on focus and filters as the user types', () => {
    render(<Harness />);
    const input = screen.getByLabelText('Repository');
    fireEvent.focus(input);
    expect(screen.getAllByRole('option')).toHaveLength(3);
    fireEvent.change(input, { target: { value: 'ORG/' } });
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual(['org/alpha', 'org/beta']);
  });

  it('selects with arrow keys and Enter, and closes on Escape', () => {
    const onPick = vi.fn();
    render(<Harness onPick={onPick} />);
    const input = screen.getByLabelText('Repository') as HTMLInputElement;
    fireEvent.focus(input);
    fireEvent.keyDown(input, { key: 'ArrowDown' });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(input.value).toBe('org/beta');
    expect(onPick).toHaveBeenCalledWith('org/beta');
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
    fireEvent.keyDown(input, { key: 'ArrowDown' });
    expect(screen.getByRole('listbox')).toBeInTheDocument();
    fireEvent.keyDown(input, { key: 'Escape' });
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
  });

  it('selects by mouse and still accepts free text', () => {
    render(<Harness />);
    const input = screen.getByLabelText('Repository') as HTMLInputElement;
    fireEvent.focus(input);
    fireEvent.mouseDown(screen.getByRole('option', { name: 'other/gamma' }));
    expect(input.value).toBe('other/gamma');
    fireEvent.change(input, { target: { value: 'my/new-repo' } });
    expect(input.value).toBe('my/new-repo');
  });

  it('does not narrow until the user types', () => {
    expect(filterOptions(OPTIONS, 'org/alpha', false)).toHaveLength(3);
    expect(filterOptions(OPTIONS, 'org/alpha', true)).toHaveLength(1);
  });
});
