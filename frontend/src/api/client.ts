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
  /** Whether to dispatch `auth:unauthorized` on 401. Defaults to true. */
  dispatchUnauthorizedEvent?: boolean;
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
  const {
    onUnauthorized,
    dispatchUnauthorizedEvent = true,
    ...fetchInit
  } = init;

  const response = await fetch(input, {
    ...fetchInit,
    headers: authHeaders(fetchInit),
  });

  if (response.status === 401) {
    clearToken();
    if (onUnauthorized) onUnauthorized();
    if (dispatchUnauthorizedEvent && typeof window !== "undefined") {
      window.dispatchEvent(new Event("auth:unauthorized"));
    }
  }

  return response;
}

/** Convenience: json body helper. */
export function jsonBody(data: unknown): string {
  return JSON.stringify(data);
}

// ============================================================================
// Chat API helpers (M2-07)
// ============================================================================

export interface Conversation {
  id: string;
  title: string | null;
  created_at?: string;
  updated_at: string;
}

export interface Message {
  role: string;
  content: string;
}

export interface ConversationCreated {
  id: string;
  title: string | null;
  created_at: string;
}

export type SSEEvent =
  | { type: "token"; data: string }
  | { type: "done"; data: { latency_ms: number } }
  | { type: "error"; data: { message: string } }
  | { type: "message"; data: Message }
  | { type: "unknown"; event: string; data: unknown };

function tryParseJSON(value: string): unknown {
  try {
    return JSON.parse(value);
  } catch {
    return value;
  }
}

/**
 * Parse a `text/event-stream` response incrementally, yielding each complete
 * SSE frame as it arrives. Handles frames split across chunks by buffering.
 */
export async function* parseSSEStream(
  response: Response
): AsyncGenerator<SSEEvent> {
  if (!response.body) {
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let currentEvent = "";
  let currentData = "";

  const flushFrame = (): SSEEvent | null => {
    if (!currentData && !currentEvent) return null;
    const data = tryParseJSON(currentData);
    const event = currentEvent;
    currentEvent = "";
    currentData = "";
    if (event === "token") return { type: "token", data: data as string };
    if (event === "done") return { type: "done", data: data as { latency_ms: number } };
    if (event === "error") return { type: "error", data: data as { message: string } };
    if (event === "message") return { type: "message", data: data as Message };
    return { type: "unknown", event, data };
  };

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (value) {
        buffer += decoder.decode(value, { stream: true });
      }

      // Process all complete lines currently in the buffer.
      while (true) {
        const newlineIdx = buffer.indexOf("\n");
        if (newlineIdx === -1) break;

        const line = buffer.slice(0, newlineIdx);
        buffer = buffer.slice(newlineIdx + 1);

        if (line === "") {
          // Empty line terminates an SSE frame.
          const frame = flushFrame();
          if (frame) yield frame;
        } else if (line.startsWith("event:")) {
          currentEvent = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          // Remove "data:" prefix and exactly one leading space if present (per SSE spec).
          // Do NOT use .trim() — it would strip intentional leading spaces in token deltas
          // (e.g. " do Brasil" -> "do Brasil"), breaking live stream spacing.
          let part = line.slice(5);
          if (part.startsWith(" ")) part = part.slice(1);
          currentData = currentData ? currentData + "\n" + part : part;
        }
        // Ignore id:, retry:, and other unknown fields.
      }

      if (done) break;
    }

    // Flush the decoder and process any remaining lines.
    buffer += decoder.decode();
    while (true) {
      const newlineIdx = buffer.indexOf("\n");
      if (newlineIdx === -1) break;

      const line = buffer.slice(0, newlineIdx);
      buffer = buffer.slice(newlineIdx + 1);

      if (line === "") {
        const frame = flushFrame();
        if (frame) yield frame;
      } else if (line.startsWith("event:")) {
        currentEvent = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        // Remove "data:" prefix and exactly one leading space if present (per SSE spec).
        // Do NOT use .trim() — it would strip intentional leading spaces in token deltas
        // (e.g. " do Brasil" -> "do Brasil"), breaking live stream spacing.
        let part = line.slice(5);
        if (part.startsWith(" ")) part = part.slice(1);
        currentData = currentData ? currentData + "\n" + part : part;
      }
    }

    // Yield any trailing frame without a terminating blank line.
    const frame = flushFrame();
    if (frame) yield frame;
  } finally {
    reader.releaseLock();
  }
}

/**
 * Create a new empty conversation owned by the current user.
 * Returns the created conversation `{id, title, created_at}`.
 */
export async function createConversation(title?: string): Promise<ConversationCreated> {
  const response = await apiClient("/api/conversations", {
    method: "POST",
    body: jsonBody({ title }),
  });

  if (!response.ok) {
    if (response.status === 401) {
      throw new Error("unauthorized");
    }
    throw new Error(`Failed to create conversation: ${response.status}`);
  }

  return response.json();
}

/**
 * Send a message and stream the assistant response token-by-token.
 * Yields SSE frames: `token`, `done`, or `error`.
 */
export async function* streamChat(
  conversationId: string,
  content: string,
  { signal }: { signal?: AbortSignal } = {}
): AsyncGenerator<SSEEvent> {
  const response = await apiClient(`/api/chat/${conversationId}/message`, {
    method: "POST",
    body: jsonBody({ content }),
    signal,
  });

  if (!response.ok) {
    if (response.status === 401) {
      throw new Error("unauthorized");
    }
    const errorText = await response.text().catch(() => "");
    throw new Error(`Failed to send message: ${response.status} ${errorText}`);
  }

  yield* parseSSEStream(response);
}

/**
 * Fetch the persisted message history for a conversation via SSE replay.
 * Yields `message` frames, then a `done` frame.
 */
export async function* fetchHistory(
  conversationId: string
): AsyncGenerator<SSEEvent> {
  const response = await apiClient(`/api/chat/${conversationId}/stream`, {
    method: "GET",
  });

  if (!response.ok) {
    if (response.status === 401) {
      throw new Error("unauthorized");
    }
    throw new Error(`Failed to fetch history: ${response.status}`);
  }

  yield* parseSSEStream(response);
}

/**
 * Delete a conversation owned by the current user.
 * Returns 204 on success. Throws on error (401, 404, etc.).
 */
export async function deleteConversation(conversationId: string): Promise<void> {
  const response = await apiClient(`/api/conversations/${conversationId}`, {
    method: "DELETE",
  });

  if (!response.ok) {
    let detail = "";
    try {
      const errorBody = await response.json();
      detail = errorBody.detail || JSON.stringify(errorBody);
    } catch {
      detail = await response.text().catch(() => "");
    }

    if (response.status === 401) {
      throw new Error("unauthorized");
    }
    if (response.status === 404) {
      throw new Error(detail || "conversation not found");
    }
    throw new Error(`Failed to delete conversation: ${response.status} ${detail}`);
  }
}
