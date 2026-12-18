import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AssistantComposer } from '../AssistantComposer';
import { AssistantTerminalTab } from '../AssistantTerminalTab';

vi.mock('../../../components/shared/TerminalPane', () => ({
  TerminalPane: () => <div data-testid="terminal-pane" />,
}));

describe('AssistantComposer', () => {
  it('sends on Enter and keeps Shift+Enter for newlines', async () => {
    const onSend = vi.fn().mockResolvedValue(undefined);
    render(<AssistantComposer placeholder="ask" disabled={false} onSend={onSend} />);
    const box = screen.getByLabelText('Message assistant');
    fireEvent.change(box, { target: { value: 'line one' } });
    fireEvent.keyDown(box, { key: 'Enter', shiftKey: true });
    expect(onSend).not.toHaveBeenCalled();
    fireEvent.keyDown(box, { key: 'Enter' });
    await waitFor(() => expect(onSend).toHaveBeenCalledWith('line one'));
    expect(box).toHaveValue('');
  });
});

describe('AssistantTerminalTab', () => {
  it('does not open a session until Start is pressed', () => {
    render(<AssistantTerminalTab projectId="p1" role="helper" />);
    expect(screen.queryByTestId('terminal-pane')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Start terminal session' }));
    expect(screen.getByTestId('terminal-pane')).toBeInTheDocument();
  });
});
