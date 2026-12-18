import { describe, expect, it } from 'vitest';
import { buildShellUrl, parseShellRoute } from '../core/urlRouting';
import { STARTER_LOOPS, starterLoopName } from '../core/starterLibrary';

describe('urlRouting', () => {
  it('parses all five Calm Studio workspace paths and selection query parameters', () => {
    const parsed = parseShellRoute(
      '/intake',
      `?project=p1&run=r2&loop=${STARTER_LOOPS.deliverFeature}&entity=trigger:t9`,
    );
    expect(parsed.shellId).toBe('intake');
    expect(parsed.selection).toEqual({
      projectId: 'p1',
      runId: 'r2',
      loopName: starterLoopName(STARTER_LOOPS.deliverFeature),
      loopVersion: Number(STARTER_LOOPS.deliverFeature.split('@')[1]),
      entityKind: 'trigger',
      entityId: 't9',
    });

    expect(parseShellRoute('/sessions', '').shellId).toBe('sessions');
    expect(parseShellRoute('/studio', '').shellId).toBe('studio');
    expect(parseShellRoute('/registry', '').shellId).toBe('registry');
    expect(parseShellRoute('/settings', '').shellId).toBe('settings');
  });

  it('defaults root and unknown paths to sessions and preserves selection across workspaces', () => {
    const rootRoute = parseShellRoute('/', '');
    expect(rootRoute.shellId).toBe('sessions');

    const initial = parseShellRoute('/unknown', '?project=p9&run=r7');
    expect(initial.shellId).toBe('sessions');
    expect(buildShellUrl('studio', initial.selection)).toBe('/studio?project=p9&run=r7');
    expect(buildShellUrl('registry', initial.selection)).toBe('/registry?project=p9&run=r7');
    expect(buildShellUrl('settings', initial.selection)).toBe('/settings?project=p9&run=r7');
  });
});
