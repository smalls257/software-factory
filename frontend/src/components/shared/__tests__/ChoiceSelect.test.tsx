import React, { useState } from 'react';
import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { ChoiceSelect } from '../ChoiceSelect';

const OPTIONS = ['string', 'number', 'boolean'].map((v) => ({ value: v, label: v }));

const Harness: React.FC = () => {
  const [value, setValue] = useState('string');
  return <><ChoiceSelect label="Field type" value={value} options={OPTIONS} onChange={setValue} /><output>{value}</output></>;
};

describe('ChoiceSelect', () => {
  it('draws its options in the page and picks one with the mouse', () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'Field type' }));
    expect(screen.getByRole('listbox', { name: 'Field type' })).toBeInTheDocument();
    fireEvent.mouseDown(screen.getByRole('option', { name: 'boolean' }));
    expect(screen.getByRole('status')).toHaveTextContent('boolean');
    expect(screen.queryByRole('listbox')).toBeNull();
  });

  it('works from the keyboard', () => {
    render(<Harness />);
    const button = screen.getByRole('button', { name: 'Field type' });
    fireEvent.keyDown(button, { key: 'ArrowDown' });
    fireEvent.keyDown(button, { key: 'ArrowDown' });
    fireEvent.keyDown(button, { key: 'Enter' });
    expect(screen.getByRole('status')).toHaveTextContent('number');
  });

  it('opens leftward when the control sits near the right edge of the window', () => {
    render(<Harness />);
    const button = screen.getByRole('button', { name: 'Field type' });
    button.getBoundingClientRect = () => ({ left: window.innerWidth - 50, right: window.innerWidth, top: 0, bottom: 20, width: 50, height: 20, x: 0, y: 0, toJSON: () => ({}) });
    fireEvent.click(button);
    expect(screen.getByRole('listbox').parentElement).toHaveClass('choice-select__list--right');
  });
});

describe('ChoiceSelect option hints', () => {
  it('shows an option title on hover', () => {
    render(<ChoiceSelect label="Mode" value="a" options={[{ value: 'a', label: 'Alpha', title: 'mode: a' }]} onChange={() => {}} />);
    fireEvent.click(screen.getByRole('button', { name: 'Mode' }));
    expect(screen.getByRole('option', { name: 'Alpha' })).toHaveAttribute('title', 'mode: a');
  });
});
