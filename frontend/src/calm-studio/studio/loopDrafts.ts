import type { StudioLoopDraft, StudioPhaseDraft } from '../../core/loopDslGenerator';
import { STARTER_LOOPS, starterLoopName } from '../../core/starterLibrary';

const DEFAULT_MACRO_PHASES: StudioPhaseDraft[] = [
  { id: 'discovery', name: '1. Discovery', type: 'discovery', environment: '', slotName: 'discovery_loop', childLoopRef: STARTER_LOOPS.triageTicket, gateType: 'all_tasks_completed', onFailure: '' },
  { id: 'build', name: '2. Build', type: 'build', environment: '', slotName: 'build_loop', childLoopRef: STARTER_LOOPS.buildFeature, gateType: 'all_tasks_completed', onFailure: '' },
  { id: 'deploy', name: '3. Deploy', type: 'deploy', environment: 'production', slotName: 'deploy_loop', childLoopRef: STARTER_LOOPS.runGithubDeploy, gateType: 'deploy_healthy', onFailure: '' },
  { id: 'observe', name: '4. Observe', type: 'observe', environment: 'production', slotName: 'observe_loop', childLoopRef: STARTER_LOOPS.watchHealth, gateType: 'deploy_healthy', onFailure: '' },
];

export const DEFAULT_LOOP_DRAFT: StudioLoopDraft = {
  name: starterLoopName(STARTER_LOOPS.deliverFeature), version: 1,
  description: 'Composable end-to-end delivery lifecycle across Discovery, Build, Deploy, and Observe',
  executionMode: 'standard', maxCycles: 1, outputs: ['branch', 'pr_url', 'pr_merged', 'gate_passed', 'error'],
  isMacro: true, phases: DEFAULT_MACRO_PHASES, nodes: [], edges: [],
};

export const DEFAULT_SLOT_FALLBACK: Record<string, string> = { stack: '', deploy_workflow: '', prod_health_url: '' };

export function buildFallbackChildDraft(childRef: string, firstNode?: { name: string; version: number }): StudioLoopDraft {
  const childName = childRef.split('@')[0];
  const isObserver = childName.includes('observer') || childName.includes('discovery');
  const nodes = firstNode ? [{ id: 'step_1', kind: 'action' as const, ref: `${firstNode.name}@${firstNode.version}`, params: {}, x: 100, y: 150 }] : [];
  return {
    name: childName, version: Number(childRef.split('@')[1]) || 0,
    description: `Child loop ${childRef}`, executionMode: isObserver ? 'observer' : 'standard',
    maxCycles: 1, outputs: ['error'], isMacro: false, phases: [], nodes, edges: [], synthesized: true,
  };
}

export function buildNewLoopDraft(isMacro: boolean, nextNumber: number, firstAgent?: { name: string; version: number }): StudioLoopDraft {
  return {
    name: isMacro ? `macro_pipeline_${nextNumber}` : `custom_loop_${nextNumber}`,
    version: 1, description: isMacro ? 'Composable macro delivery lifecycle' : 'Custom workflow loop',
    executionMode: 'standard', maxCycles: 1, outputs: ['error'], isMacro,
    phases: isMacro ? DEFAULT_MACRO_PHASES : [],
    nodes: isMacro || !firstAgent ? [] : [{ id: firstAgent.name, kind: 'agent', ref: `${firstAgent.name}@${firstAgent.version}`, params: {}, x: 90, y: 150 }], edges: [],
  };
}
