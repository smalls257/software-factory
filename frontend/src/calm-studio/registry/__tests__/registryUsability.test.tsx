import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { McpServersPane } from '../../../components/shared/McpServersPane';
import type { McpServer } from '../../../core/catalogTypes';
import { displayImageName, templateExplanation } from '../containerImages';

const server: McpServer = {
  id: 'm1', name: 'docs', description: '', transport: 'streamable_http', command: null, args: [],
  env_vars: {}, url: null, headers: {}, is_system: false, default_permissions: {}, is_active: true,
  created_at: '', updated_at: '',
};

describe('McpServersPane', () => {
  it('explains why a server is not ready and offers Edit', () => {
    const onEdit = vi.fn();
    render(<McpServersPane mcpServers={[server]} tools={[]} lastMcpDiscovery={null} busy={false} onDiscoverMcp={vi.fn()} onEditMcp={onEdit} />);
    expect(screen.getByRole('status')).toHaveTextContent('No URL set');
    expect(screen.queryByText('unconfigured')).toBeNull();
    screen.getByRole('button', { name: 'Edit docs' }).click();
    expect(onEdit).toHaveBeenCalledWith('docs');
    expect(screen.getByRole('button', { name: /Discover Tools/ })).toBeDisabled();
  });
});

describe('container image names', () => {
  it('never exposes template syntax', () => {
    const image = 'software-factory-sandbox-${stack}:latest';
    expect(displayImageName(image)).toBe('software-factory-sandbox-<stack>:latest');
    expect(templateExplanation(image)).not.toContain('${');
  });
});
