import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  streamChat: vi.fn(),
  cancelGeneration: vi.fn(),
  editLastMessage: vi.fn(),
}));

vi.mock("../../src/api/client", () => mocks);

import { useChat } from "../../src/hooks/useChat";

function hangingStream() {
  return async function* (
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
  };
}

function replyStream(text: string) {
  return async function* () {
    yield { type: "token", data: text };
    yield { type: "done", data: "" };
  };
}

describe("useChat cancelStream (issue #65)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.cancelGeneration.mockResolvedValue({ cancelled: true });
    mocks.editLastMessage.mockResolvedValue({ edited: true, message_id: "m1" });
  });

  it("signals the backend, keeps the partial reply flagged interrupted, and clears streaming", async () => {
    mocks.streamChat.mockImplementation(hangingStream());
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
    expect(mocks.cancelGeneration).toHaveBeenCalledWith("c1");
    expect(result.current.isStreaming).toBe(false);
    expect(result.current.lastCancelled).toBe(true);
    expect(result.current.error).toBeNull();
    const last = result.current.messages[result.current.messages.length - 1];
    expect(last.role).toBe("assistant");
    expect(last.content).toContain("parcial");
    expect(last.interrupted).toBe(true);
  });

  it("editLastAndRegenerate edits via the API and streams a regenerated reply", async () => {
    mocks.streamChat
      .mockImplementationOnce(replyStream("resposta antiga"))
      .mockImplementationOnce(replyStream("resposta nova"));
    const { result } = renderHook(() => useChat({ conversationId: "c1" }));
    await act(async () => {
      await result.current.sendMessage("pergunta original");
    });
    expect(result.current.messages.map((m) => m.content)).toEqual([
      "pergunta original",
      "resposta antiga",
    ]);

    await act(async () => {
      await result.current.editLastAndRegenerate("pergunta editada");
    });

    expect(mocks.editLastMessage).toHaveBeenCalledWith("c1", "pergunta editada");
    const regenerateCall = mocks.streamChat.mock.calls[1];
    expect(regenerateCall[1]).toBe("pergunta editada");
    expect(regenerateCall[2]).toMatchObject({ regenerate: true });
    // The superseded reply is gone; the edited question keeps one copy.
    expect(result.current.messages.map((m) => m.content)).toEqual([
      "pergunta editada",
      "resposta nova",
    ]);
    expect(result.current.error).toBeNull();
  });

  it("editLastAndRegenerate with unchanged text does not regenerate", async () => {
    mocks.streamChat.mockImplementation(replyStream("resposta"));
    mocks.editLastMessage.mockResolvedValue({ edited: false, message_id: "m1" });
    const { result } = renderHook(() => useChat({ conversationId: "c1" }));
    await act(async () => {
      await result.current.sendMessage("pergunta");
    });
    await act(async () => {
      await result.current.editLastAndRegenerate("pergunta");
    });
    // Only the original send streamed; no regenerate call.
    expect(mocks.streamChat).toHaveBeenCalledTimes(1);
    expect(result.current.messages.map((m) => m.content)).toEqual([
      "pergunta",
      "resposta",
    ]);
  });
});
