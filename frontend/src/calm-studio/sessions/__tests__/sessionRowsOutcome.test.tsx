import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { FactoryTask, Run } from '../../../core/executionTypes';
import type { AttentionItem } from '../../../core/triggerTypes';
import { classifySessions } from '../SessionPriorityGroup';
import { CopyableId } from '../CopyableId';
import { HistoryPager } from '../HistoryPager';
import { SessionRow } from '../SessionRow';

const RUN_ID = 'f63ec2c3-1111-2222-3333-444444444444';
const task = { id: 't1', title: 'Add, complete and delete tasks', repo: 'me/web', githubIssueNumber: 2, projectId: 'p1' } as FactoryTask;
const makeRun = (over: Partial<Run> = {}): Run => ({
  id: RUN_ID, taskId: 't1', status: 'Failed', attempt: 1, startedAt: '2026-01-01T00:00:00Z', completedAt: '2026-01-01T00:03:04Z',
  terminationReason: 'cycle_failed', error: 'RuntimeError: boom', steps: [], ...over }) as Run;
const attention: AttentionItem = { id: 'a1', runId: RUN_ID, taskId: 't1', node: 'ask_for_help', eventType: 'attention_raised',
  message: 'Help me', resolved: false, createdAt: '2026-01-01T00:00:00Z' };
const actions = { onSelectRun: vi.fn(), onApproveGate: vi.fn(), onRejectGate: vi.fn(), onAcknowledgeAttention: vi.fn() };

describe('SE-6 one group per run', () => {
  it('puts a failed run with an open decision only under Needs Your Decision', () => {
    const rows = classifySessions([makeRun()], [task], [attention], [], null);
    expect(rows.filter((r) => r.runId === RUN_ID).map((r) => r.group)).toEqual(['attention']);
  });

  it('keeps the highest-priority row when the same run id arrives twice', () => {
    const rows = classifySessions([makeRun({ status: 'Completed' }), makeRun()], [task], [], [], null);
    expect(rows).toHaveLength(1);
    expect(rows[0].group).toBe('failed');
  });

  it('keeps distinct runs that share a title apart', () => {
    const rows = classifySessions([makeRun(), makeRun({ id: 'aaaaaaaa-1111-2222-3333-444444444444' })], [task], [], [], null);
    expect(rows).toHaveLength(2);
  });
});

describe('SE-2 and SE-5 row content', () => {
  const [row] = classifySessions([makeRun()], [task], [], [], null);

  it('shows a plain headline and keeps the raw code out of sight until Details', () => {
    render(<SessionRow item={row} dotClass="dot--danger" actions={actions} />);
    expect(screen.getByText('A cycle failed')).toBeTruthy();
    expect(screen.queryByText(/RuntimeError: boom/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Details' }));
    expect(screen.getByText(/cycle_failed: RuntimeError: boom/)).toBeTruthy();
  });

  it('shows start time with an absolute tooltip, duration, issue and short run id', () => {
    const { container } = render(<SessionRow item={row} dotClass="dot--danger" actions={actions} />);
    const time = container.querySelector('time');
    expect(time?.getAttribute('title')).toBeTruthy();
    expect(screen.getByText(/took 3m 4s/)).toBeTruthy();
    expect(screen.getByText('run f63ec2c3').getAttribute('title')).toBe(`Run ${RUN_ID}`);
    expect(container.textContent).toContain('me/web#2');
  });
});

describe('SE-1 keyboard access', () => {
  it('exposes the title as a focusable native button that opens the run exactly once', () => {
    const [row] = classifySessions([makeRun()], [task], [], [], null);
    const onSelectRun = vi.fn();
    render(<SessionRow item={row} dotClass="d" actions={{ ...actions, onSelectRun }} />);
    const button = screen.getByRole('button', { name: 'Add, complete and delete tasks' });
    expect(button.tagName).toBe('BUTTON');
    expect(button.getAttribute('tabindex')).not.toBe('-1');
    button.focus();
    expect(document.activeElement).toBe(button);
    fireEvent.click(button);
    expect(onSelectRun).toHaveBeenCalledTimes(1);
    expect(onSelectRun).toHaveBeenCalledWith(RUN_ID);
  });
});

describe('SE-9 copyable ids', () => {
  it('copies the full id and reports success', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    render(<CopyableId label="Run id" value={RUN_ID} shown="f63ec2c3" />);
    fireEvent.click(screen.getByRole('button', { name: 'Copy Run id' }));
    await waitFor(() => expect(screen.getByText('Copied')).toBeTruthy());
    expect(writeText).toHaveBeenCalledWith(RUN_ID);
  });

  it('says so when the clipboard refuses', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText: vi.fn().mockRejectedValue(new Error('denied')) }, configurable: true });
    render(<CopyableId label="Pin" value="abc" />);
    fireEvent.click(screen.getByRole('button', { name: 'Copy Pin' }));
    await waitFor(() => expect(screen.getByText('Copy failed')).toBeTruthy());
  });
});

describe('SE-13 pager', () => {
  it('renders no pager for a single page', () => {
    const { container } = render(<HistoryPager view={{ page: 1, limit: 50, total: 27, shown: 27 }} onGoTo={vi.fn()} />);
    expect(container.textContent).toBe('');
  });

  it('pages forward when there is more than one page', () => {
    const onGoTo = vi.fn();
    render(<HistoryPager view={{ page: 1, limit: 50, total: 120, shown: 50 }} onGoTo={onGoTo} />);
    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(onGoTo).toHaveBeenCalledWith(2);
    expect(screen.getByText('page 1 of 3')).toBeTruthy();
  });
});
