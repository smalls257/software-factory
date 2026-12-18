import type {
  AgentDefinition,
  AgentScoringProfile,
  CutPinRequest,
  Loop,
  LoopDefinition,
  LoopValidation,
  LoopVersion,
  PinRecord,
  UpsertAgentProfileRequest,
} from '../core/catalogTypes';
import { buildQuery, requestJson } from './httpClient';

export const contextApi = {
  listLoops(namespace = 'local'): Promise<Loop[]> {
    return requestJson<Loop[]>(`/context-api/loops${buildQuery({ namespace })}`);
  },
  getLoopVersion(name: string, namespace = 'local', version?: number): Promise<LoopVersion> {
    return requestJson<LoopVersion>(
      `/context-api/loops/${encodeURIComponent(name)}${buildQuery({ namespace, version })}`,
    );
  },
  publishLoopVersion(body: LoopDefinition): Promise<LoopVersion> {
    return requestJson<LoopVersion>('/context-api/loops', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
  validateLoopDefinition(body: LoopDefinition): Promise<LoopValidation> {
    return requestJson<LoopValidation>('/context-api/loops/validate', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
  cutPin(body: CutPinRequest, dryRun = false): Promise<PinRecord> {
    return requestJson<PinRecord>(`/context-api/pins${buildQuery({ dry_run: dryRun ? true : undefined })}`, {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
  getPin(pinId: string): Promise<PinRecord> {
    return requestJson<PinRecord>(`/context-api/pins/${encodeURIComponent(pinId)}`);
  },
  listAgentDefinitions(namespace = 'local'): Promise<AgentDefinition[]> {
    return requestJson<AgentDefinition[]>(
      `/context-api/agent-definitions${buildQuery({ namespace })}`,
    );
  },
  upsertAgentDefinition(body: Partial<AgentDefinition> & { name: string }): Promise<AgentDefinition> {
    return requestJson<AgentDefinition>('/context-api/agent-definitions', {
      method: 'POST',
      body: JSON.stringify({ namespace: 'local', description: '', is_active: true, ...body }),
    });
  },
  listAgentProfiles(): Promise<AgentScoringProfile[]> {
    return requestJson<AgentScoringProfile[]>('/context-api/agents');
  },
  upsertAgentProfile(role: string, body: UpsertAgentProfileRequest): Promise<AgentScoringProfile> {
    return requestJson<AgentScoringProfile>(`/context-api/agents/${encodeURIComponent(role)}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    });
  },
};
