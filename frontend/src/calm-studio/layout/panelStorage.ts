// Layout preferences are cosmetic, so a blocked or full localStorage must not break rendering.
// Failures are logged (never swallowed) and the in-memory value keeps working for the session.

export function readStoredNumber(key: string | null, fallback: number): number {
  if (!key || typeof window === 'undefined') return fallback;
  try {
    const parsed = Number(window.localStorage.getItem(key));
    return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
  } catch (err) {
    console.warn(`[layout] could not read "${key}" from localStorage`, err);
    return fallback;
  }
}

export function readStoredFlag(key: string, fallback: boolean): boolean {
  if (typeof window === 'undefined') return fallback;
  try {
    const raw = window.localStorage.getItem(key);
    return raw === null ? fallback : raw === 'true';
  } catch (err) {
    console.warn(`[layout] could not read "${key}" from localStorage`, err);
    return fallback;
  }
}

export function writeStored(key: string | null, value: number | boolean): void {
  if (!key || typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(key, String(value));
  } catch (err) {
    console.warn(`[layout] could not persist "${key}" to localStorage`, err);
  }
}
