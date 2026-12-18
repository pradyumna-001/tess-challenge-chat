/**
 * Unit tests for the `useChat` hook (`src/hooks/useChat.ts`).
 *
 * `streamChat` is mocked so no real SSE/network call is made. We verify:
 * - streaming tokens accumulate into the assistant message
 * - `done` stops streaming
 * - `error` sets the error state and stops streaming
 * - `sendMessage` aborts an in-flight stream and starts a new one (issue #40)
 * - the in-flight stream is aborted on unmount / navigation away (issue #40)
 * - a deliberate abort is silent: no error state, `isStreaming` resets
 * - `clearError` clears the error
 */

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { renderHook, act, waitFor } from "@testing-library/react";
import { useChat } from "../../src/hooks/useChat";
import { streamChat, type SSEEvent } from "../../src/api/client";

vi.mock("../../src/api/client", () => ({
  streamChat: vi.fn(),
}));

beforeEach(() => {
  vi.mocked(streamChat).mockReset();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

async function renderUseChat(
  streamImpl: (signal: AbortSignal) => AsyncGenerator<SSEEvent>
) {
  vi.mocked(streamChat).mockImplementation((_cid, _content, { signal }) =>
    streamImpl(signal!)
  );
  const wrapper = renderHook(() => useChat({ conversationId: "conv-1" }));
  return wrapper;
}

/** A slow stream that aborts when `signal` is aborted. */
function makeAbortableStream(
  events: SSEEvent[],
  delayMs = 30
): (signal: AbortSignal) => AsyncGenerator<SSEEvent> {
  return (signal) =>
    (async function* () {
      for (const event of events) {
        await new Promise<void>((resolve, reject) => {
          const timer = setTimeout(resolve, delayMs);
          const onAbort = () => {
            clearTimeout(timer);
            reject(new DOMException("Aborted", "AbortError"));
          };
          signal.addEventListener("abort", onAbort, { once: true });
          if (signal.aborted) {
            signal.removeEventListener("abort", onAbort);
            reject(new DOMException("Aborted", "AbortError"));
          }
        });
        if (signal.aborted) return;
        yield event;
      }
    })();
}

describe("useChat", () => {
  it("accumulates streaming tokens into the assistant message", async () => {
    const { result } = await renderUseChat(
      makeAbortableStream(
        [
          { type: "token", data: "Hello" },
          { type: "token", data: " world" },
          { type: "done", data: { latency_ms: 100 } },
        ],
        10
      )
    );

    await act(async () => {
      result.current.sendMessage("hello");
    });

    await waitFor(() => expect(result.current.isStreaming).toBe(false));

    expect(result.current.messages).toEqual([
      { role: "user", content: "hello" },
      { role: "assistant", content: "Hello world" },
    ]);
    expect(result.current.error).toBeNull();
  });

  it("creates a new assistant message when the last message is not assistant", async () => {
    // Hydrate with a user message first (simulating history replay).
    const { result } = await renderUseChat(
      makeAbortableStream(
        [
          { type: "token", data: "Hi" },
          { type: "done", data: { latency_ms: 50 } },
        ],
        10
      )
    );

    act(() => {
      result.current.setMessages([{ role: "user", content: "hey" }]);
    });

    await act(async () => {
      result.current.sendMessage("how are you?");
    });

    await waitFor(() => expect(result.current.isStreaming).toBe(false));

    expect(result.current.messages).toEqual([
      { role: "user", content: "hey" },
      { role: "user", content: "how are you?" },
      { role: "assistant", content: "Hi" },
    ]);
  });

  it("passes the image through and shows it on the optimistic user message", async () => {
    let capturedImage: unknown;
    vi.mocked(streamChat).mockImplementation(async function* (
      _cid,
      _content,
      options
    ) {
      capturedImage = options?.image;
      yield { type: "token", data: "Vejo uma foto." };
      yield { type: "done", data: { latency_ms: 10 } };
    });
    const { result } = renderHook(() => useChat({ conversationId: "conv-1" }));

    await act(async () => {
      result.current.sendMessage("o que é isso?", {
        data_url: "data:image/png;base64,AAA",
        filename: "foto.png",
      });
    });

    await waitFor(() => expect(result.current.isStreaming).toBe(false));
    expect(capturedImage).toEqual({
      data_url: "data:image/png;base64,AAA",
      filename: "foto.png",
    });
    expect(result.current.messages[0]).toEqual({
      role: "user",
      content: "o que é isso?",
      image: "data:image/png;base64,AAA",
    });
  });

  it("passes the PDF through and shows it on the optimistic user message", async () => {
    let capturedDocument: unknown;
    vi.mocked(streamChat).mockImplementation(async function* (
      _cid,
      _content,
      options
    ) {
      capturedDocument = options?.document;
      yield { type: "token", data: "Segundo o PDF (p. 3)." };
      yield { type: "done", data: { latency_ms: 10 } };
    });
    const { result } = renderHook(() => useChat({ conversationId: "conv-1" }));

    await act(async () => {
      result.current.sendMessage("qual é o código?", undefined, {
        data_url: "data:application/pdf;base64,AAA",
        filename: "contrato.pdf",
      });
    });

    await waitFor(() => expect(result.current.isStreaming).toBe(false));
    expect(capturedDocument).toEqual({
      data_url: "data:application/pdf;base64,AAA",
      filename: "contrato.pdf",
    });
    expect(result.current.messages[0]).toEqual({
      role: "user",
      content: "qual é o código?",
      document: { filename: "contrato.pdf" },
    });
  });

  it("sets error and stops streaming on error event", async () => {
    const { result } = await renderUseChat(
      makeAbortableStream(
        [{ type: "error", data: { message: "timeout" } }],
        10
      )
    );

    await act(async () => {
      result.current.sendMessage("hello");
    });

    await waitFor(() => expect(result.current.isStreaming).toBe(false));

    expect(result.current.error).toBe("timeout");
    // user message was added optimistically, no assistant message
    expect(result.current.messages).toEqual([
      { role: "user", content: "hello" },
    ]);
  });

  it("aborts the in-flight stream and starts a new one on sendMessage while streaming", async () => {
    let abortCount = 0;
    let startCount = 0;

    const { result } = await renderUseChat((signal) => {
      startCount++;
      return (async function* () {
        try {
          yield { type: "token", data: "partial" };
          await new Promise<void>((resolve, reject) => {
            const onAbort = () => {
              abortCount++;
              reject(new DOMException("Aborted", "AbortError"));
            };
            signal.addEventListener("abort", onAbort, { once: true });
          });
          yield { type: "done", data: { latency_ms: 1 } };
        } catch {
          return;
        }
      })();
    });

    await act(async () => {
      result.current.sendMessage("hello");
    });
    expect(result.current.isStreaming).toBe(true);

    // Second send while streaming must abort the first and start a new stream.
    act(() => {
      result.current.sendMessage("again");
    });

    expect(abortCount).toBe(1);
    expect(startCount).toBe(2);
    expect(result.current.isStreaming).toBe(true);
  });

  it("aborts the in-flight stream on unmount", async () => {
    let aborted = false;
    const { result, unmount } = await renderUseChat((signal) =>
      makeAbortableStream(
        [{ type: "token", data: "slow" }],
        5000
      )(signal)
    );

    await act(async () => {
      result.current.sendMessage("hello");
    });
    expect(result.current.isStreaming).toBe(true);

    // Capture the abort signal state before unmount
    const signal = vi.mocked(streamChat).mock.calls[0][2]?.signal as AbortSignal;
    expect(signal).toBeDefined();
    expect(signal.aborted).toBe(false);

    unmount();

    // After unmount, the abort signal should be triggered
    expect(signal.aborted).toBe(true);
  });

  it("a deliberate abort is silent: no error state, isStreaming resets", async () => {
    // First stream aborted by a second sendMessage; the second completes normally.
    let streamIndex = 0;
    const { result } = await renderUseChat((signal) => {
      streamIndex++;
      if (streamIndex === 1) {
        return makeAbortableStream([{ type: "token", data: "old" }], 5000)(signal);
      }
      return makeAbortableStream(
        [
          { type: "token", data: "new" },
          { type: "done", data: { latency_ms: 10 } },
        ],
        20
      )(signal);
    });

    await act(async () => {
      result.current.sendMessage("first");
    });
    expect(result.current.isStreaming).toBe(true);

    await act(async () => {
      result.current.sendMessage("second");
    });

    // The deliberate abort must not set an error.
    expect(result.current.error).toBeNull();
    expect(result.current.isStreaming).toBe(true);

    await waitFor(() => expect(result.current.isStreaming).toBe(false));

    expect(result.current.error).toBeNull();
    expect(result.current.isStreaming).toBe(false);
    const contents = result.current.messages.map((m) => m.content);
    expect(contents.join("")).toContain("new");
  });

  it("clearError clears the error state", async () => {
    const { result } = await renderUseChat(
      makeAbortableStream(
        [{ type: "error", data: { message: "timeout" } }],
        10
      )
    );

    await act(async () => {
      result.current.sendMessage("hello");
    });

    await waitFor(() => expect(result.current.isStreaming).toBe(false));

    expect(result.current.error).toBe("timeout");

    act(() => {
      result.current.clearError();
    });
    expect(result.current.error).toBeNull();
  });
});
