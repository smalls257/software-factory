import * as signalR from '@microsoft/signalr';
import type { HubConnectionStatus } from '../core/platformTypes';

export type HubKey = 'runs' | 'projects';

export interface RealtimeHandlers {
  onStatusChange: (hub: HubKey, status: HubConnectionStatus, error?: string) => void;
  onRunStatusChanged?: (payload: { runId: string; taskId: string; status: string; prUrl?: string; error?: string }) => void;
  onGateWaiting?: (payload: { runId: string; taskId?: string; node?: string }) => void;
  onNodeStatusChanged?: (payload: { runId: string; node: string; status: string }) => void;
  onOutputProduced?: (payload: { runId: string; stream: string; chunk: string; node: string }) => void;
  onPrUrlSaved?: (payload: { runId: string; prUrl: string }) => void;
  onTaskStatusChanged?: (payload: { projectId: string; taskId: string; taskTitle: string; status: string }) => void;
}

export interface RealtimeClient {
  start(): Promise<void>;
  dispose(): Promise<void>;
  subscribeProject(projectId: string | null): Promise<void>;
  subscribeRun(runId: string | null): Promise<void>;
}

function buildHubConnection(url: string, hub: HubKey, onStatus: RealtimeHandlers['onStatusChange']): signalR.HubConnection {
  const conn = new signalR.HubConnectionBuilder()
    .withUrl(url)
    .withAutomaticReconnect([1000, 3000, 5000, 10000])
    .configureLogging(signalR.LogLevel.Warning)
    .build();

  conn.onreconnecting((err) => onStatus(hub, 'reconnecting', err?.message));
  conn.onreconnected(() => onStatus(hub, 'connected'));
  conn.onclose((err) => onStatus(hub, err ? 'error' : 'disconnected', err?.message));
  return conn;
}

async function startOne(conn: signalR.HubConnection, hub: HubKey, onStatus: RealtimeHandlers['onStatusChange']): Promise<void> {
  try {
    await conn.start();
    onStatus(hub, 'connected');
  } catch (err) {
    const msg = err instanceof Error ? err.message : 'Hub connection failed';
    onStatus(hub, 'error', msg);
  }
}

// A swallowed subscribe failure leaves the hub looking "connected" while no events arrive,
// so the failure is reported as a disconnected hub the UI can show.
async function invokeOrReport(
  conn: signalR.HubConnection,
  hub: HubKey,
  onStatus: RealtimeHandlers['onStatusChange'],
  method: string,
  id: string,
): Promise<void> {
  try {
    await conn.invoke(method, id);
  } catch (err) {
    onStatus(hub, 'disconnected', err instanceof Error ? err.message : `${method} failed`);
  }
}

async function switchSubscription(
  conn: signalR.HubConnection,
  hub: HubKey,
  onStatus: RealtimeHandlers['onStatusChange'],
  prevId: string | null,
  nextId: string | null,
  unsubMethod: string,
  subMethod: string,
): Promise<string | null> {
  if (prevId === nextId) return prevId;
  if (conn.state !== signalR.HubConnectionState.Connected) return nextId;
  if (prevId) await invokeOrReport(conn, hub, onStatus, unsubMethod, prevId);
  if (nextId) await invokeOrReport(conn, hub, onStatus, subMethod, nextId);
  return nextId;
}

export function createRealtimeClient(handlers: RealtimeHandlers): RealtimeClient {
  const runsConn = buildHubConnection('/hubs/runs', 'runs', handlers.onStatusChange);
  const projectsConn = buildHubConnection('/hubs/projects', 'projects', handlers.onStatusChange);

  let activeProject: string | null = null;
  let activeRun: string | null = null;

  if (handlers.onRunStatusChanged) runsConn.on('RunStatusChanged', handlers.onRunStatusChanged);
  if (handlers.onGateWaiting) runsConn.on('GateWaiting', handlers.onGateWaiting);
  if (handlers.onNodeStatusChanged) runsConn.on('NodeStatusChanged', handlers.onNodeStatusChanged);
  if (handlers.onOutputProduced) runsConn.on('OutputProduced', handlers.onOutputProduced);
  if (handlers.onPrUrlSaved) runsConn.on('PrUrlSaved', handlers.onPrUrlSaved);
  if (handlers.onTaskStatusChanged) projectsConn.on('TaskStatusChanged', handlers.onTaskStatusChanged);

  runsConn.onreconnected(() => {
    if (activeRun) void invokeOrReport(runsConn, 'runs', handlers.onStatusChange, 'SubscribeToRun', activeRun);
  });
  projectsConn.onreconnected(() => {
    if (activeProject) void invokeOrReport(projectsConn, 'projects', handlers.onStatusChange, 'JoinProject', activeProject);
  });

  return {
    async start() {
      await Promise.all([
        startOne(runsConn, 'runs', handlers.onStatusChange),
        startOne(projectsConn, 'projects', handlers.onStatusChange),
      ]);
      if (activeProject && projectsConn.state === signalR.HubConnectionState.Connected) {
        await invokeOrReport(projectsConn, 'projects', handlers.onStatusChange, 'JoinProject', activeProject);
      }
      if (activeRun && runsConn.state === signalR.HubConnectionState.Connected) {
        await invokeOrReport(runsConn, 'runs', handlers.onStatusChange, 'SubscribeToRun', activeRun);
      }
    },
    async dispose() {
      await Promise.all([
        runsConn.stop().catch(() => undefined),
        projectsConn.stop().catch(() => undefined),
      ]);
    },
    async subscribeProject(projectId) {
      activeProject = await switchSubscription(projectsConn, 'projects', handlers.onStatusChange, activeProject, projectId, 'LeaveProject', 'JoinProject');
    },
    async subscribeRun(runId) {
      activeRun = await switchSubscription(runsConn, 'runs', handlers.onStatusChange, activeRun, runId, 'UnsubscribeFromRun', 'SubscribeToRun');
    },
  };
}
