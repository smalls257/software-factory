import type { AgentDefinition } from '../../core/catalogTypes';

// Run-time substitution happens in the worker, so the registry lists one placeholder entry per stack family.
const STACK_TEMPLATE_IMAGE = 'software-factory-sandbox-${stack}:latest';
const TEMPLATE_SLOT = /\$\{(\w+)\}/g;

export function declaredImageNames(agentDefinitions: AgentDefinition[]): string[] {
  const fromAgents = agentDefinitions.map((a) => String(a.execution_environment?.container_image || '')).filter(Boolean);
  return Array.from(new Set([STACK_TEMPLATE_IMAGE, ...fromAgents]));
}

export function isTemplateImage(image: string): boolean {
  return /\$\{\w+\}/.test(image);
}

// Raw `${stack}` is shell-style syntax users should never have to decode.
export function displayImageName(image: string): string {
  return image.replace(TEMPLATE_SLOT, '<$1>');
}

export function templateExplanation(image: string): string {
  const slots = [...image.matchAll(TEMPLATE_SLOT)].map((m) => `<${m[1]}>`);
  return `${slots.join(', ')} is filled in automatically when a run starts, using the project's language stack, so one entry covers every project.`;
}
