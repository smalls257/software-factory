import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { assertE2eStack } from '../../e2e/stackIdentity';

describe('assertE2eStack', () => {
  it('accepts the e2e stack', () => {
    expect(() => assertE2eStack({ status: 'ok', stack_role: 'e2e' })).not.toThrow();
  });

  it.each([
    ['the live stack', { stack_role: 'live' }, 'stack_role="live"'],
    ['a stack that reports no role', {}, 'stack_role="undefined"'],
    ['a null body', null, 'stack_role="undefined"'],
  ])('refuses %s', (_label, health, expected) => {
    expect(() => assertE2eStack(health)).toThrow(expected);
  });

  it('points the operator at the test stack script', () => {
    expect(() => assertE2eStack({ stack_role: 'live' })).toThrow('./scripts/e2e-stack.sh up');
  });
});

describe('browser specs', () => {
  it('never name a host themselves, so the identity check covers every request', () => {
    const folder = join(process.cwd(), 'e2e');
    const offenders = readdirSync(folder)
      .filter((file) => file !== 'stackIdentity.ts' && file.endsWith('.ts'))
      .filter((file) => /(fetch|goto|request\.\w+)\(\s*['\"`]https?:\/\/(localhost|127\.0\.0\.1)/.test(readFileSync(join(folder, file), 'utf8')));
    expect(offenders).toEqual([]);
  });
});
