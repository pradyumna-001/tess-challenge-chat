/**
 * Unit tests for the API client (`src/api/client.ts`).
 *
 * Covers: token storage (sessionStorage), jsonBody serialization,
 * apiClient 401 handling, createConversation, streamChat and fetchHistory
 * with a mocked `fetch`. All external calls are mocked — no network, no
 * real credentials.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import {
  getToken,
  setToken,
  clearToken,
  jsonBody,
  apiClient,
  uploadFile,
  createConversation,
  streamChat,
  fetchHistory,
  type SSEEvent,
} from "../../src/api/client";

const TOKEN_KEY = "trilha_token";

function mockFetch(response: Response) {
  const fn = vi.fn(() => Promise.resolve(response));
  vi.stubGlobal("fetch", fn);
  return fn;
}

beforeEach(() => {
  // Start each test with a clean token and no global stubs leaked.
  sessionStorage.removeItem(TOKEN_KEY);
  vi.unstubAllGlobals();

  // jsdom does not implement URL.createObjectURL; stub it for uploadFile tests.
  ;(URL as any).createObjectURL = vi.fn(() => "blob:mock-url");
  ;(URL as any).revokeObjectURL = vi.fn();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("token storage", () => {
  it("setToken then getToken round-trips", () => {
    setToken("abc123");
    expect(getToken()).toBe("abc123");
    expect(sessionStorage.getItem(TOKEN_KEY)).toBe("abc123");
  });

  it("clearToken removes the token", () => {
    setToken("abc123");
    clearToken();
    expect(getToken()).toBeNull();
    expect(sessionStorage.getItem(TOKEN_KEY)).toBeNull();
  });

  it("getToken returns null when no token is stored", () => {
    expect(getToken()).toBeNull();
  });
});

describe("jsonBody", () => {
  it("serializes an object to a JSON string", () => {
    expect(jsonBody({ email: "a@b.com", password: "x" })).toBe(
      '{"email":"a@b.com","password":"x"}'
    );
  });
});

describe("apiClient", () => {
  it("sends Authorization header when a token is stored", async () => {
    setToken("tok-123");
    const fetchMock = mockFetch(
      new Response(JSON.stringify({ ok: true }), { status: 200 })
    );

    await apiClient("/api/conversations", { method: "GET" });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const init = fetchMock.mock.calls[0][1] as RequestInit;
    expect(init.headers).toMatchObject({
      Authorization: "Bearer tok-123",
      "Content-Type": "application/json",
    });
  });

  it("clears token and dispatches auth:unauthorized on 401", async () => {
    setToken("tok-123");
    const dispatchSpy = vi.spyOn(window, "dispatchEvent");
    const fetchMock = mockFetch(new Response(null, { status: 401 }));

    const res = await apiClient("/api/conversations", { method: "GET" });

    expect(res.status).toBe(401);
    expect(getToken()).toBeNull();
    expect(dispatchSpy).toHaveBeenCalledWith(
      expect.objectContaining({ type: "auth:unauthorized" })
    );
    dispatchSpy.mockRestore();
  });

  it("clears token without dispatching auth:unauthorized when disabled", async () => {
    setToken("tok-123");
    const dispatchSpy = vi.spyOn(window, "dispatchEvent");
    mockFetch(new Response(null, { status: 401 }));

    const res = await apiClient("/api/auth/login", {
      method: "POST",
      dispatchUnauthorizedEvent: false,
    });

    expect(res.status).toBe(401);
    expect(getToken()).toBeNull();
    expect(dispatchSpy).not.toHaveBeenCalledWith(
      expect.objectContaining({ type: "auth:unauthorized" })
    );
    dispatchSpy.mockRestore();
  });

  it("does not clear token on non-401 errors", async () => {
    setToken("tok-123");
    const dispatchSpy = vi.spyOn(window, "dispatchEvent");
    const fetchMock = mockFetch(new Response(null, { status: 500 }));

    const res = await apiClient("/api/conversations", { method: "GET" });

    expect(res.status).toBe(500);
    expect(getToken()).toBe("tok-123");
    expect(dispatchSpy).not.toHaveBeenCalled();
    dispatchSpy.mockRestore();
  });
});

describe("createConversation", () => {
  it("returns the created conversation on 201", async () => {
    const body = { id: "conv-1", title: "Nova conversa", created_at: "2026-12-15T09:00:00Z" };
    mockFetch(
      new Response(JSON.stringify(body), {
        status: 201,
        headers: { "content-type": "application/json" },
      })
    );

    const created = await createConversation("Nova conversa");

    expect(created).toMatchObject({ id: "conv-1", title: "Nova conversa" });
  });

  it("throws 'unauthorized' on 401", async () => {
    mockFetch(new Response(null, { status: 401 }));

    await expect(createConversation()).rejects.toThrow("unauthorized");
  });
});

describe("streamChat", () => {
  function sseResponse(frames: string[]) {
    const encoder = new TextEncoder();
    const body = frames.join("");
    return new Response(
      new ReadableStream({
        start(controller) {
          controller.enqueue(encoder.encode(body));
          controller.close();
        },
      }),
      { status: 200, headers: { "content-type": "text/event-stream" } }
    );
  }

  it("yields token and done frames from an SSE stream", async () => {
    const frames =
      'event: token\ndata: "Olá"\n\n' +
      'event: token\ndata: "mundo"\n\n' +
      "event: done\ndata: {\"latency_ms\": 120}\n\n";
    mockFetch(sseResponse([frames]));

    const events: SSEEvent[] = [];
    for await (const event of streamChat("conv-1", "oi")) {
      events.push(event);
    }

    expect(events.map((e) => e.type)).toEqual(["token", "token", "done"]);
    expect(events[0].data).toBe("Olá");
    expect(events[1].data).toBe("mundo");
    expect((events[2].data as { latency_ms: number }).latency_ms).toBe(120);
  });

  it("sends image and document payloads when provided", async () => {
    const fetchMock = mockFetch(
      sseResponse(["event: done\ndata: {\"latency_ms\": 1}\n\n"])
    );

    for await (const _event of streamChat("conv-1", "oi", {
      image: { data_url: "data:image/png;base64,AAA", filename: "foto.png" },
      document: {
        data_url: "data:application/pdf;base64,BBB",
        filename: "contrato.pdf",
      },
    })) {
      // drain
    }

    const call = fetchMock.mock.calls[0];
    const body = JSON.parse(String(call[1]?.body));
    expect(body).toEqual({
      content: "oi",
      image: { data_url: "data:image/png;base64,AAA", filename: "foto.png" },
      document: {
        data_url: "data:application/pdf;base64,BBB",
        filename: "contrato.pdf",
      },
    });
  });

  it("ignores SSE heartbeat comments between frames (issue #10)", async () => {
    const frames =
      ": keepalive\n\n" +
      'event: token\ndata: "Olá"\n\n' +
      ": keepalive\n\n" +
      ": keepalive\n\n" +
      'event: token\ndata: "mundo"\n\n' +
      ": keepalive\n\n" +
      "event: done\ndata: {\"latency_ms\": 900}\n\n";
    mockFetch(sseResponse([frames]));

    const events: SSEEvent[] = [];
    for await (const event of streamChat("conv-1", "oi")) {
      events.push(event);
    }

    expect(events.map((e) => e.type)).toEqual(["token", "token", "done"]);
    expect(events[0].data).toBe("Olá");
    expect(events[1].data).toBe("mundo");
  });

  it("heartbeat after a token delta with a blank line does not pollute it", async () => {
    // Token deltas are JSON strings (issue #65): the "\n\n" inside the
    // delta is escaped on the wire, and the heartbeat comment after the
    // frame must not pollute the delta text.
    const frames =
      'event: token\ndata: "linha1\\n\\nlinha2"\n\n' +
      ": keepalive\n\n" +
      "event: done\ndata: {\"latency_ms\": 5}\n\n";
    mockFetch(sseResponse([frames]));

    const events: SSEEvent[] = [];
    for await (const event of streamChat("conv-1", "oi")) {
      events.push(event);
    }

    expect(events.map((e) => e.type)).toEqual(["token", "done"]);
    expect(events[0].data).toBe("linha1\n\nlinha2");
  });

  it("yields an error frame when the stream contains one", async () => {
    const frames = "event: error\ndata: {\"message\": \"timeout\"}\n\n";
    mockFetch(sseResponse([frames]));

    const events: SSEEvent[] = [];
    for await (const event of streamChat("conv-1", "oi")) {
      events.push(event);
    }

    expect(events.map((e) => e.type)).toEqual(["error"]);
    expect((events[0].data as { message: string }).message).toBe("timeout");
  });

  it("reassembles SSE frames split across multiple chunks", async () => {
    const fullFrames =
      'event: token\ndata: "Hello world"\n\n' +
      "event: done\ndata: {\"latency_ms\": 50}\n\n";

    // Feed the stream in tiny pieces to exercise the buffer across reader.read() calls.
    // [\s\S]{1,3} matches newlines too (unlike .{1,3}), so frame terminators survive.
    const chunks = fullFrames.match(/[\s\S]{1,3}/g) ?? [fullFrames];
    const encoder = new TextEncoder();
    mockFetch(
      new Response(
        new ReadableStream({
          start(controller) {
            for (const chunk of chunks) {
              controller.enqueue(encoder.encode(chunk));
            }
            controller.close();
          },
        }),
        { status: 200, headers: { "content-type": "text/event-stream" } }
      )
    );

    const events: SSEEvent[] = [];
    for await (const event of streamChat("conv-1", "oi")) {
      events.push(event);
    }

    expect(events.map((e) => e.type)).toEqual(["token", "done"]);
    expect(events[0].data).toBe("Hello world");
    expect((events[1].data as { latency_ms: number }).latency_ms).toBe(50);
  });

  it("preserves leading spaces in token deltas (regression for M2-12)", async () => {
    // Backend sends tokens with leading spaces to preserve word boundaries.
    // The parser must NOT trim them away (SSE spec: optional single space after "data:").
    const frames =
      'event: token\ndata: "A capital"\n\n' +
      'event: token\ndata: " do Brasil"\n\n' +
      'event: token\ndata: " é"\n\n' +
      'event: token\ndata: " Brasília"\n\n' +
      'event: done\ndata: {"latency_ms": 120}\n\n';
    mockFetch(sseResponse([frames]));

    const events: SSEEvent[] = [];
    for await (const event of streamChat("conv-1", "oi")) {
      events.push(event);
    }

    expect(events.map((e) => e.type)).toEqual(["token", "token", "token", "token", "done"]);
    // Leading spaces preserved: "A capital" + " do Brasil" + " é" + " Brasília"
    expect(events[0].data).toBe("A capital");
    expect(events[1].data).toBe(" do Brasil");
    expect(events[2].data).toBe(" é");
    expect(events[3].data).toBe(" Brasília");
    // Concatenated result should have correct spacing
    const concatenated = events.slice(0, 4).map((e) => e.data as string).join("");
    expect(concatenated).toBe("A capital do Brasil é Brasília");
  });

  it("handles token deltas without leading space after 'data:' (SSE spec allows both)", async () => {
    // SSE spec: "data:<value>" and "data: <value>" are both valid.
    // Our parser should handle both — removing exactly one leading space if present.
    const frames =
      'event: token\ndata: "Hello"\n\n' +      // no space after colon
      'event: token\ndata: "world"\n\n' +     // with space after colon
      'event: done\ndata: {"latency_ms": 50}\n\n';
    mockFetch(sseResponse([frames]));

    const events: SSEEvent[] = [];
    for await (const event of streamChat("conv-1", "oi")) {
      events.push(event);
    }

    expect(events.map((e) => e.type)).toEqual(["token", "token", "done"]);
    expect(events[0].data).toBe("Hello");
    expect(events[1].data).toBe("world");
  });

  it("preserves leading spaces in token deltas (regression for M2-12)", async () => {
    // Backend sends tokens with leading spaces to preserve word boundaries.
    // The parser must NOT trim them away (SSE spec: optional single space after "data:").
    const frames =
      'event: token\ndata: "A capital"\n\n' +
      'event: token\ndata: " do Brasil"\n\n' +
      'event: token\ndata: " é"\n\n' +
      'event: token\ndata: " Brasília"\n\n' +
      "event: done\ndata: {\"latency_ms\": 120}\n\n";
    mockFetch(sseResponse([frames]));

    const events: SSEEvent[] = [];
    for await (const event of streamChat("conv-1", "oi")) {
      events.push(event);
    }

    expect(events.map((e) => e.type)).toEqual(["token", "token", "token", "token", "done"]);
    // Leading spaces preserved: "A capital" + " do Brasil" + " é" + " Brasília"
    expect(events[0].data).toBe("A capital");
    expect(events[1].data).toBe(" do Brasil");
    expect(events[2].data).toBe(" é");
    expect(events[3].data).toBe(" Brasília");
    // Concatenated result should have correct spacing
    const concatenated = events.slice(0, 4).map((e) => e.data as string).join("");
    expect(concatenated).toBe("A capital do Brasil é Brasília");
  });

  it("handles token deltas without leading space after 'data:' (SSE spec allows both)", async () => {
    // SSE spec: "data:<value>" and "data: <value>" are both valid.
    // Our parser should handle both — removing exactly one leading space if present.
    const frames =
      'event: token\ndata: "Hello"\n\n' +      // no space after colon
      'event: token\ndata: "world"\n\n' +     // with space after colon
      'event: done\ndata: {"latency_ms": 50}\n\n';
    mockFetch(sseResponse([frames]));

    const events: SSEEvent[] = [];
    for await (const event of streamChat("conv-1", "oi")) {
      events.push(event);
    }

    expect(events.map((e) => e.type)).toEqual(["token", "token", "done"]);
    expect(events[0].data).toBe("Hello");
    expect(events[1].data).toBe("world");
  });

  it("throws 'unauthorized' on 401", async () => {
    mockFetch(new Response(null, { status: 401 }));

    const gen = streamChat("conv-1", "oi");
    await expect(gen.next()).rejects.toThrow("unauthorized");
  });
});

describe("uploadFile", () => {
  function imageFile(): File {
    return new File(["fake-image-bytes"], "imagem.png", { type: "image/png" });
  }

  function oversizedFile(): File {
    return new File(["x".repeat(11 * 1024 * 1024)], "big.png", {
      type: "image/png",
    });
  }

  function textFile(): File {
    return new File(["fake-text"], "notas.txt", { type: "text/plain" });
  }

  it("uploads a valid image and returns UploadResult", async () => {
    setToken("tok-123");
    const fetchMock = mockFetch(
      new Response(
        JSON.stringify({
          id: "upload-1",
          filename: "imagem.png",
          contentType: "image/png",
          sizeBytes: 100,
        }),
        { status: 200, headers: { "content-type": "application/json" } }
      )
    );

    const result = await uploadFile(imageFile());

    expect(result).toMatchObject({
      filename: "imagem.png",
      contentType: "image/png",
      sizeBytes: 100,
    });
    expect(result.base64).toMatch(/^data:image\/png;base64,/);
    expect(result.previewUrl).toMatch(/^blob:/);
    // Authorization header forwarded via apiClient
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const init = fetchMock.mock.calls[0][1] as RequestInit;
    expect(init.headers).toMatchObject({ Authorization: "Bearer tok-123" });
    expect(init.method).toBe("POST");
    expect(init.body).toBeInstanceOf(FormData);
  });

  it("does not fake a successful upload on 404", async () => {
    const fetchMock = mockFetch(new Response(null, { status: 404 }));

    await expect(uploadFile(imageFile())).rejects.toThrow("Upload falhou: 404");
  });

  it("throws on non-404, non-401 error status", async () => {
    mockFetch(new Response(null, { status: 500 }));

    await expect(uploadFile(imageFile())).rejects.toThrow(
      "Upload falhou: 500"
    );
  });

  it("clears token and dispatches auth:unauthorized on 401", async () => {
    setToken("tok-123");
    const dispatchSpy = vi.spyOn(window, "dispatchEvent");
    mockFetch(new Response(null, { status: 401 }));

    await expect(uploadFile(imageFile())).rejects.toThrow("unauthorized");
    expect(getToken()).toBeNull();
    expect(dispatchSpy).toHaveBeenCalledWith(
      expect.objectContaining({ type: "auth:unauthorized" })
    );
    dispatchSpy.mockRestore();
  });

  it("rejects oversized file without calling fetch", async () => {
    const fetchMock = mockFetch(new Response(null, { status: 200 }));

    await expect(uploadFile(oversizedFile())).rejects.toThrow(
      /Arquivo muito grande/
    );
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("rejects unsupported file type without calling fetch", async () => {
    const fetchMock = mockFetch(new Response(null, { status: 200 }));

    await expect(uploadFile(textFile())).rejects.toThrow(
      /não suportado/
    );
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("accepts an AbortSignal and aborts on signal", async () => {
    const controller = new AbortController();
    controller.abort();

    await expect(
      uploadFile(imageFile(), { signal: controller.signal })
    ).rejects.toThrow();
  });
});

describe("fetchHistory", () => {
  it("yields message frames then done from an SSE stream", async () => {
    const frames =
      'event: message\ndata: {"role":"user","content":"oi"}\n\n' +
      'event: message\ndata: {"role":"assistant","content":"Olá"}\n\n' +
      "event: done\ndata: {}\n\n";
    const encoder = new TextEncoder();
    mockFetch(
      new Response(
        new ReadableStream({
          start(controller) {
            controller.enqueue(encoder.encode(frames));
            controller.close();
          },
        }),
        { status: 200, headers: { "content-type": "text/event-stream" } }
      )
    );

    const events: SSEEvent[] = [];
    for await (const event of fetchHistory("conv-1")) {
      events.push(event);
    }

    expect(events.map((e) => e.type)).toEqual(["message", "message", "done"]);
    expect((events[0].data as { role: string }).role).toBe("user");
    expect((events[1].data as { role: string }).role).toBe("assistant");
  });
});
