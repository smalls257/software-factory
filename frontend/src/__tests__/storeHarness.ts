import { vi } from 'vitest';
import { createInitialFactoryState, factoryReducer, type StoreAction } from '../state/storeReducer';
import type { FactoryState } from '../state/storeTypes';

export interface Harness { dispatch: (action: StoreAction) => void; state: () => FactoryState }

/** The real reducer behind a dispatch, so tests assert on resulting state instead of dispatch call counts. */
export function createHarness(initial: FactoryState = createInitialFactoryState('sessions')): Harness {
  let current = initial;
  return { dispatch: (action) => { current = factoryReducer(current, action); }, state: () => current };
}

export type Reply = { status?: number; body: unknown; delayMs?: number } | (() => Promise<{ status?: number; body: unknown }>);

/** Real-shaped responses keyed by "METHOD /path"; an unrouted request fails the test loudly. */
export function stubFetch(routes: Record<string, Reply>) {
  const calls: string[] = [];
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const key = `${init?.method ?? 'GET'} ${String(input).split('?')[0]}`;
    calls.push(key);
    const route = routes[key];
    if (!route) throw new Error(`unrouted request ${key}`);
    const reply = typeof route === 'function' ? await route() : route;
    return new Response(JSON.stringify(reply.body), { status: reply.status ?? 200, headers: { 'Content-Type': 'application/json' } });
  });
  return calls;
}
