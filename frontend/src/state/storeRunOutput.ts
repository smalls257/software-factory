import { orchestratorApi } from '../api/orchestratorApi';
import type { RunOutputChunk } from '../core/executionTypes';

const PAGE_SIZE = 500;
const MAX_PAGES_PER_LOAD = 40;

export interface Transcript {
  chunks: RunOutputChunk[];
  /** Stored chunk count reported by the API; null when an older orchestrator does not say. */
  total: number | null;
}

async function fetchPages(runId: string, after: number): Promise<Transcript> {
  const chunks: RunOutputChunk[] = [];
  let total: number | null = null;
  for (let page = 0; page < MAX_PAGES_PER_LOAD; page += 1) {
    const result = await orchestratorApi.getRunOutput(runId, after);
    chunks.push(...result.chunks);
    total = result.total ?? null;
    if (result.chunks.length < PAGE_SIZE) break;
    after = result.lastSeq;
  }
  return { chunks, total };
}

/** The API pages 500 chunks at a time; a finished run's history spans many pages. */
export function loadRunTranscript(runId: string): Promise<Transcript> {
  return fetchPages(runId, 0);
}

/** Stored chunk ids are far larger than the sequence numbers live chunks get, so the max is the last stored one. */
function lastStoredSeq(loaded: RunOutputChunk[]): number {
  return loaded.reduce((max, c) => Math.max(max, c.seq), 0);
}

export async function loadMoreTranscript(runId: string, loaded: RunOutputChunk[]): Promise<Transcript> {
  const more = await fetchPages(runId, lastStoredSeq(loaded));
  return { chunks: [...loaded, ...more.chunks], total: more.total };
}
