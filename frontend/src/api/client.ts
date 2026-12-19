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
  /** Persisted message id (present on history replay). */
  id?: string;
  role: string;
  content: string;
  /** Data URL of the image attached to this message (vision, issue #9). */
  image?: string | null;
  /** PDF attached to this message (issue #10), metadata only on replay. */
  document?: MessageDocument | null;
  /** True when this reply was persisted from a cancelled generation (#65). */
  interrupted?: boolean;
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

  const flushFrame = (): SSEEvent | null => {
    if (!currentData && !currentEvent) return null;
    const rawData = currentData;
    const data = tryParseJSON(rawData);
    const event = currentEvent;
    currentEvent = "";
    currentData = "";
    hasData = false;
    // Token payloads are JSON strings (backend json.dumps, issue #65):
    // a parsed non-string means the payload was not a token delta, so
    // fall back to the raw text instead of leaking a number/boolean
    // into the rendered stream.
    if (event === "token")
      return { type: "token", data: typeof data === "string" ? data : rawData };
    if (event === "done") return { type: "done", data: data as { latency_ms: number } };
    if (event === "error") return { type: "error", data: data as { message: string } };
    if (event === "message") return { type: "message", data: data as Message };
    return { type: "unknown", event, data };
  };

  const processLine = (line: string): SSEEvent | null => {
    if (line === "") {
      // Blank line terminates a frame. Token deltas are JSON-encoded
      // on a single data line (issue #65), so a blank line can never
      // be delta content — no boundary heuristics needed.
      return flushFrame();
    }
    if (line.startsWith(":")) {
      // SSE comment line (server heartbeat, issue #10): ignore.
      return null;
    }
    if (line.startsWith("event:")) {
      currentEvent = line.slice(6).trim();
      return null;
    }
    if (line.startsWith("data:")) {
      // Remove "data:" prefix and exactly one leading space if present
      // (per SSE spec). JSON payloads carry their own escaping, so
      // leading spaces inside deltas survive inside the JSON string.
      let part = line.slice(5);
      if (part.startsWith(" ")) part = part.slice(1);
      currentData = hasData ? currentData + "\n" + part : part;
      hasData = true;
    }
    // Ignore id:, retry:, and other unknown fields.
    return null;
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
        const frame = processLine(line);
        if (frame) yield frame;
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
      const frame = processLine(line);
      if (frame) yield frame;
    }

    // Process a final line that arrived without its newline, then
    // yield any trailing frame without a terminating blank line.
    if (buffer) {
      const frame = processLine(buffer);
      if (frame) yield frame;
      buffer = "";
    }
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
    regenerate,
  }: {
    signal?: AbortSignal;
    image?: ChatImageInput;
    document?: ChatDocumentInput;
    /** Regenerate the reply to the persisted (edited) last user message (#65). */
    regenerate?: boolean;
  } = {}
): AsyncGenerator<SSEEvent> {
  const payload: Record<string, unknown> = { content };
  if (image) payload.image = image;
  if (document) payload.document = document;
  if (regenerate) payload.regenerate = true;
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
 * Signal the backend to stop the active generation (issue #65).
 * Resolves true when a generation was active and got the signal.
 * The caller still aborts its SSE fetch afterwards; the backend
 * finalizes the turn as a cancellation either way.
 */
export async function cancelGeneration(
  conversationId: string
): Promise<boolean> {
  const response = await apiClient(`/api/chat/${conversationId}/cancel`, {
    method: "POST",
    body: jsonBody({}),
  });
  if (!response.ok) {
    throw new Error(`Failed to cancel generation: ${response.status}`);
  }
  const data = (await response.json()) as { cancelled?: boolean };
  return Boolean(data.cancelled);
}

/**
 * Replace the last user message text (issue #65). The replaced
 * assistant reply is superseded server-side; call streamChat with
 * regenerate: true afterwards to produce the new reply.
 */
export async function editLastMessage(
  conversationId: string,
  content: string
): Promise<{ edited: boolean; message_id: string }> {
  const response = await apiClient(`/api/chat/${conversationId}/edit-last`, {
    method: "POST",
    body: jsonBody({ content }),
  });
  if (!response.ok) {
    let detail = "";
    try {
      const errorBody = await response.json();
      detail = errorBody.detail || "";
    } catch {
      detail = "";
    }
    throw new Error(detail || `Failed to edit message: ${response.status}`);
  }
  return (await response.json()) as { edited: boolean; message_id: string };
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
  error_code: string | null;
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

// ============================================================================
// Sharing + credits (issues #11/#23)
// ============================================================================

export interface ShareCreated {
  id: string;
  token: string;
  share_path: string;
  conversation_id: string;
  expires_at: string | null;
  created_at: string;
}

export interface ShareItem {
  id: string;
  conversation_id: string;
  created_at: string;
  expires_at: string | null;
  is_revoked: boolean;
  revoked_at: string | null;
}

export interface SharedMessage {
  id: string;
  role: string;
  content: string;
  image: string | null;
  document: { filename: string; page_count: number | null } | null;
  interrupted: boolean;
}

export interface SharedConversation {
  title: string | null;
  messages: SharedMessage[];
  shared_at: string;
}

/** Error carrying the HTTP status so the share view can tell 404/410 apart. */
export class ShareFetchError extends Error {
  status: number;
  detail: string;
  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
    this.detail = detail;
  }
}

/**
 * Fetch a shared conversation anonymously. Uses plain fetch (not
 * apiClient): a visitor has no token, and a 401-style redirect to
 * /login must never hijack the public share page.
 */
export async function fetchShare(token: string): Promise<SharedConversation> {
  const res = await fetch(`/api/share/${encodeURIComponent(token)}`);
  if (!res.ok) {
    let detail = `share fetch failed: ${res.status}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = String(body.detail);
    } catch {
      // keep the generic detail
    }
    throw new ShareFetchError(res.status, detail);
  }
  return (await res.json()) as SharedConversation;
}

export async function createShare(
  conversationId: string,
  expiresInDays?: number,
): Promise<ShareCreated> {
  const res = await apiClient("/api/shares", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: jsonBody({
      conversation_id: conversationId,
      ...(expiresInDays ? { expires_in_days: expiresInDays } : {}),
    }),
  });
  if (!res.ok) {
    throw new Error(`share create failed: ${res.status}`);
  }
  return (await res.json()) as ShareCreated;
}

export async function listShares(conversationId: string): Promise<ShareItem[]> {
  const res = await apiClient(
    `/api/shares?conversation_id=${encodeURIComponent(conversationId)}`,
  );
  if (!res.ok) {
    throw new Error(`share list failed: ${res.status}`);
  }
  return (await res.json()) as ShareItem[];
}

export async function revokeShare(shareId: string): Promise<ShareItem> {
  const res = await apiClient(`/api/shares/${shareId}/revoke`, {
    method: "POST",
  });
  if (!res.ok) {
    throw new Error(`share revoke failed: ${res.status}`);
  }
  return (await res.json()) as ShareItem;
}

export interface CreditBalance {
  available_cents: number;
  spent_cents: number;
  cap_cents: number;
  currency: string;
  cap_reached: boolean;
}

export async function fetchCredits(): Promise<CreditBalance> {
  const res = await apiClient("/api/credits");
  if (!res.ok) {
    throw new Error(`credits fetch failed: ${res.status}`);
  }
  return (await res.json()) as CreditBalance;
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

