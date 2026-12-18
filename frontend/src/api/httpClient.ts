import type { ApiErrorPayload } from '../core/platformTypes';

export class ApiError extends Error {
  readonly status: number;
  readonly endpoint: string;
  readonly detail: string;
  /** Parsed JSON error body, so callers can branch on a machine-readable `reason` instead of the prose. */
  readonly body: Record<string, unknown> | null;

  constructor(status: number, endpoint: string, detail: string, body: Record<string, unknown> | null = null) {
    super(`API ${status} on ${endpoint}: ${detail}`);
    this.name = 'ApiError';
    this.status = status;
    this.endpoint = endpoint;
    this.detail = detail;
    this.body = body;
  }

  toPayload(): ApiErrorPayload {
    return {
      status: this.status,
      endpoint: this.endpoint,
      detail: this.detail,
      occurredAt: new Date().toISOString(),
    };
  }
}

export function buildQuery(params: Record<string, string | number | boolean | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') {
      search.set(key, String(value));
    }
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : '';
}

function parseJsonObject(text: string): Record<string, unknown> | null {
  try {
    const parsed: unknown = JSON.parse(text);
    return parsed !== null && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed as Record<string, unknown> : null;
  } catch {
    return null;
  }
}

function describeErrorBody(text: string, parsed: Record<string, unknown> | null): string {
  if (!parsed) return text;
  const candidate = parsed.detail ?? parsed.error ?? parsed.message ?? parsed.title;
  if (typeof candidate === 'string' && candidate.trim()) return candidate;
  if (Array.isArray(parsed.errors)) return parsed.errors.join('; ');
  return text;
}

export async function requestJson<T>(endpoint: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (init?.body && !headers.has('Content-Type') && typeof init.body === 'string') {
    headers.set('Content-Type', 'application/json');
  }

  let response: Response;
  try {
    response = await fetch(endpoint, { ...init, headers });
  } catch (err) {
    const detail = err instanceof Error ? err.message : 'Network request failed';
    throw new ApiError(0, endpoint, detail);
  }

  if (!response.ok) {
    const text = await response.text().catch(() => '');
    const body = parseJsonObject(text);
    const detail = text ? describeErrorBody(text, body) : response.statusText || `HTTP ${response.status}`;
    throw new ApiError(response.status, endpoint, detail, body);
  }

  if (response.status === 204 || response.status === 205) {
    return undefined as T;
  }

  const text = await response.text();
  if (!text) return undefined as T;
  return JSON.parse(text) as T;
}
