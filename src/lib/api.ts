export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

/**
 * GET a JSON endpoint. The API already sanitises its error messages (docs/API.md), so
 * the body's `error` string is surfaced verbatim; anything else becomes a generic
 * transport message rather than a guess about the server's internals.
 */
export async function apiGet<T>(url: string, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, {
      signal,
      headers: { Accept: 'application/json' },
    });
  } catch (error) {
    if (isAbort(error)) throw error;
    throw new ApiError('Could not reach the Atlas API.', 0);
  }

  const text = await response.text();
  let payload: unknown = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }

  if (!response.ok) {
    const message = readErrorMessage(payload) ?? `Request failed (HTTP ${response.status}).`;
    throw new ApiError(message, response.status);
  }

  if (payload === null) throw new ApiError('The API returned an unreadable response.', response.status);
  return payload as T;
}

function readErrorMessage(payload: unknown): string | null {
  if (payload && typeof payload === 'object' && 'error' in payload) {
    const value = (payload as { error?: unknown }).error;
    if (typeof value === 'string' && value.trim()) return value.trim();
  }
  return null;
}

export function isAbort(error: unknown): boolean {
  return error instanceof DOMException ? error.name === 'AbortError' : false;
}

/** User-facing text for a failed request; never leaks stack traces or URLs. */
export function describeError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 0) {
      return 'Could not reach the Atlas API. Start it with `npm run dev` (API on port 3001) and try again.';
    }
    return error.message;
  }
  return 'Something went wrong while loading this view.';
}
