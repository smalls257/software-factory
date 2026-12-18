import { describe, expect, it } from 'vitest';
import { describeAttention } from '../attentionLabel';
import { describeOutcome, splitOutcomeCode } from '../runOutcome';
import { cleanTaskTitle, formatDuration, shortRunId } from '../sessionRowModel';

describe('describeOutcome', () => {
  it('turns max_cycles_reached into a sentence that is not mistaken for success or failure', () => {
    const outcome = describeOutcome('max_cycles_reached', 3);
    expect(outcome).toEqual({ headline: 'Ran to all 3 allowed cycles without converging', raw: 'max_cycles_reached', known: true });
  });

  it('calls a finished one-cycle run completed', () => {
    expect(describeOutcome('completed', 1)).toEqual({ headline: 'Completed', raw: 'completed', known: true });
  });

  it('maps cycle_failed to a plain sentence and keeps the raw text for Details', () => {
    const raw = 'cycle_failed: TurnBudgetExceeded: PI turn budget exceeded [test_writer attempt 1/3]';
    const outcome = describeOutcome(raw);
    expect(outcome?.headline).toBe('A cycle failed: the agent ran out of turns');
    expect(outcome?.raw).toBe(raw);
  });

  it('falls back to a generic failure sentence for an unrecognized failure detail', () => {
    expect(describeOutcome('cycle_failed: RuntimeError: boom')?.headline).toBe('A cycle failed');
  });

  it('reads the converged metric from the payload', () => {
    expect(describeOutcome('converged:tests_green')?.headline).toBe('Converged on tests_green');
  });

  it('shows an unknown code raw and labels it instead of hiding it', () => {
    const outcome = describeOutcome('quantum_flux_detected');
    expect(outcome).toEqual({ headline: 'Unrecognized outcome: quantum_flux_detected', raw: 'quantum_flux_detected', known: false });
  });

  it('returns null when there is no code', () => {
    expect(describeOutcome(null)).toBeNull();
    expect(describeOutcome('  ')).toBeNull();
  });

  it('splits only at the first colon', () => {
    expect(splitOutcomeCode('cycle_failed: a: b')).toEqual({ code: 'cycle_failed', rest: 'a: b' });
  });
});

describe('describeAttention', () => {
  it('says the agent asked for help without the node id', () => {
    expect(describeAttention('attention_raised', 'ask_for_help')).toBe('Agent asked for help');
  });
  it('names the stage when the node is a real stage', () => {
    expect(describeAttention('attention_raised', 'review')).toBe('Agent asked for help at stage "review"');
  });
  it('labels unknown events as such', () => {
    expect(describeAttention('weird_event', 'x')).toBe('Unrecognized event: weird_event');
  });
});

describe('session timing helpers', () => {
  it('formats durations and refuses negative or missing spans', () => {
    expect(formatDuration('2026-01-01T00:00:00Z', '2026-01-01T00:03:04Z')).toBe('3m 4s');
    expect(formatDuration('2026-01-01T00:00:00Z', '2026-01-01T02:05:00Z')).toBe('2h 5m');
    expect(formatDuration('2026-01-01T00:00:10Z', '2026-01-01T00:00:00Z')).toBe('');
    expect(formatDuration('2026-01-01T00:00:00Z', null)).toBe('');
  });
  it('shortens real run ids only', () => {
    expect(shortRunId('f63ec2c3-aaaa-bbbb-cccc-000000000001')).toBe('f63ec2c3');
    expect(shortRunId('00000000-0000-0000-0000-000000000000')).toBe('');
  });
});

describe('cleanTaskTitle', () => {
  it('keeps the issue title and drops the body that older tasks stored after it', () => {
    const stored = "#4: Tests delete the developer's data/ folder\n\nThe teardown in `tests/test_database.";
    expect(cleanTaskTitle(stored)).toBe("Tests delete the developer's data/ folder");
  });
  it('cuts an over-long first line at a word with an ellipsis', () => {
    const cleaned = cleanTaskTitle(`${'word '.repeat(30)}`);
    expect(cleaned.endsWith('…')).toBe(true);
    expect(cleaned.length).toBeLessThanOrEqual(80);
  });
  it('returns empty for a missing title so callers can fall back loudly', () => {
    expect(cleanTaskTitle(null)).toBe('');
  });
});
