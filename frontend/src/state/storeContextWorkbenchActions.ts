import type { Dispatch } from 'react';
import { harnessApi } from '../api/harnessApi';
import { orchestratorOpsApi } from '../api/orchestratorOpsApi';
import { registryApi } from '../api/registryApi';
import type {
  AgentsMdDocument, CompileContextInput, CompiledContextPreview, CreateMemoryInput,
  GitHubTreeEntry, MemoryRecord, MemorySearchInput,
} from '../core/harnessTypes';
import type { UpsertRegistryPromptRequest, UpsertRegistrySkillRequest } from '../core/registrySourceTypes';
import { toast, tracked } from './storeActions';
import type { HarnessPatch, StoreAction } from './storeReducer';

function parseRepoPair(repo: string): [string, string] {
  const [owner = '', repoName = ''] = repo.trim().split('/');
  if (!owner || !repoName) throw new Error(`Expected owner/repo, received "${repo}"`);
  return [owner, repoName];
}

function normalizeAgentsDirPath(path?: string): string | undefined {
  const stripped = (path ?? '').trim().replace(/^\/+|\/+$/g, '').replace(/(?:^|\/)AGENTS\.md$/i, '');
  return stripped || undefined;
}

function extractTreePaths(raw: unknown): string[] {
  if (Array.isArray(raw)) {
    return raw.map((item) => (typeof item === 'string' ? item : (item as GitHubTreeEntry)?.path ?? '')).filter(Boolean);
  }
  if (raw && typeof raw === 'object') {
    const obj = raw as { dirs?: Array<{ path: string }>; agentsMdPaths?: string[]; tree?: GitHubTreeEntry[] };
    if (Array.isArray(obj.dirs)) return obj.dirs.map((d) => d.path);
    if (Array.isArray(obj.tree)) return obj.tree.map((e) => e.path).filter(Boolean);
    if (Array.isArray(obj.agentsMdPaths)) return obj.agentsMdPaths;
  }
  return [];
}

export function buildContextWorkbenchActions(dispatch: Dispatch<StoreAction>) {
  const mergeHarness = (patch: HarnessPatch) => dispatch({ type: 'MERGE_HARNESS_SURFACE', patch });

  return {
    async loadAgentsMd(repo: string, path?: string): Promise<AgentsMdDocument | null> {
      let doc: AgentsMdDocument | null = null;
      await tracked(dispatch, 'github', `/api/github/${repo}/agents-md`, async () => {
        const [owner, repoName] = parseRepoPair(repo);
        return orchestratorOpsApi.getAgentsMd(owner, repoName, normalizeAgentsDirPath(path));
      }, (res) => {
        doc = { repo, path: res.path, content: res.content, sha: res.sha };
        mergeHarness({ agentsMdDoc: doc });
      });
      return doc;
    },
    async loadRepoTree(repo: string): Promise<string[]> {
      let paths: string[] = [];
      await tracked(dispatch, 'github', `/api/github/${repo}/tree`, async () => {
        const [owner, repoName] = parseRepoPair(repo);
        return orchestratorOpsApi.getGitHubTree(owner, repoName);
      }, (raw) => {
        paths = extractTreePaths(raw);
        mergeHarness({ repoTreePaths: paths });
      });
      return paths;
    },
    async openAgentsMdPr(repo: string, content: string, sha: string | null, path?: string): Promise<string | null> {
      let prUrl: string | null = null;
      await tracked(dispatch, 'github', `/api/github/${repo}/agents-md-pr`, async () => {
        const [owner, repoName] = parseRepoPair(repo);
        return orchestratorOpsApi.createAgentsMdPr(owner, repoName, { content, sha }, normalizeAgentsDirPath(path));
      }, (res) => {
        prUrl = res.prUrl;
        toast(dispatch, 'success', `Opened AGENTS.md PR on ${repo}`);
      });
      return prUrl;
    },
    async previewCompiledContext(body: CompileContextInput): Promise<CompiledContextPreview | null> {
      let preview: CompiledContextPreview | null = null;
      await tracked(dispatch, 'context', '/context-api/context/compile', () => harnessApi.compileContext(body), (res) => {
        preview = res;
        mergeHarness({ compiledContextPreview: res });
      });
      return preview;
    },
    async searchMemories(body: MemorySearchInput): Promise<MemoryRecord[]> {
      let records: MemoryRecord[] = [];
      await tracked(dispatch, 'memories', '/context-api/memories/search', () => harnessApi.searchMemories(body), (res) => {
        records = res;
        mergeHarness({ memories: res });
      });
      return records;
    },
    createMemory: (body: CreateMemoryInput): Promise<boolean> =>
      tracked(dispatch, 'memories', '/context-api/memories', () => harnessApi.createMemory(body), (created) => {
        mergeHarness((prev) => ({ memories: [created, ...prev.memories.filter((m) => m.id !== created.id)] }));
        toast(dispatch, 'success', 'Memory saved');
      }),
    updateMemory: (id: string, body: { content?: string; confidence?: number; memory_type?: string }): Promise<boolean> =>
      tracked(dispatch, 'memories', `/context-api/memories/${id}`, () => harnessApi.updateMemory(id, body), (updated) => {
        mergeHarness((prev) => ({ memories: prev.memories.map((m) => (m.id === id ? updated : m)) }));
        toast(dispatch, 'success', 'Memory updated');
      }),
    deleteMemory: (id: string): Promise<boolean> =>
      tracked(dispatch, 'memories', `/context-api/memories/${id}`, () => harnessApi.deleteMemory(id), () => {
        mergeHarness((prev) => ({ memories: prev.memories.filter((m) => m.id !== id) }));
        toast(dispatch, 'info', 'Memory deleted');
      }),
    updateSkill: (name: string, body: Partial<UpsertRegistrySkillRequest>): Promise<boolean> =>
      tracked(dispatch, 'skills', `/context-api/api/skills/${name}`, async () => {
        await registryApi.updateSkill(name, body);
        return registryApi.listSkills();
      }, (registrySkills) => {
        dispatch({ type: 'MERGE_HUB_SURFACE', patch: { registrySkills } });
        toast(dispatch, 'success', `Updated skill "${name}"`);
      }),
    updatePrompt: (name: string, body: Partial<UpsertRegistryPromptRequest>): Promise<boolean> =>
      tracked(dispatch, 'prompts', `/context-api/api/prompts/${name}`, async () => {
        await registryApi.updatePrompt(name, body);
        return registryApi.listPrompts();
      }, (registryPrompts) => {
        dispatch({ type: 'MERGE_HUB_SURFACE', patch: { registryPrompts } });
        toast(dispatch, 'success', `Updated prompt "${name}"`);
      }),
    async askWorkbenchHelper(message: string, contextJson: string): Promise<string | null> {
      let replyText: string | null = null;
      await tracked(dispatch, 'helper', '/api/helper/chat',
        () => harnessApi.sendHelperChat({ message, context: contextJson }),
        (res) => {
          replyText = res.assistantMessage?.content ?? res.reply ?? res.response ?? res.message ?? null;
        });
      return replyText;
    },
  };
}
