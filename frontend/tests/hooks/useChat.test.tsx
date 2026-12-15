/**
 * Unit tests for the `useChat` hook (`src/hooks/useChat.ts`).
 *
 * `streamChat` is mocked so no real SSE/network call is made. We verify:
 * - streaming tokens accumulate into the assistant message
 * - `done` stops streaming
 * - `error` sets the error state and stops streaming
 * - `sendMessage` is ignored while already streaming
 * - `clearError` clears the error
 */

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { renderHook, act } from "@testing-library/react";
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
  streamImpl: () => AsyncGenerator<SSEEvent>
) {
  vi.mocked(streamChat).mockImplementation(streamImpl);
  const wrapper = renderHook(() => useChat({ conversationId: "conv-1" }));
  return wrapper;
}

describe("useChat", () => {
  it("accumulates streaming tokens into the assistant message", async () => {
    const { result } = await renderUseChat(async function* () {
      yield { type: "token", data: "Hello" };
      yield { type: "token", data: " world" };
      yield { type: "done", data: { latency_ms: 100 } };
    });

    await act(async () => {
      result.current.sendMessage("hello");
    });

    expect(result.current.messages).toEqual([
      { role: "user", content: "hello" },
      { role: "assistant", content: "Hello world" },
    ]);
    expect(result.current.isStreaming).toBe(false);
    expect(result.current.error).toBeNull();
  });

  it("creates a new assistant message when the last message is not assistant", async () => {
    // Hydrate with a user message first (simulating history replay).
    const { result } = await renderUseChat(async function* () {
      yield { type: "token", data: "Hi" };
      yield { type: "done", data: { latency_ms: 50 } };
    });

    act(() => {
      result.current.setMessages([{ role: "user", content: "hey" }]);
    });

    await act(async () => {
      result.current.sendMessage("how are you?");
    });

    expect(result.current.messages).toEqual([
      { role: "user", content: "hey" },
      { role: "user", content: "how are you?" },
      { role: "assistant", content: "Hi" },
    ]);
  });

  it("sets error and stops streaming on error event", async () => {
    const { result } = await renderUseChat(async function* () {
      yield { type: "error", data: { message: "timeout" } };
    });

    await act(async () => {
      result.current.sendMessage("hello");
    });

    expect(result.current.error).toBe("timeout");
    expect(result.current.isStreaming).toBe(false);
    // user message was added optimistically, no assistant message
    expect(result.current.messages).toEqual([
      { role: "user", content: "hello" },
    ]);
  });

  it("ignores sendMessage while already streaming", async () => {
    let unblock: (() => void) | undefined;
    const blocked = new Promise<void>((resolve) => {
      unblock = resolve;
    });

    const { result } = await renderUseChat(async function* () {
      yield { type: "token", data: "partial" };
      await blocked;
      yield { type: "done", data: { latency_ms: 1 } };
    });

    await act(async () => {
      result.current.sendMessage("hello");
    });
    expect(result.current.isStreaming).toBe(true);

    // Second send while streaming must be ignored.
    act(() => {
      result.current.sendMessage("again");
    });
    expect(result.current.messages).toEqual([
      { role: "user", content: "hello" },
      { role: "assistant", content: "partial" },
    ]);

    unblock?.();
    await act(async () => {
      // allow the stream to complete
    });
    expect(result.current.isStreaming).toBe(false);
    expect(result.current.messages).toEqual([
      { role: "user", content: "hello" },
      { role: "assistant", content: "partial" },
    ]);
  });

  it("clearError clears the error state", async () => {
    const { result } = await renderUseChat(async function* () {
      yield { type: "error", data: { message: "timeout" } };
    });

    await act(async () => {
      result.current.sendMessage("hello");
    });
    expect(result.current.error).toBe("timeout");

    act(() => {
      result.current.clearError();
    });
    expect(result.current.error).toBeNull();
  });
});
