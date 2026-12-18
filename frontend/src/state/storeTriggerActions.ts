import type { Dispatch } from 'react';
import { orchestratorOpsApi } from '../api/orchestratorOpsApi';
import type { TriggerBindings, TriggerDraftBody, TriggerOverview } from '../core/executionTypes';
import type { StoreAction } from './storeReducer';
import { toast, tracked } from './storeActions';

export function buildTriggerAndConvActions(dispatch: Dispatch<StoreAction>) {
  const refreshAttention = async () => {
    await tracked(dispatch, 'attention', '/api/attention',
      () => orchestratorOpsApi.listAttention({ resolved: false, limit: 50 }),
      (attention) => dispatch({ type: 'MERGE_STATE', patch: { attention } }));
  };

  // Every list write lands in the one global triggers array, so only the most recently requested list may land;
  // an older response for another project must not overwrite it.
  let latestListRequest = 0;
  const claimListRequest = () => ++latestListRequest;
  const publishTriggers = (ticket: number, triggers: TriggerOverview[]) => {
    if (ticket === latestListRequest) dispatch({ type: 'MERGE_STATE', patch: { triggers } });
  };

  return {
    refreshAttention,
    async resolveAttention(id: string) {
      return tracked(dispatch, 'attention', `/api/attention/${id}/resolve`, async () => {
        await orchestratorOpsApi.resolveAttention(id);
        await refreshAttention();
      }, () => toast(dispatch, 'success', 'Attention item resolved'));
    },
    async createTrigger(projectId: string, body: TriggerDraftBody) {
      const ticket = claimListRequest();
      return tracked(dispatch, 'triggers', `/api/projects/${projectId}/triggers`, async () => {
        await orchestratorOpsApi.createTrigger(projectId, body);
        return orchestratorOpsApi.listProjectTriggers(projectId);
      }, (triggers) => {
        publishTriggers(ticket, triggers);
        toast(dispatch, 'success', `Trigger "${body.name}" created`);
      });
    },
    async loadProjectTriggers(projectId: string) {
      const ticket = claimListRequest();
      return tracked(dispatch, 'triggers', `/api/projects/${projectId}/triggers`,
        () => orchestratorOpsApi.listProjectTriggers(projectId),
        (triggers) => publishTriggers(ticket, triggers));
    },
    async updateTriggerBindings(id: string, bindings: TriggerBindings) {
      const ticket = claimListRequest();
      return tracked(dispatch, 'triggers', `/api/triggers/${id}`, async () => {
        const updated = await orchestratorOpsApi.updateTrigger(id, { bindings });
        return orchestratorOpsApi.listProjectTriggers(updated.project_id);
      }, (triggers) => {
        publishTriggers(ticket, triggers);
        toast(dispatch, 'success', 'Trigger sandbox settings saved');
      });
    },
    async pauseTrigger(id: string) {
      const ticket = claimListRequest();
      return tracked(dispatch, 'triggers', `/api/triggers/${id}/pause`, async () => {
        const updated = await orchestratorOpsApi.pauseTrigger(id);
        return orchestratorOpsApi.listProjectTriggers(updated.project_id);
      }, (triggers) => publishTriggers(ticket, triggers));
    },
    async resumeTrigger(id: string) {
      const ticket = claimListRequest();
      return tracked(dispatch, 'triggers', `/api/triggers/${id}/resume`, async () => {
        const updated = await orchestratorOpsApi.resumeTrigger(id);
        return orchestratorOpsApi.listProjectTriggers(updated.project_id);
      }, (triggers) => publishTriggers(ticket, triggers));
    },
    async fireTrigger(id: string, eventFields?: Record<string, string>) {
      return tracked(dispatch, 'triggers', `/api/triggers/${id}/fire`, async () => {
        const firing = await orchestratorOpsApi.fireTrigger(id, eventFields);
        const firings = await orchestratorOpsApi.listTriggerFirings(id);
        return { firings, firing };
      }, ({ firings }) => {
        dispatch({ type: 'SET_TRIGGER_FIRINGS', triggerId: id, firings });
        toast(dispatch, 'success', 'Trigger fired');
      });
    },
    async loadTriggerFirings(id: string) {
      await tracked(dispatch, 'triggers', `/api/triggers/${id}/firings`,
        () => orchestratorOpsApi.listTriggerFirings(id),
        (firings) => dispatch({ type: 'SET_TRIGGER_FIRINGS', triggerId: id, firings }));
    },
    async approveTriggerFiring(triggerId: string, firingId: string) {
      return tracked(dispatch, 'triggers', `/api/triggers/${triggerId}/firings/${firingId}/approve`, async () => {
        await orchestratorOpsApi.approveTriggerFiring(triggerId, firingId);
        return orchestratorOpsApi.listTriggerFirings(triggerId);
      }, (firings) => dispatch({ type: 'SET_TRIGGER_FIRINGS', triggerId, firings }));
    },
    async rejectTriggerFiring(triggerId: string, firingId: string) {
      return tracked(dispatch, 'triggers', `/api/triggers/${triggerId}/firings/${firingId}/reject`, async () => {
        await orchestratorOpsApi.rejectTriggerFiring(triggerId, firingId);
        return orchestratorOpsApi.listTriggerFirings(triggerId);
      }, (firings) => dispatch({ type: 'SET_TRIGGER_FIRINGS', triggerId, firings }));
    },
    async deleteTrigger(id: string) {
      return tracked(dispatch, 'triggers', `/api/triggers/${id}`, () => orchestratorOpsApi.deleteTrigger(id), () => {
        dispatch({ type: 'REMOVE_TRIGGER', id });
        toast(dispatch, 'info', 'Trigger deleted');
      });
    },
  };
}
