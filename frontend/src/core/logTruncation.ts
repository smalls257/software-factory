const PAGE_SIZE = 500;

/**
 * Says why the loaded transcript may be incomplete, or null when it is whole.
 * Without a total from the API, a full last page is the only sign that more may exist.
 */
export function truncationNotice(loaded: number, total: number | null): string | null {
  if (total !== null) {
    return loaded < total ? `Showing the first ${loaded.toLocaleString()} of ${total.toLocaleString()} stored chunks.` : null;
  }
  return loaded > 0 && loaded % PAGE_SIZE === 0 ? `Showing ${loaded.toLocaleString()} chunks; more may not be loaded.` : null;
}
