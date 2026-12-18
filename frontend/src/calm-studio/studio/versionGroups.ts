export interface VersionedItem { name: string; version: number }

export interface VersionGroup<T extends VersionedItem> {
  name: string;
  /** Newest first; index 0 is the only version offered for new work. */
  versions: T[];
}

/** One group per name: the list counts agents, not every published version of them. */
export function groupByName<T extends VersionedItem>(items: T[]): Array<VersionGroup<T>> {
  const byName = new Map<string, T[]>();
  for (const item of items) byName.set(item.name, [...(byName.get(item.name) ?? []), item]);
  return Array.from(byName, ([name, versions]) => ({
    name,
    versions: [...versions].sort((a, b) => b.version - a.version),
  }));
}
