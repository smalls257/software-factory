const MS_PER_MINUTE = 60_000;
const MINUTES_PER_HOUR = 60;

export type KeptSandboxOutcome = 'released' | 'already_gone';

// The name is server-supplied and the command is pasted into a terminal, so it is single-quoted
// (the only quoting the shell does not interpret) with embedded quotes closed, escaped and reopened.
export function sshCommandFor(codespaceName: string): string {
  return `gh codespace ssh -c '${codespaceName.replaceAll("'", "'\\''")}'`;
}

/** Date.parse only: the orchestrator sends ISO-8601 with an offset, and an unparseable value must not become a countdown. */
export function describeTimeLeft(expiresAt: string, nowMs: number): string {
  const expiresMs = Date.parse(expiresAt);
  if (Number.isNaN(expiresMs)) return 'Expiry unknown';
  const minutesLeft = Math.floor((expiresMs - nowMs) / MS_PER_MINUTE);
  if (minutesLeft <= 0) return 'Expired';
  if (minutesLeft < MINUTES_PER_HOUR) return `${minutesLeft}m`;
  return `${Math.floor(minutesLeft / MINUTES_PER_HOUR)}h ${minutesLeft % MINUTES_PER_HOUR}m`;
}

export function hasExpired(expiresAt: string, nowMs: number): boolean {
  const expiresMs = Date.parse(expiresAt);
  return !Number.isNaN(expiresMs) && expiresMs <= nowMs;
}

export function describeKeepWindow(expiresAt: string | null, nowMs: number): string {
  if (!expiresAt || Number.isNaN(Date.parse(expiresAt))) return 'Deletion time unknown: check GitHub for this Codespace.';
  if (hasExpired(expiresAt, nowMs)) return 'Past its keep time: GitHub may already have deleted it.';
  return `Deleted automatically in ${describeTimeLeft(expiresAt, nowMs)}.`;
}
