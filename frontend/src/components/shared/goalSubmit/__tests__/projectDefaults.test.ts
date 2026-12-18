import { describe, expect, it } from 'vitest';
import type { Project } from '../../../../core/executionTypes';
import { newestRefsOnly, upgradeToNewest } from '../../../../core/newestRefs';
import { buildLoopOptions, defaultLoopForProject } from '../projectDefaults';

const loops = [
  { name: 'alpha_loop', is_active: true, latest_version: 6 },
  { name: 'draft_loop', is_active: true, latest_version: null },
  { name: 'old_loop', is_active: false, latest_version: 3 },
  { name: 'gamma_loop', is_active: true, latest_version: 8 },
];

describe('loop choices in Submit Run', () => {
  it('offers active loops at their newest published version only', () => {
    expect(buildLoopOptions(loops)).toEqual(['alpha_loop@6', 'gamma_loop@8']);
  });

  it('keeps a pinned project default as chosen, and shows a newest-following one as today\'s version', () => {
    expect(buildLoopOptions(loops, 'alpha_loop@5')).toEqual(['alpha_loop@6', 'gamma_loop@8']);
    expect(defaultLoopForProject({ defaultLoopRef: 'alpha_loop@5' } as Project, null, loops)).toBe('alpha_loop@5');
    expect(defaultLoopForProject({ defaultLoopRef: 'alpha_loop@latest' } as Project, null, loops)).toBe('alpha_loop@6');
  });

  it('defaults to the newest published version of the Studio selection, else the first published loop', () => {
    expect(defaultLoopForProject(null, 'gamma_loop', loops)).toBe('gamma_loop@8');
    expect(defaultLoopForProject(null, null, loops)).toBe('alpha_loop@6');
    expect(defaultLoopForProject(null, null, [loops[1]])).toBe('');
  });
});

describe('newestRefsOnly', () => {
  it('keeps one ref per name at its highest version, in first-seen order', () => {
    expect(newestRefsOnly(['b@2', 'a@1', 'b@5', 'a@3', 'plain'])).toEqual(['b@5', 'a@3', 'plain']);
  });

  it('treats name@latest as the same loop, replaced by any exact version', () => {
    expect(newestRefsOnly(['a@latest', 'a@4'])).toEqual(['a@4']);
    expect(newestRefsOnly(['a@latest'])).toEqual(['a@latest']);
    expect(upgradeToNewest('a@latest', ['a@2', 'a@7', 'b@9'])).toBe('a@7');
  });
});
