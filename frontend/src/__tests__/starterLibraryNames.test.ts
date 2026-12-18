import { readdirSync, readFileSync, statSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';

// Patterns are assembled from fragments so this file does not match its own scan.
const join = (...parts: string[][]) => parts.map((p) => p.join('_')).join('|');
const RETIRED_NAMES = new RegExp(`\\b(${join(
  ['feature', 'pr'], ['delivery', 'pipeline'], ['aws', 'gated', 'cicd'], ['prod', 'observer'],
  ['pr', 'auto', 'review'], ['discovery', 'triage'], ['http', 'health', 'probe'],
  ['human', 'gate'], ['raise', 'attention'], ['classify', 'pr'], ['auto', 'merge'], ['file', 'bug'],
  ['trigger', 'github', 'workflow'], ['poll', 'github', 'workflow'], ['dispatch', 'agent'],
  ['deploy', 'ssh', 'compose'], ['rollback', 'compose'], ['deploy', 'local', 'compose'], ['rollback', 'local', 'compose'],
  ['gate', 'python'], ['gate', 'typescript'], ['gate', 'dotnet'], ['gate', 'go'], ['converge', 'quality'],
)})\\b`);
const STARTER_LOOP_LITERAL = new RegExp(`\\b(${join(
  ['build', 'feature'], ['review', 'pull', 'request'], ['triage', 'ticket'],
  ['watch', 'health'], ['run', 'github', 'deploy'], ['deliver', 'feature'],
)})@\\d+`);

const SRC_ROOT = path.resolve(__dirname, '..');
const LIBRARY_FILE = path.join(SRC_ROOT, 'core', 'starterLibrary.ts');

function listSourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((entry) => {
    const full = path.join(dir, entry);
    if (statSync(full).isDirectory()) return listSourceFiles(full);
    return /\.tsx?$/.test(entry) && full !== LIBRARY_FILE ? [full] : [];
  });
}

function filesMatching(pattern: RegExp): string[] {
  return listSourceFiles(SRC_ROOT)
    .filter((file) => pattern.test(readFileSync(file, 'utf8')))
    .map((file) => path.relative(SRC_ROOT, file));
}

describe('starter library names', () => {
  it('scans enough files that an empty scan cannot pass', () => {
    expect(listSourceFiles(SRC_ROOT).length).toBeGreaterThan(50);
  });

  it('keeps retired loop and action names out of every file but starterLibrary.ts', () => {
    expect(filesMatching(RETIRED_NAMES)).toEqual([]);
  });

  it('keeps versioned starter loop refs out of every file but starterLibrary.ts', () => {
    expect(filesMatching(STARTER_LOOP_LITERAL)).toEqual([]);
  });
});
