import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { jsonToViewLines } from '../../../core/viewLines';
import { ContentViewer } from '../ContentViewer';
import { JsonPane } from '../JsonPane';

describe('ContentViewer', () => {
  it('filters lines with the search box and closes on Escape', () => {
    const onClose = vi.fn();
    render(<ContentViewer title="state" lines={jsonToViewLines({ alpha: 1, beta: 2 })} onClose={onClose} />);
    fireEvent.change(screen.getByLabelText('Search content'), { target: { value: 'beta' } });
    expect(screen.getByText('1 / 1 matches')).toBeTruthy();
    expect(document.querySelectorAll('.cv-line')).toHaveLength(4);
    expect(document.querySelector('[data-current]')?.textContent).toBe('beta');
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onClose).toHaveBeenCalled();
  });

  it('copies the visible text', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    render(<ContentViewer title="state" lines={jsonToViewLines({ a: 1 })} onClose={() => {}} />);
    fireEvent.click(screen.getByText('Copy'));
    expect(writeText).toHaveBeenCalledWith('{\n  "a": 1\n}');
  });
});

describe('ContentViewer match navigation', () => {
  it('steps between matches with the next and previous buttons', () => {
    render(<ContentViewer title="state" lines={jsonToViewLines({ a: 'x', b: 'x' })} onClose={() => {}} />);
    fireEvent.change(screen.getByLabelText('Search content'), { target: { value: 'x' } });
    expect(screen.getByText('1 / 2 matches')).toBeTruthy();
    fireEvent.click(screen.getByLabelText('Next match'));
    expect(screen.getByText('2 / 2 matches')).toBeTruthy();
    fireEvent.click(screen.getByLabelText('Previous match'));
    expect(screen.getByText('1 / 2 matches')).toBeTruthy();
  });
});

describe('JsonPane pop-out', () => {
  it('pretty-prints a JSON string and opens the full viewer', () => {
    render(<JsonPane title="Cycle state" value={'{"k":true}'} />);
    expect(screen.getByText('"k"')).toBeTruthy();
    fireEvent.click(screen.getByLabelText('Pop out Cycle state'));
    expect(screen.getByRole('dialog', { name: 'Cycle state' })).toBeTruthy();
  });
});
