import type { Dispatch } from 'react';
import { orchestratorApi } from '../api/orchestratorApi';
import type { KeptSandboxOutcome } from '../core/keptSandbox';
import type { StoreAction } from './storeReducer';
import { toErrorPayload, toast, tracked } from './storeActions';

const RELEASED_TOAST = 'Codespace deleted';
const ALREADY_GONE_TOAST = 'GitHub no longer has it (or this token cannot see it) and the record was cleared';

export function buildKeptSandboxActions(dispatch: Dispatch<StoreAction>, refreshRunDetail: (runId: string) => Promise<void>) {
  return {
    async releaseKeptSandbox(runId: string) {
      const endpoint = `/api/runs/${runId}/release-kept-sandbox`;
      let outcome: KeptSandboxOutcome = 'released';
      return tracked(dispatch, 'runDetail', endpoint, async () => {
        try {
          outcome = (await orchestratorApi.releaseKeptSandbox(runId)).outcome;
        } catch (err) {
          // The 404/409/502 detail says which token or account problem blocked the delete; the global banner alone is far from the card.
          toast(dispatch, 'error', `Could not release the Codespace: ${toErrorPayload(err, endpoint).detail}`);
          throw err;
        }
        await refreshRunDetail(runId);
      }, () => toast(dispatch, outcome === 'released' ? 'success' : 'info', outcome === 'released' ? RELEASED_TOAST : ALREADY_GONE_TOAST));
    },
  };
}
