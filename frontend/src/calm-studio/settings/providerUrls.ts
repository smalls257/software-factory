import type { Provider } from '../../core/platformTypes';

const normalizeUrl = (url: string) => url.trim().toLowerCase().replace(/\/+$/, '');

/** Maps provider id to the names of other providers that point at the same base URL. */
export function findDuplicateUrlPeers(providers: Provider[]): Map<string, string[]> {
  const byUrl = new Map<string, Provider[]>();
  for (const p of providers) {
    if (!p.base_url?.trim()) continue;
    const key = normalizeUrl(p.base_url);
    byUrl.set(key, [...(byUrl.get(key) ?? []), p]);
  }
  const peers = new Map<string, string[]>();
  for (const group of byUrl.values()) {
    if (group.length < 2) continue;
    group.forEach((p) => peers.set(p.id, group.filter((o) => o.id !== p.id).map((o) => o.display_name)));
  }
  return peers;
}
