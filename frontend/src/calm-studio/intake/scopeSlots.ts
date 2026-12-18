import type { Project } from '../../core/executionTypes';

export const BUILTIN_SLOTS = new Set(['stack', 'deploy_workflow', 'prod_health_url']);

/** Unknown slots stay empty: another project's value is never a safe default. */
export function readSlot(project: Project | null, key: string): string {
  const raw = project?.slotOverrides?.[key];
  return raw !== undefined && raw !== null ? String(raw) : '';
}

export function readExtraSlots(project: Project | null): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [key, val] of Object.entries(project?.slotOverrides ?? {})) {
    if (!BUILTIN_SLOTS.has(key) && val !== undefined && val !== null) out[key] = String(val);
  }
  return out;
}

/** Stacks offered when choosing; a stored value outside this list is still shown. */
export const STACK_CHOICES = ['python', 'dotnet', 'node', 'java', 'go', 'rust', 'ruby'] as const;
