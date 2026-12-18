import { describe, expect, it } from 'vitest';
import { formatAbsoluteLocal, formatRelativeTime } from '../timeFormat';

const NOW = Date.parse('2026-12-15T12:00:00Z');

describe('formatRelativeTime', () => {
  it.each([
    ['2026-12-15T11:59:40Z', 'just now'],
    ['2026-12-15T11:55:00Z', '5 min ago'],
    ['2026-12-15T09:00:00Z', '3 h ago'],
    ['2026-12-13T12:00:00Z', '2 d ago'],
  ])('%s -> %s', (iso, expected) => {
    expect(formatRelativeTime(iso, NOW)).toBe(expected);
  });

  it('falls back to a local date beyond 30 days', () => {
    expect(formatRelativeTime('2026-01-01T00:00:00Z', NOW)).toBe(new Date('2026-01-01T00:00:00Z').toLocaleDateString());
  });

  it('names unreadable input instead of showing Invalid Date', () => {
    expect(formatRelativeTime('garbage', NOW)).toContain('unreadable');
    expect(formatAbsoluteLocal('garbage')).toContain('unreadable');
  });
});
