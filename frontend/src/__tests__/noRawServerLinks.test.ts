import { readdirSync, readFileSync, statSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';

// A server-supplied URL (PR link, trace base URL, tracker issue) must go through WebLink, which only
// links http(s). A raw anchor with a dynamic href would let a stored javascript: URL run on click.
const SRC_ROOT = path.resolve(__dirname, '..');
const RAW_DYNAMIC_ANCHOR = new RegExp('<' + 'a\\s[^>]*href=\\{(?!USER_GUIDE_PATH\\})');

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((entry) => {
    const full = path.join(dir, entry);
    if (statSync(full).isDirectory()) return entry === '__tests__' ? [] : sourceFiles(full);
    return full.endsWith('.tsx') && entry !== 'WebLink.tsx' ? [full] : [];
  });
}

describe('links', () => {
  it('render server-supplied URLs through WebLink, never a raw anchor', () => {
    const offenders = sourceFiles(SRC_ROOT)
      .filter((file) => RAW_DYNAMIC_ANCHOR.test(readFileSync(file, 'utf8')))
      .map((file) => path.relative(SRC_ROOT, file));
    expect(offenders).toEqual([]);
  });
});
