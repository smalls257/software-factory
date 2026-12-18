import type { SandboxMode } from './platformTypes';

export interface EngineOption { id: string; label: string }

/** Platform default engine per sandbox mode, keyed by the lowercase mode name (docker, local, codespaces). */
export type DefaultEngines = Record<string, string>;

export interface EngineSettings { defaultEngines?: DefaultEngines; engines?: EngineOption[] }

/** Run-param name the server reads for where a run executes; mirrors PlacementSettings.SandboxMode. */
export const SANDBOX_MODE_PARAM = 'sandbox_mode';

export const SANDBOX_MODES: readonly SandboxMode[] = ['Docker', 'Codespaces', 'Local'];

export const SANDBOX_MODE_OPTIONS = SANDBOX_MODES.map((mode) => ({ value: mode, label: mode }));

/** Run-param name the server reads to keep a failed run's Codespace; mirrors PlacementSettings.KeepSandboxOnFailure. */
export const KEEP_SANDBOX_PARAM = 'keep_sandbox_on_failure';

/** Only Codespaces has a sandbox worth keeping; the other modes ignore the param. */
export function canKeepSandbox(mode: SandboxMode): boolean {
  return mode === 'Codespaces';
}

export function sandboxModeKey(mode: SandboxMode): string {
  return mode.toLowerCase();
}

/** Mirrors the server's precedence minus the run request: project default, else the platform default for
 *  the mode. Empty means settings have not loaded; the form then sends no engine and the server decides. */
export function defaultEngineFor(projectDefault: string | null | undefined, settings: EngineSettings | null | undefined, mode: SandboxMode): string {
  return projectDefault || settings?.defaultEngines?.[sandboxModeKey(mode)] || '';
}

export function engineChoiceOptions(settings: EngineSettings | null | undefined): { value: string; label: string }[] {
  return (settings?.engines ?? []).map((engine) => ({ value: engine.id, label: engine.label }));
}

/** The pair every issue-run action carries; the engine is omitted when no default is known. */
export function issueRunPlacement(projectDefault: string | null | undefined, settings: EngineSettings | null | undefined, mode: SandboxMode) {
  const engine = defaultEngineFor(projectDefault, settings, mode);
  return { [SANDBOX_MODE_PARAM]: mode, ...(engine ? { engine } : {}) };
}
