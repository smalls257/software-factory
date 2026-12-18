// Dropdowns offer only the newest version of each loop, node or agent: an older version stays
// runnable for pins that already name it, but nobody should pick one for new work by accident.

/** The spelling a binding uses to follow the newest published version; the orchestrator resolves
 *  it to an exact name@N when a run is created, so every run still records what it ran. */
export const NEWEST = 'latest';

interface ParsedRef { name: string; version: number | null; raw: string }

export function parseRef(ref: string): ParsedRef {
  const at = ref.lastIndexOf('@');
  if (at <= 0) return { name: ref, version: null, raw: ref };
  const tail = ref.slice(at + 1);
  const version = Number(tail);
  if (tail === NEWEST || Number.isInteger(version)) return { name: ref.slice(0, at), version: tail === NEWEST ? null : version, raw: ref };
  return { name: ref, version: null, raw: ref };
}

export function followsNewest(ref: string): boolean {
  return ref.endsWith(`@${NEWEST}`) && parseRef(ref).name !== ref;
}

/** Keeps one ref per name, the highest exact version, in first-seen order. */
export function newestRefsOnly(refs: readonly string[]): string[] {
  const newest = new Map<string, ParsedRef>();
  for (const ref of refs) {
    const parsed = parseRef(ref);
    const seen = newest.get(parsed.name);
    if (!seen || (parsed.version ?? -1) > (seen.version ?? -1)) newest.set(parsed.name, parsed);
  }
  return Array.from(newest.values(), (r) => r.raw);
}

/** Moves a ref (pinned or name@latest) to the newest exact version of the same name in `candidates`. */
export function upgradeToNewest(ref: string, candidates: readonly string[]): string {
  const { name } = parseRef(ref);
  const exact = candidates.filter((c) => { const p = parseRef(c); return p.name === name && p.version !== null; });
  return newestRefsOnly([ref, ...exact])[0] ?? ref;
}

/** Published versions per loop name, newest first, for pickers that can show every version. */
export function publishedVersionsByLoop(loops: ReadonlyArray<{ name: string; published_versions?: number[] }>): Record<string, number[]> {
  return Object.fromEntries(loops.map((l) => [l.name, l.published_versions ?? []]));
}
