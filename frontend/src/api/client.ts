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

/** Build default headers for an authenticated request.
 *
 * When the body is FormData (file uploads), Content-Type is omitted so the
 * browser sets the multipart boundary. For JSON bodies, Content-Type is
 * application/json as usual.
 */
function authHeaders(init: FetchInit = {}): HeadersInit {
  const token = getToken();
  const headers: Record<string, string> = {
    ...(init.headers as Record<string, string>),
  };
  // Don't set Content-Type for FormData — browser sets multipart boundary.
  // Otherwise default to application/json unless caller provided one.
  if (!(init.body instanceof FormData) && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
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

export interface MessageDocument {
  filename: string;
  page_count?: number | null;
}

export interface Message {
  role: string;
  content: string;
  /** Data URL of the image attached to this message (vision, issue #9). */
  image?: string | null;
  /** PDF attached to this message (issue #10), metadata only on replay. */
  document?: MessageDocument | null;
}

/** One image attached to an outgoing chat message (issue #9). */
export interface ChatImageInput {
  data_url: string;
  filename?: string;
}

/** One PDF attached to an outgoing chat message (issue #10). */
export interface ChatDocumentInput {
  data_url: string;
  filename?: string;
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
  let hasData = false;
  let blankPending = false;

  const flushFrame = (): SSEEvent | null => {
    if (!currentData && !currentEvent) return null;
    // A pending blank line that turned out to be the frame boundary left
    // one provisional newline in the data; the frame's own text excludes it.
    const rawData =
      blankPending && currentData.endsWith("\n")
        ? currentData.slice(0, -1)
        : currentData;
    const data = tryParseJSON(rawData);
    const event = currentEvent;
    currentEvent = "";
    currentData = "";
    hasData = false;
    blankPending = false;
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
          // Empty line terminates an SSE frame — unless it is a blank line
          // inside a raw token delta. The backend sends token deltas as raw
          // text (`data: {delta}`), so a delta containing "\n\n" would
          // otherwise flush early and lose the rest. A real frame boundary
          // is followed by the next `event:` line (or end of stream). When
          // the chunk ends exactly at the blank line, the next line is not
          // known yet: hold the blank as pending and read more before
          // deciding — flushing here is what intermittently ate chunks
          // like "# Exemplos" at network-chunk boundaries.
          const nextLine = buffer.split("\n", 1)[0];
          const atFrameBoundary =
            currentEvent !== "token" ||
            nextLine.startsWith("event:") ||
            nextLine.startsWith(":") ||
            (nextLine !== "" && "event:".startsWith(nextLine));
          if (atFrameBoundary) {
            const frame = flushFrame();
            if (frame) yield frame;
          } else if (buffer === "" && !done) {
            currentData += "\n";
            hasData = true;
            blankPending = true;
            break;
          } else {
            currentData += "\n";
            hasData = true;
          }
        } else if (line.startsWith("event:")) {
          if (blankPending) {
            // The pending blank line was a real frame boundary after all.
            const frame = flushFrame();
            if (frame) yield frame;
          }
          currentEvent = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          blankPending = false;
          // Remove "data:" prefix and exactly one leading space if present (per SSE spec).
          // Do NOT use .trim() — it would strip intentional leading spaces in token deltas
          // (e.g. " do Brasil" -> "do Brasil"), breaking live stream spacing.
          let part = line.slice(5);
          if (part.startsWith(" ")) part = part.slice(1);
          // Track presence with hasData, not truthiness: a delta that
          // starts with a newline arrives as an empty first part, and
          // its continuation lines must still attach.
          currentData = hasData ? currentData + "\n" + part : part;
          hasData = true;
        } else if (line.startsWith(":")) {
          // SSE comment line (server heartbeat, issue #10): never part
          // of a frame. It only arrives between frames, so a pending
          // blank line was a real frame boundary — flush it, then
          // ignore the comment instead of letting it fall into the
          // raw-token continuation branch below and pollute a delta.
          if (blankPending) {
            const frame = flushFrame();
            if (frame) yield frame;
          }
        } else if (currentEvent === "token" && hasData) {
          blankPending = false;
          // Continuation line of a raw token delta: the delta itself
          // contained a newline, so this line arrived without a `data:`
          // prefix. Reattach it with its newline instead of dropping it —
          // dropping these lines is what collapsed lists/code blocks in
          // the live stream while the persisted text stayed correct.
          currentData += "\n" + line;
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
      } else if (line.startsWith(":")) {
        // SSE comment line (server heartbeat, issue #10): ignore.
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
  {
    signal,
    image,
    document,
  }: {
    signal?: AbortSignal;
    image?: ChatImageInput;
    document?: ChatDocumentInput;
  } = {}
): AsyncGenerator<SSEEvent> {
  const payload: Record<string, unknown> = { content };
  if (image) payload.image = image;
  if (document) payload.document = document;
  const response = await apiClient(`/api/chat/${conversationId}/message`, {
    method: "POST",
    body: jsonBody(payload),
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

export class HistoryFetchError extends Error {
  readonly status: number;
  constructor(status: number) {
    super(`Failed to fetch history: ${status}`);
    this.name = "HistoryFetchError";
    this.status = status;
  }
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
    throw new HistoryFetchError(response.status);
  }

  yield* parseSSEStream(response);
}

/**
 * Delete a conversation owned by the current user.
 * Returns 204 on success. Throws on error (401, 404, etc.).
 */
export interface AuditEventItem {
  id: string;
  event_name: string;
  status: string;
  tool_name: string | null;
  model: string | null;
  tokens_used: number | null;
  cost_cents: number | null;
  latency_ms: number | null;
  error_message: string | null;
  event_metadata: Record<string, unknown> | null;
  correlation_id: string;
  created_at: string;
}

/** Fetch the audit trail of a conversation owned by the current user. */
export async function fetchAudit(conversationId: string): Promise<AuditEventItem[]> {
  const res = await apiClient(`/api/conversations/${conversationId}/audit`);
  if (!res.ok) {
    throw new Error(`audit fetch failed: ${res.status}`);
  }
  return (await res.json()) as AuditEventItem[];
}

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

// ============================================================================
// File upload (M3-04)
// ============================================================================

export interface UploadResult {
  id: string;
  filename: string;
  contentType: string;
  sizeBytes: number;
  base64: string;
  previewUrl: string;
}

/** Maximum upload size: 10 MB. */
export const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;

/** Allowed upload MIME types. */
export const ALLOWED_UPLOAD_TYPES = new Set([
  "image/png",
  "image/jpeg",
  "image/jpg",
  "image/webp",
  "image/gif",
  "application/pdf",
]);

export function isAllowedFile(file: File): { ok: true } | { ok: false; reason: string } {
  if (file.size === 0) return { ok: false, reason: "Arquivo vazio." };
  if (file.size > MAX_UPLOAD_BYTES) {
    return {
      ok: false,
      reason: `Arquivo muito grande (${Math.round(file.size / 1024 / 1024)} MB). Limite: 10 MB.`,
    };
  }
  if (!ALLOWED_UPLOAD_TYPES.has(file.type)) {
    return { ok: false, reason: "Tipo de arquivo não suportado. Use imagem (PNG/JPG/WEBP/GIF) ou PDF." };
  }
  return { ok: true };
}

/** Read a File as a base64 data URL. */
function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as string);
    reader.onerror = () => reject(new Error("Falha ao ler o arquivo."));
    reader.readAsDataURL(file);
  });
}

/**
 * Upload a file: validate, convert to base64, and POST to the backend.
 * Returns the upload result including the base64 payload ready to attach to
 * a chat message. If the backend endpoint is not yet available, degrades to a
 * client-side result so the frontend can still attach and preview the file.
 *
 * ``signal`` allows the caller to abort an in-flight upload (e.g. user
 * cancels or navigates away). A 30s default timeout prevents a hanging
 * upload from wedging the composer.
 *
 * Uses ``apiClient`` (not raw ``fetch``) so 401 responses clear the token and
 * dispatch ``auth:unauthorized`` like every other authenticated request.
 *
 * The returned ``previewUrl`` (blob URL) is NOT revoked here — the caller
 * owns it and may still need it for preview after upload settles. Revoke it
 * when the uploaded file is removed or the component unmounts.
 */
export async function uploadFile(
  file: File,
  {
    onProgress,
    signal,
  }: { onProgress?: (percent: number) => void; signal?: AbortSignal } = {}
): Promise<UploadResult> {
  const validation = isAllowedFile(file);
  if (!validation.ok) {
    throw new Error(validation.reason);
  }

  const base64 = await fileToBase64(file);
  const previewUrl = URL.createObjectURL(file);
  onProgress?.(50);

  const formData = new FormData();
  formData.append("file", file);
  formData.append("base64", base64);

  // 30s default timeout; combine with caller-provided signal if any.
  const controller =
    signal || typeof AbortController !== "undefined"
      ? new AbortController()
      : undefined;
  const timeoutId =
    controller && !signal
      ? setTimeout(() => controller.abort(), 30_000)
      : undefined;

  const combinedSignal =
    signal && controller
      ? // Combine both signals: abort if either fires.
        ((() => {
          const ac = new AbortController();
          const abort = () => ac.abort();
          signal.addEventListener("abort", abort, { once: true });
          controller.signal.addEventListener("abort", abort, { once: true });
          return ac;
        })())
      : signal || controller?.signal;

  try {
    const response = await apiClient("/api/upload", {
      method: "POST",
      headers: {}, // apiClient sets Authorization; Content-Type omitted for FormData
      body: formData,
      signal: combinedSignal as AbortSignal | undefined,
    });

    if (!response.ok) {
      // apiClient clears token + dispatches auth:unauthorized on 401.
      if (response.status === 401) {
        throw new Error("unauthorized");
      }
      const errorBody = await response.json().catch(() => null) as
        | { detail?: string }
        | null;
      throw new Error(
        errorBody?.detail
          ? `Upload falhou: ${errorBody.detail}`
          : `Upload falhou: ${response.status}`
      );
    }

    const data = (await response.json()) as Partial<UploadResult>;
    onProgress?.(100);
    return {
      id: data.id || crypto.randomUUID(),
      filename: data.filename || file.name,
      contentType: data.contentType || file.type,
      sizeBytes: data.sizeBytes ?? file.size,
      base64: data.base64 ?? base64,
      previewUrl: data.previewUrl || previewUrl,
    };
  } finally {
    if (timeoutId) clearTimeout(timeoutId);
    // NOTE: previewUrl is intentionally NOT revoked here — the caller owns it
    // and may still need it for preview. Revoke when the file is removed or
    // the component unmounts.
  }
}

