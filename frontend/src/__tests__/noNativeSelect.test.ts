import { readdirSync, readFileSync, statSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';

// Dropdowns use ChoiceSelect. A native <select> hands its popup to the operating system, which on
// macOS drew it outside the browser window; it also cannot be styled like the rest of the app.
const SRC_ROOT = path.resolve(__dirname, '..');
const NATIVE_SELECT = new RegExp('<' + 'select[\\s>]');

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((entry) => {
    const full = path.join(dir, entry);
    if (statSync(full).isDirectory()) return entry === '__tests__' ? [] : sourceFiles(full);
    return full.endsWith('.tsx') ? [full] : [];
  });
}

describe('dropdowns', () => {
  it('uses ChoiceSelect, never a native select', () => {
    const offenders = sourceFiles(SRC_ROOT)
      .filter((file) => NATIVE_SELECT.test(readFileSync(file, 'utf8')))
      .map((file) => path.relative(SRC_ROOT, file));
    expect(offenders).toEqual([]);
  });
});
