/**
 * API client for Trilha frontend.
 *
 * Wraps fetch with:
 *  - Authorization: Bearer <token> read from sessionStorage
 *  - 401 handling: clears token and dispatches `auth:unauthorized` window event
 *  - JSON request/response by default
 *
 * No secrets are stored in this module. The token lives only in sessionStorage.
 */

type FetchInput = RequestInfo | URL;
type FetchInit = RequestInit & {
  /** Optional callback invoked when a 401 is received (before redirect). */
  onUnauthorized?: () => void;
};

const TOKEN_KEY = "trilha_token";

/** Read the stored JWT from sessionStorage (memory-only equivalent for the tab). */
export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return sessionStorage.getItem(TOKEN_KEY);
}

/** Persist the JWT in sessionStorage. */
export function setToken(token: string): void {
  if (typeof window === "undefined") return;
  sessionStorage.setItem(TOKEN_KEY, token);
}

/** Remove the JWT from sessionStorage. */
export function clearToken(): void {
  if (typeof window === "undefined") return;
  sessionStorage.removeItem(TOKEN_KEY);
}

/** Build default headers for an authenticated JSON request. */
function authHeaders(init: FetchInit = {}): HeadersInit {
  const token = getToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init.headers as Record<string, string>),
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  return headers;
}

/**
 * Fetch wrapper. On 401: clears the token, calls onUnauthorized if provided,
 * and dispatches a window `auth:unauthorized` event so the router can redirect.
 */
export async function apiClient(
  input: FetchInput,
  init: FetchInit = {}
): Promise<Response> {
  const { onUnauthorized, ...fetchInit } = init;

  const response = await fetch(input, {
    ...fetchInit,
    headers: authHeaders(fetchInit),
  });

  if (response.status === 401) {
    clearToken();
    if (onUnauthorized) onUnauthorized();
    if (typeof window !== "undefined") {
      window.dispatchEvent(new Event("auth:unauthorized"));
    }
  }

  return response;
}

/** Convenience: json body helper. */
export function jsonBody(data: unknown): string {
  return JSON.stringify(data);
}
