import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { act } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Run } from '../../../core/executionTypes';
import { KeptSandboxCard } from '../KeptSandboxCard';

const NOW = Date.parse('2026-12-17T10:00:00Z');
const makeRun = (over: Partial<Run> = {}): Run => ({
  id: 'run-1', taskId: 't1', status: 'Failed', attempt: 1, startedAt: '2026-12-17T09:00:00Z',
  keptSandboxName: 'octo-abc', keptSandboxExpiresAt: '2026-12-18T09:12:00+00:00', ...over }) as Run;

describe('KeptSandboxCard', () => {
  it('renders nothing without a kept sandbox name', () => {
    const { container } = render(<KeptSandboxCard run={makeRun({ keptSandboxName: null })} onRelease={vi.fn()} now={NOW} />);
    expect(container.firstChild).toBeNull();
  });

  it('shows the name, the time left and the command, and copies the command', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    render(<KeptSandboxCard run={makeRun()} onRelease={vi.fn()} now={NOW} />);
    expect(screen.getByText('octo-abc')).toBeTruthy();
    expect(screen.getByText(/23h 12m/)).toBeTruthy();
    expect(screen.getByText("gh codespace ssh -c 'octo-abc'")).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Copy command' }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("gh codespace ssh -c 'octo-abc'"));
  });

  it('releases only after the in-page confirm', () => {
    const onRelease = vi.fn();
    render(<KeptSandboxCard run={makeRun()} onRelease={onRelease} now={NOW} />);
    fireEvent.click(screen.getByRole('button', { name: 'Release' }));
    expect(onRelease).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Confirm release' }));
    expect(onRelease).toHaveBeenCalledWith('run-1');
  });

  it('lets the person back out of the confirm', () => {
    const onRelease = vi.fn();
    render(<KeptSandboxCard run={makeRun()} onRelease={onRelease} now={NOW} />);
    fireEvent.click(screen.getByRole('button', { name: 'Release' }));
    fireEvent.click(screen.getByRole('button', { name: 'Keep it' }));
    expect(screen.getByRole('button', { name: 'Release' })).toBeTruthy();
  });

  it('says GitHub may have deleted an expired one and still offers Release', () => {
    render(<KeptSandboxCard run={makeRun({ keptSandboxExpiresAt: '2026-12-17T09:00:00Z' })} onRelease={vi.fn()} now={NOW} />);
    expect(screen.getByText(/may already have deleted/i)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Release' })).toBeTruthy();
  });

  it.each([[null], ['not a date']])('says the deletion time is unknown for expiry %j, never a countdown', (expiry) => {
    render(<KeptSandboxCard run={makeRun({ keptSandboxExpiresAt: expiry })} onRelease={vi.fn()} now={NOW} />);
    expect(screen.getByText('Deletion time unknown: check GitHub for this Codespace.')).toBeTruthy();
    expect(screen.queryByText(/Deleted automatically/)).toBeNull();
  });

  describe('while the drawer stays open', () => {
    afterEach(() => vi.useRealTimers());

    it('ticks from a countdown to the past-keep-time warning without any other re-render', () => {
      vi.useFakeTimers({ now: NOW });
      render(<KeptSandboxCard run={makeRun({ keptSandboxExpiresAt: '2026-12-17T10:02:00Z' })} onRelease={vi.fn()} />);
      expect(screen.getByText('Deleted automatically in 2m.')).toBeTruthy();
      act(() => { vi.advanceTimersByTime(10 * 60_000); });
      expect(screen.getByText('Past its keep time: GitHub may already have deleted it.')).toBeTruthy();
    });

    it('stops ticking once the card unmounts', () => {
      vi.useFakeTimers({ now: NOW });
      const { unmount } = render(<KeptSandboxCard run={makeRun()} onRelease={vi.fn()} />);
      unmount();
      expect(vi.getTimerCount()).toBe(0);
    });
  });

  it('disables Confirm and Keep it while the release is in flight, so a double click sends one request', async () => {
    let finish: (ok: boolean) => void = () => undefined;
    const onRelease = vi.fn(() => new Promise<boolean>((resolve) => { finish = resolve; }));
    render(<KeptSandboxCard run={makeRun()} onRelease={onRelease} now={NOW} />);
    fireEvent.click(screen.getByRole('button', { name: 'Release' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm release' }));
    fireEvent.click(screen.getByRole('button', { name: 'Releasing...' }));
    expect(onRelease).toHaveBeenCalledTimes(1);
    expect((screen.getByRole('button', { name: 'Releasing...' }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: 'Keep it' }) as HTMLButtonElement).disabled).toBe(true);
    await act(async () => { finish(false); });
    expect((screen.getByRole('button', { name: 'Confirm release' }) as HTMLButtonElement).disabled).toBe(false);
  });
});
