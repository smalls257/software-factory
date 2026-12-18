import { describe, expect, it } from 'vitest';
import type { Run } from '../../../core/executionTypes';
import { matchesPaletteQuery, paletteKindLabel, runPaletteItem } from '../paletteItems';

const run = { id: '937c9600-aaaa-bbbb-cccc-000000000001', status: 'Failed', task: { title: 'Fix the add button', repo: 'me/app' } } as Run;

describe('command palette items', () => {
  it('titles a run by its task and tells same-titled runs apart by short id, with no full GUID', () => {
    const item = runPaletteItem(run);
    expect(item.title).toBe('Fix the add button');
    expect(item.subtitle).toBe('Failed · run 937c9600 · me/app');
    expect(item.subtitle).not.toContain(run.id);
  });

  it('calls shell entries Page and still matches a search for either word', () => {
    expect(paletteKindLabel('shell')).toBe('Page');
    const page = { id: 's', kind: 'shell' as const, title: 'Settings', subtitle: '/settings' };
    expect(matchesPaletteQuery(page, 'page')).toBe(true);
    expect(matchesPaletteQuery(page, 'shell')).toBe(true);
  });
});
