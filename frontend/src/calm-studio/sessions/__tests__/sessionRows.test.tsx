import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import type { FactoryTask } from '../../../core/executionTypes';
import type { AttentionItem } from '../../../core/triggerTypes';
import { buildIssueLink, isUsableRunId } from '../../../core/sessionRowModel';
import { classifySessions } from '../SessionPriorityGroup';
import { SessionRow } from '../SessionRow';

const EMPTY = '00000000-0000-0000-0000-000000000000';
const task = { id: 't1', title: 'Fix the add button', repo: 'me/app', repoUrl: 'https://github.com/me/app.git',
  githubIssueNumber: 7, projectId: 'p1' } as FactoryTask;
const attention = (runId: string): AttentionItem => ({
  id: 'a1', runId, taskId: 't1', node: 'ask_for_help', eventType: 'attention_raised',
  message: 'Gate rejected: Changes requested\nlong detail', resolved: false, createdAt: '2026-01-01T00:00:00Z' });
const actions = { onSelectRun: vi.fn(), onApproveGate: vi.fn(), onRejectGate: vi.fn(), onAcknowledgeAttention: vi.fn() };

describe('sessions rows', () => {
  it('treats the all-zero guid as no run id', () => {
    expect(isUsableRunId(EMPTY)).toBe(false);
    expect(isUsableRunId('b95549bd-00e8-441a-8e04-051d31a5fb1a')).toBe(true);
  });

  it('links the GitHub issue as owner/repo#n', () => {
    expect(buildIssueLink(task)).toEqual({ label: 'me/app#7', url: 'https://github.com/me/app/issues/7' });
  });

  it('gives an unlinked attention item a task title, issue link and no run id', () => {
    const [row] = classifySessions([], [task], [attention(EMPTY)], [], null);
    expect(row.runId).toBeNull();
    expect(row.title).toBe('Fix the add button');
    expect(row.issue?.label).toBe('me/app#7');
  });

  it('refuses to open a run for an unlinked item and says why, with details collapsed', () => {
    const [row] = classifySessions([], [task], [attention(EMPTY)], [], null);
    render(<SessionRow item={row} dotClass="dot--warn" actions={actions} />);
    expect(screen.queryByText(/long detail/)).toBeNull();
    fireEvent.click(screen.getByText('Fix the add button'));
    expect(actions.onSelectRun).not.toHaveBeenCalled();
    expect(screen.getByRole('note').textContent).toMatch(/No run is linked/);
    expect(screen.getByRole('link', { name: 'me/app#7' }).getAttribute('href')).toBe('https://github.com/me/app/issues/7');
  });
});

describe('session row issue link safety', () => {
  it('renders a non-http issue url as text, never as a link', () => {
    const [row] = classifySessions([], [task], [attention(EMPTY)], [], null);
    const unsafe = { ...row, issue: { label: 'me/app#7', url: 'javascript:alert(1)' } };
    render(<SessionRow item={unsafe} dotClass="dot--warn" actions={actions} />);
    expect(screen.queryByRole('link', { name: 'me/app#7' })).toBeNull();
    expect(screen.getByText('me/app#7')).toBeTruthy();
  });
});
