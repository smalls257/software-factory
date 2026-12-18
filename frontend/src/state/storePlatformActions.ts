import type { Dispatch } from 'react';
import { contextApi } from '../api/contextApi';
import { contextPlatformApi } from '../api/contextPlatformApi';
import { orchestratorOpsApi } from '../api/orchestratorOpsApi';
import type {
  CatalogNode, FieldType, LoopDefinition,
  LoopVersion, McpTransport, NodeType, PinRecord, UpsertAgentProfileRequest,
} from '../core/catalogTypes';
import type { Provider, UpsertProviderRequest } from '../core/platformTypes';
import type { StoreAction } from './storeReducer';
import { toast, tracked } from './storeActions';

export function buildPlatformActions(dispatch: Dispatch<StoreAction>) {
  const refreshLoopDetail = async (name: string, version?: number) => {
    await tracked(dispatch, 'loopVersion', `/context-api/loops/${name}`,
      () => contextApi.getLoopVersion(name, 'local', version),
      (selectedLoopVersion) => dispatch({ type: 'MERGE_STATE', patch: { selectedLoopVersion } }));
  };

  return {
    refreshLoopDetail,
    async publishLoop(body: LoopDefinition): Promise<LoopVersion | null> {
      let published: LoopVersion | null = null;
      await tracked(dispatch, 'loops', '/context-api/loops', async () => {
        const version = await contextApi.publishLoopVersion(body);
        const loops = await contextApi.listLoops(body.namespace ?? 'local');
        return { version, loops };
      }, ({ version, loops }) => {
        published = version;
        dispatch({ type: 'MERGE_STATE', patch: { loops, selectedLoopVersion: version } });
        dispatch({ type: 'SET_SELECTION', patch: { loopName: version.name, loopVersion: version.version } });
        toast(dispatch, 'success', `Published ${version.name}@${version.version}`);
      });
      return published;
    },
    async loadPin(pinId: string): Promise<PinRecord | null> {
      let pin: PinRecord | null = null;
      await tracked(dispatch, 'pins', `/context-api/pins/${pinId}`, () => contextApi.getPin(pinId), (p) => {
        pin = p;
        dispatch({ type: 'MERGE_STATE', patch: { selectedPin: p } });
      });
      return pin;
    },
    async upsertAgentProfile(role: string, body: UpsertAgentProfileRequest) {
      return tracked(dispatch, 'agentProfiles', `/context-api/agents/${role}`, async () => {
        await contextApi.upsertAgentProfile(role, body);
        return contextApi.listAgentProfiles();
      }, (agentProfiles) => {
        dispatch({ type: 'MERGE_STATE', patch: { agentProfiles } });
        toast(dispatch, 'success', `Saved profile "${role}"`);
      });
    },
    createCatalogNode: (body: Partial<CatalogNode> & { name: string; node_type: NodeType }) =>
      tracked(dispatch, 'catalogNodes', '/context-api/api/catalog/nodes', async () => {
        await contextPlatformApi.createCatalogNode(body);
        return contextPlatformApi.listCatalogNodes();
      }, (catalogNodes) => dispatch({ type: 'MERGE_STATE', patch: { catalogNodes } })),
    updateCatalogNode: (name: string, body: Partial<CatalogNode> & { change_summary?: string }) =>
      tracked(dispatch, 'catalogNodes', `/context-api/api/catalog/nodes/${name}`, async () => {
        await contextPlatformApi.updateCatalogNode(name, body);
        return contextPlatformApi.listCatalogNodes();
      }, (catalogNodes) => dispatch({ type: 'MERGE_STATE', patch: { catalogNodes } })),
    createStateField: (body: { name: string; field_type: FieldType; description?: string }) =>
      tracked(dispatch, 'stateFields', '/context-api/api/state-fields', async () => {
        await contextPlatformApi.createStateField(body);
        return contextPlatformApi.listStateFields();
      }, (stateFields) => dispatch({ type: 'MERGE_STATE', patch: { stateFields } })),
    createMcpServer: (body: { name: string; transport: McpTransport; description?: string; command?: string | null; url?: string | null }) =>
      tracked(dispatch, 'mcpServers', '/context-api/api/mcp-servers', async () => {
        await contextPlatformApi.createMcpServer(body);
        return contextPlatformApi.listMcpServers();
      }, (mcpServers) => dispatch({ type: 'MERGE_STATE', patch: { mcpServers } })),
    deleteMcpServer: (name: string) =>
      tracked(dispatch, 'mcpServers', `/context-api/api/mcp-servers/${name}`, async () => {
        await contextPlatformApi.deleteMcpServer(name);
        return contextPlatformApi.listMcpServers();
      }, (mcpServers) => dispatch({ type: 'MERGE_STATE', patch: { mcpServers } })),
    async upsertProvider(id: string, body: UpsertProviderRequest) {
      return tracked(dispatch, 'providers', `/context-api/providers/${id}`, async () => {
        await contextPlatformApi.upsertProvider(id, body);
        return contextPlatformApi.listProviders();
      }, (providers) => dispatch({ type: 'MERGE_STATE', patch: { providers } }));
    },
    async deleteProvider(id: string) {
      return tracked(dispatch, 'providers', `/context-api/providers/${id}`, async () => {
        await contextPlatformApi.deleteProvider(id);
        return contextPlatformApi.listProviders();
      }, (providers) => dispatch({ type: 'MERGE_STATE', patch: { providers } }));
    },
    async refreshProviderModels(id: string): Promise<Provider | null> {
      let refreshed: Provider | null = null;
      await tracked(dispatch, 'providers', `/context-api/providers/${id}/models/refresh`, async () => {
        const updated = await contextPlatformApi.refreshProviderModels(id);
        const providers = await contextPlatformApi.listProviders();
        return { updated, providers };
      }, ({ updated, providers }) => {
        refreshed = updated;
        dispatch({ type: 'MERGE_STATE', patch: { providers } });
        toast(dispatch, 'success', `Refreshed models for ${updated.display_name}`);
      });
      return refreshed;
    },
    async setDefaultLoopTemplate(name: string | null) {
      return tracked(dispatch, 'settings', '/context-api/api/platform-settings/default-loop-template', async () => {
        const res = await contextPlatformApi.setDefaultLoopTemplate(name);
        return res.name;
      }, (defaultLoopTemplate) => dispatch({ type: 'MERGE_STATE', patch: { defaultLoopTemplate } }));
    },
    async killAgentContainer(name: string) {
      return tracked(dispatch, 'agentContainers', `/api/agent-containers/${name}`, async () => {
        await orchestratorOpsApi.killAgentContainer(name);
        return orchestratorOpsApi.listAgentContainers();
      }, (agentContainers) => dispatch({ type: 'MERGE_STATE', patch: { agentContainers } }));
    },
    async updateContainerCap(maxConcurrent: number) {
      return tracked(dispatch, 'agentContainers', '/api/agent-containers/settings', async () => {
        return orchestratorOpsApi.updateAgentContainerSettings(maxConcurrent);
      }, (containerSettings) => dispatch({ type: 'MERGE_STATE', patch: { containerSettings } }));
    },
  };
}
