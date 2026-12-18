import type { McpServer } from './catalogTypes';

export type McpReadiness =
  | { ready: true }
  | { ready: false; reason: string; editable: boolean };

const SYSTEM_MANAGED_REASON = 'Built-in server with no endpoint recorded; the platform manages it and it cannot be edited here.';

// Env values are references to worker secrets, so only the endpoint can be judged from the browser.
// Mirrors what the service needs to launch a server: stdio needs a command, network transports need a URL.
export function mcpReadiness(server: McpServer): McpReadiness {
  const editable = !server.is_system;
  const problem = missingEndpointProblem(server);
  if (!problem) return { ready: true };
  return { ready: false, reason: editable ? problem : SYSTEM_MANAGED_REASON, editable };
}

function missingEndpointProblem(server: McpServer): string | null {
  if (server.transport === 'stdio') {
    return server.command?.trim() ? null : 'No command set. A stdio server needs a command to launch, such as "npx -y some-server".';
  }
  return server.url?.trim() ? null : `No URL set. A ${server.transport} server needs the address it listens on.`;
}
