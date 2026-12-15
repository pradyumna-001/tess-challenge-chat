/**
 * useChat — manages SSE streaming chat for a single conversation.
 *
 * Handles:
 *  - Adding user messages to the message list
 *  - Streaming assistant tokens into the last assistant message
 *  - `done` / `error` SSE events
 *  - 401 / network errors with clear error state
 *  - No infinite spinner: error state offers a retry affordance
 *  - Aborting the in-flight stream on unmount / navigation away, and on a new
 *    sendMessage so a stale stream can never block a new message
 *
 * The caller is responsible for loading history (via `setMessages`) and
 * passing it to the UI.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { Message, streamChat } from "../api/client";

export interface UseChatOptions {
  conversationId: string;
}

export interface UseChatReturn {
  messages: Message[];
  isStreaming: boolean;
  error: string | null;
  /** Send a user message and stream the assistant response. Aborts any in-flight stream first. */
  sendMessage: (content: string) => Promise<void>;
  /** Replace the message list (used to hydrate history on mount). */
  setMessages: React.Dispatch<React.SetStateAction<Message[]>>;
  clearError: () => void;
}

export function useChat({
  conversationId,
}: UseChatOptions): UseChatReturn {
  const [messages, setMessages] = useState<Message[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const abortControllerRef = useRef<AbortController | null>(null);
  const mountedRef = useRef(true);

  const clearError = useCallback(() => {
    setError(null);
  }, []);

  /** Abort the in-flight SSE stream, if any, and clear the controller ref. */
  const abortStream = useCallback(() => {
    const controller = abortControllerRef.current;
    if (controller) {
      controller.abort();
      abortControllerRef.current = null;
    }
  }, []);

  // Abort any in-flight stream on unmount / navigation away.
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      abortStream();
    };
  }, [abortStream]);

  const sendMessage = useCallback(
    async (content: string) => {
      // Abort any in-flight stream so a new message replaces it instead of
      // being blocked by a stale `isStreaming` guard.
      abortStream();

      // Persist-optimistic: show the user message immediately.
      const userMessage: Message = { role: "user", content };
      setMessages((prev) => [...prev, userMessage]);

      setIsStreaming(true);
      setError(null);

      const controller = new AbortController();
      abortControllerRef.current = controller;

      try {
        for await (const event of streamChat(conversationId, content, {
          signal: controller.signal,
        })) {
          // Bail out if this stream was superseded by a newer message or the
          // component unmounted; do not touch state for a stale stream.
          if (!mountedRef.current || abortControllerRef.current !== controller) {
            break;
          }

          switch (event.type) {
            case "token":
              setMessages((prev) => {
                const last = prev[prev.length - 1];
                if (last && last.role === "assistant") {
                  const copy = [...prev];
                  copy[copy.length - 1] = {
                    ...last,
                    content: last.content + event.data,
                  };
                  return copy;
                }
                return [...prev, { role: "assistant", content: event.data }];
              });
              break;

            case "done":
              setIsStreaming(false);
              abortControllerRef.current = null;
              break;

            case "error":
              setError(event.data.message);
              setIsStreaming(false);
              abortControllerRef.current = null;
              break;

            default:
              // ignore unknown event types (e.g. "message" from history replay)
              break;
          }
        }
      } catch (err) {
        // Only handle state if this stream is still the active one; a newer
        // sendMessage or unmount aborted it and owns the state now.
        if (abortControllerRef.current !== controller) return;

        if (err instanceof Error && err.name === "AbortError") {
          // Deliberate abort (unmount or new message): no error UI.
          setIsStreaming(false);
          abortControllerRef.current = null;
          return;
        }

        if (mountedRef.current) {
          setError(err instanceof Error ? err.message : "Unknown error");
          setIsStreaming(false);
        }
      }
    },
    [conversationId, isStreaming, abortStream]
  );

  return {
    messages,
    isStreaming,
    error,
    sendMessage,
    setMessages,
    clearError,
  };
}
