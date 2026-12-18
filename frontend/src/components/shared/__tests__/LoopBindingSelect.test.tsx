import React, { useState } from 'react';
import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { LoopBindingSelect } from '../LoopBindingSelect';
import { chooseOption } from '../../../__tests__/chooseOption';

const PUBLISHED = { alpha_loop: [6, 5, 3], gamma_loop: [8], draft_loop: [] };

const Harness: React.FC<{ initial: string }> = ({ initial }) => {
  const [value, setValue] = useState(initial);
  return <><LoopBindingSelect label="Target Loop" value={value} publishedVersions={PUBLISHED} onChange={setValue} /><output>{value}</output></>;
};

const openLabels = () => {
  fireEvent.click(screen.getByRole('button', { name: 'Target Loop' }));
  return screen.getAllByRole('option').map((o) => o.textContent);
};

describe('LoopBindingSelect', () => {
  it('offers each published loop as always-newest or pinned to its newest version, in one list', () => {
    render(<Harness initial="alpha_loop@6" />);
    expect(openLabels()).toEqual(['alpha_loop · always newest (v6)', 'alpha_loop@6', 'gamma_loop · always newest (v8)', 'gamma_loop@8']);
  });

  it('adds older versions when "Show all versions" is checked, keeping the list open', () => {
    render(<Harness initial="alpha_loop@6" />);
    openLabels();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show all versions' }));
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual([
      'alpha_loop · always newest (v6)', 'alpha_loop@6', 'alpha_loop@5', 'alpha_loop@3', 'gamma_loop · always newest (v8)', 'gamma_loop@8',
    ]);
    fireEvent.mouseDown(screen.getByRole('option', { name: 'alpha_loop@3' }));
    expect(screen.getByRole('status')).toHaveTextContent('alpha_loop@3');
  });

  it('saves name@latest for always newest', () => {
    render(<Harness initial="alpha_loop@6" />);
    chooseOption('Target Loop', 'gamma_loop · always newest (v8)');
    expect(screen.getByRole('status')).toHaveTextContent('gamma_loop@latest');
  });

  it('shows an existing older pin as selected without listing other older versions', () => {
    render(<Harness initial="alpha_loop@5" />);
    expect(screen.getByRole('button', { name: 'Target Loop' })).toHaveTextContent('alpha_loop@5');
    expect(openLabels()).not.toContain('alpha_loop@3');
  });

  it('closes on Escape while the checkbox has focus', () => {
    render(<Harness initial="alpha_loop@6" />);
    openLabels();
    const box = screen.getByRole('checkbox', { name: 'Show all versions' });
    box.focus();
    fireEvent.keyDown(box, { key: 'Escape' });
    expect(screen.queryByRole('listbox')).toBeNull();
  });
});
