import { KEEP_SANDBOX_PARAM, SANDBOX_MODES, SANDBOX_MODE_PARAM, canKeepSandbox, sandboxModeKey } from './engineChoice';
import type { SandboxMode } from './platformTypes';
import type { TriggerBindings } from './triggerTypes';

/** mode null means "use the project default": no sandbox_mode binding is written. */
export interface TriggerSandboxChoice { mode: SandboxMode | null; keep: boolean }

export const NO_SANDBOX_CHOICE: TriggerSandboxChoice = { mode: null, keep: false };

// PATCH replaces bindings wholesale, so every binding that is not a sandbox one must pass through.
export function applySandboxBindings(existing: TriggerBindings, choice: TriggerSandboxChoice): TriggerBindings {
  if (!isSandboxEditable(existing)) return existing;
  const { [SANDBOX_MODE_PARAM]: _mode, [KEEP_SANDBOX_PARAM]: _keep, ...others } = existing;
  return { ...others, ...sandboxLiterals(choice) };
}

export function sandboxChoiceFrom(bindings: TriggerBindings): TriggerSandboxChoice {
  const bound = literalOf(bindings, SANDBOX_MODE_PARAM);
  const mode = SANDBOX_MODES.find((m) => sandboxModeKey(m) === bound) ?? null;
  return { mode, keep: mode !== null && canKeepSandbox(mode) && literalOf(bindings, KEEP_SANDBOX_PARAM) === true };
}

// Saving rewrites both sandbox bindings from the editor's choice, so it may only run when that choice
// can express what is stored. Anything else (event-fed, unknown mode, orphan keep) would be silently deleted.
export function isSandboxEditable(bindings: TriggerBindings): boolean {
  const modeBinding = bindings[SANDBOX_MODE_PARAM];
  const keepBinding = bindings[KEEP_SANDBOX_PARAM];
  const modeOk = !modeBinding || sandboxChoiceFrom(bindings).mode !== null;
  return modeOk && keepIsRepresentable(bindings, keepBinding);
}

function keepIsRepresentable(bindings: TriggerBindings, keepBinding: TriggerBindings[string] | undefined): boolean {
  if (!keepBinding) return true;
  if (keepBinding.kind !== 'value' || typeof keepBinding.value !== 'boolean') return false;
  return keepBinding.value === false || sandboxChoiceFrom(bindings).keep;
}

function sandboxLiterals({ mode, keep }: TriggerSandboxChoice): TriggerBindings {
  if (!mode) return {};
  const modeBinding: TriggerBindings = { [SANDBOX_MODE_PARAM]: { kind: 'value', value: sandboxModeKey(mode) } };
  return keep && canKeepSandbox(mode) ? { ...modeBinding, [KEEP_SANDBOX_PARAM]: { kind: 'value', value: true } } : modeBinding;
}

function literalOf(bindings: TriggerBindings, name: string): unknown {
  const binding = bindings[name];
  return binding?.kind === 'value' ? binding.value : undefined;
}
