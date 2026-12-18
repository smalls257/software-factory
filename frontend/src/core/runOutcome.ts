/**
 * Engine termination codes are machine words; readers need a result sentence.
 * This is the single mapping from code to sentence. The raw code always travels
 * with the sentence so Details can show it, and unknown codes are surfaced
 * verbatim and labeled rather than being guessed at or hidden.
 */
export interface RunOutcome {
  headline: string;
  raw: string;
  known: boolean;
}

type Describe = (rest: string, cycles: number | null | undefined) => string;

const cyclesPhrase = (cycles: number | null | undefined) =>
  cycles ? `all ${cycles} allowed cycle${cycles === 1 ? '' : 's'}` : 'its cycle limit';

const FAILURE_HINTS: ReadonlyArray<readonly [RegExp, string]> = [
  [/TurnBudgetExceeded/i, 'A cycle failed: the agent ran out of turns'],
  [/Gate rejected/i, 'A cycle failed: a reviewer rejected the change'],
  [/approval channel/i, 'A cycle failed: the approval gate could not be reached'],
];

function describeCycleFailure(rest: string): string {
  const hint = FAILURE_HINTS.find(([pattern]) => pattern.test(rest));
  return hint ? hint[1] : 'A cycle failed';
}

const KNOWN_CODES: Readonly<Record<string, Describe>> = {
  completed: () => 'Completed',
  max_cycles_reached: (_rest, cycles) => `Ran to ${cyclesPhrase(cycles)} without converging`,
  converged: (rest) => (rest ? `Converged on ${rest}` : 'Converged'),
  cycle_failed: (rest) => describeCycleFailure(rest),
  budget_exceeded: () => 'Stopped: budget exceeded',
  worker_lease_expired: () => 'Stopped: the worker stopped responding',
  error_retries_exhausted: () => 'Gave up after repeated errors',
  cancelled: () => 'Cancelled',
};

/** `converged:<metric>` and `cycle_failed: <detail>` carry a payload after the first colon. */
export function splitOutcomeCode(raw: string): { code: string; rest: string } {
  const colon = raw.indexOf(':');
  if (colon < 0) return { code: raw.trim(), rest: '' };
  return { code: raw.slice(0, colon).trim(), rest: raw.slice(colon + 1).trim() };
}

export function describeOutcome(raw: string | null | undefined, cycles?: number | null): RunOutcome | null {
  if (!raw || !raw.trim()) return null;
  const { code, rest } = splitOutcomeCode(raw);
  const describe = KNOWN_CODES[code];
  if (!describe) return { headline: `Unrecognized outcome: ${raw}`, raw, known: false };
  return { headline: describe(rest, cycles), raw, known: true };
}
