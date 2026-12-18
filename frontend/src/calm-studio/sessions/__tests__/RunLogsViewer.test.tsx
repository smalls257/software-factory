import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { RunOutputChunk } from '../../../core/executionTypes';
import { RunLogsViewer } from '../RunLogsViewer';
import { chooseOption } from '../../../__tests__/chooseOption';

const chunk = (seq: number, content: string, cycle_number?: number): RunOutputChunk =>
  ({ seq, stream: 'stdout', content, node: 'coder', cycle_number });

const renderViewer = (over: Partial<React.ComponentProps<typeof RunLogsViewer>> = {}) => render(
  <RunLogsViewer
    chunks={[chunk(1, 'The'), chunk(2, ' skills\n')]} steps={[]} cycles={[]} runStatus="Failed"
    total={2} onLoadMore={() => {}} {...over}
  />,
);

describe('RunLogsViewer', () => {
  it('shows finished-run history as whole lines', () => {
    renderViewer();
    expect(screen.getByText(/Run Log History \(1 lines\)/)).toBeTruthy();
    expect(screen.getByText('The skills')).toBeTruthy();
  });

  it('opens the full-size viewer from the Pop out button', () => {
    renderViewer();
    expect(screen.queryByRole('dialog')).toBeNull();
    fireEvent.click(screen.getByLabelText('Pop out Run logs'));
    expect(screen.getByRole('dialog', { name: 'Run logs' })).toBeTruthy();
  });

  it('says so, and offers Load more, when fewer chunks are loaded than stored', () => {
    const onLoadMore = vi.fn();
    renderViewer({ total: 900, onLoadMore });
    expect(screen.getByRole('status').textContent).toContain('Showing the first 2 of 900 stored chunks.');
    fireEvent.click(screen.getByText('Load more'));
    expect(onLoadMore).toHaveBeenCalled();
  });

  it('hints that the cycle filter is approximate while old rows have no cycle', () => {
    renderViewer({ steps: [{ id: 's', nodeName: 'coder', cycleNumber: 1 }, { id: 't', nodeName: 'coder', cycleNumber: 2 }] as never });
    chooseOption('Filter logs by Cycle', '#1');
    expect(screen.getByText(/cycle filter is approximate/)).toBeTruthy();
  });
});
