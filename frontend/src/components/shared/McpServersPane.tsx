import React from 'react';
import { Pencil, Plug } from 'lucide-react';
import type { McpServer, ToolDef } from '../../core/catalogTypes';
import { mcpReadiness } from '../../core/mcpStatus';
import type { McpDiscoverySnapshot } from '../../core/registrySourceTypes';

export interface McpServersPaneProps {
  mcpServers: McpServer[]; tools: ToolDef[]; lastMcpDiscovery: McpDiscoverySnapshot | null; busy: boolean;
  onDiscoverMcp: (name: string) => Promise<boolean>;
  onDeleteMcp?: (name: string) => Promise<boolean>;
  onEditMcp?: (name: string) => void;
}

const DiscoveryResult: React.FC<{ snapshot: McpDiscoverySnapshot }> = ({ snapshot }) => (
  <div className="fc-drawer-card" aria-label="MCP discovery result">
    <strong>Last Discovery: {snapshot.serverName}</strong>
    <div className="fc-drawer-card__meta"><span>created: {snapshot.result.created.join(', ') || 'none'}</span><span>updated: {snapshot.result.updated.join(', ') || 'none'}</span><span>removed: {snapshot.result.removed.join(', ') || 'none'}</span></div>
  </div>
);

const ServerStatus: React.FC<{ server: McpServer }> = ({ server }) => {
  const readiness = mcpReadiness(server);
  if (readiness.ready) return <code>{server.url ?? server.command}</code>;
  return <span className="registry-mcp-problem" role="status"><strong>Needs setup.</strong> {readiness.reason}</span>;
};

const ServerRow: React.FC<McpServersPaneProps & { server: McpServer }> = ({ server, tools, busy, onDiscoverMcp, onDeleteMcp, onEditMcp }) => {
  const readiness = mcpReadiness(server);
  const toolCount = tools.filter((t) => t.server_id === server.id).length;
  const canEdit = !server.is_system && onEditMcp;
  return (
    <div className="fc-drawer-card">
      <div className="fc-drawer-card__head">
        <div><strong>{server.name}</strong> <span className="fc-provenance-chip">{server.transport}</span><span className="fc-provenance-chip">{toolCount === 0 ? 'no tools discovered yet' : `${toolCount} tool(s)`}</span></div>
        <div className="fc-drawer-card__actions">
          {canEdit && <button type="button" className="btn btn-sm" aria-label={`Edit ${server.name}`} onClick={() => onEditMcp(server.name)}><Pencil size={12} aria-hidden="true" /> Edit</button>}
          <button type="button" className="btn btn-sm btn-primary" disabled={busy || !readiness.ready} title={readiness.ready ? undefined : 'Finish setting up this server before discovering its tools'} onClick={() => void onDiscoverMcp(server.name)}><Plug size={12} aria-hidden="true" /> Discover Tools</button>
          {!server.is_system && onDeleteMcp && <button type="button" className="btn btn-sm btn-danger" disabled={busy} onClick={() => void onDeleteMcp(server.name)}>Delete</button>}
        </div>
      </div>
      {server.description && <p className="fc-drawer-card__desc">{server.description}</p>}
      <div className="fc-drawer-card__meta"><ServerStatus server={server} /></div>
    </div>
  );
};

export const McpServersPane: React.FC<McpServersPaneProps> = (props) => (
  <div className="fc-drawer__section">
    {props.lastMcpDiscovery && <DiscoveryResult snapshot={props.lastMcpDiscovery} />}
    <div className="fc-drawer__list">
      {props.mcpServers.length === 0 && <div className="fc-drawer__empty">No MCP servers configured.</div>}
      {props.mcpServers.map((server) => <ServerRow key={server.id} {...props} server={server} />)}
    </div>
  </div>
);
