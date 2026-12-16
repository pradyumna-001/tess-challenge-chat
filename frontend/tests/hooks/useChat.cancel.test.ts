import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("../../src/api/client", () => ({
  streamChat: vi.fn(async function* (
    _id: string,
    _content: string,
    options?: { signal?: AbortSignal },
  ) {
    const signal = options?.signal;
    yield { type: "token", data: "parcial" };
    await new Promise<void>((_resolve, reject) => {
      signal?.addEventListener("abort", () => {
        const err = new Error("aborted");
        err.name = "AbortError";
        reject(err);
      });
    });
  }),
}));

import { useChat } from "../../src/hooks/useChat";

describe("useChat cancelStream", () => {
  it("keeps the partial reply, flags the cancel, and clears streaming", async () => {
    const { result } = renderHook(() => useChat({ conversationId: "c1" }));
    let sendPromise: Promise<void> | undefined;
    act(() => {
      sendPromise = result.current.sendMessage("oi");
    });
    // let the first token land
    await act(async () => {
      await new Promise((r) => setTimeout(r, 10));
    });
    expect(result.current.isStreaming).toBe(true);
    act(() => {
      result.current.cancelStream();
    });
    await act(async () => {
      await sendPromise;
    });
    expect(result.current.isStreaming).toBe(false);
    expect(result.current.lastCancelled).toBe(true);
    expect(result.current.error).toBeNull();
    const last = result.current.messages[result.current.messages.length - 1];
    expect(last.role).toBe("assistant");
    expect(last.content).toContain("parcial");
  });
});
