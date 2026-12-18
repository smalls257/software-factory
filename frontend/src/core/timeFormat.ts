const MINUTE_MS = 60_000;
const HOUR_MS = 60 * MINUTE_MS;
const DAY_MS = 24 * HOUR_MS;
const RELATIVE_WINDOW_DAYS = 30;

// The API sends UTC ISO strings; people read their own clock, so every display goes through here.
export function formatAbsoluteLocal(iso: string): string {
  const parsed = new Date(iso);
  return Number.isNaN(parsed.getTime()) ? `unreadable time "${iso}"` : parsed.toLocaleString();
}

export function formatRelativeTime(iso: string, nowMs: number = Date.now()): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return `unreadable time "${iso}"`;
  const ageMs = nowMs - parsed.getTime();
  if (ageMs < MINUTE_MS) return 'just now';
  if (ageMs < HOUR_MS) return `${Math.floor(ageMs / MINUTE_MS)} min ago`;
  if (ageMs < DAY_MS) return `${Math.floor(ageMs / HOUR_MS)} h ago`;
  if (ageMs < RELATIVE_WINDOW_DAYS * DAY_MS) return `${Math.floor(ageMs / DAY_MS)} d ago`;
  return parsed.toLocaleDateString();
}
