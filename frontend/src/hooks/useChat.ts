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
import {
  cancelGeneration,
  ChatDocumentInput,
  ChatImageInput,
  editLastMessage,
  Message,
  streamChat,
} from "../api/client";

export interface UseChatOptions {
  conversationId: string;
}

export interface UseChatReturn {
  messages: Message[];
  isStreaming: boolean;
  error: string | null;
  /** Send a user message (optionally with one image and/or one PDF) and stream the assistant response. Aborts any in-flight stream first. */
  sendMessage: (
    content: string,
    image?: ChatImageInput,
    document?: ChatDocumentInput
  ) => Promise<void>;
  /** Replace the message list (used to hydrate history on mount). */
  setMessages: React.Dispatch<React.SetStateAction<Message[]>>;
  clearError: () => void;
  /** Cancel the in-flight generation, keeping the partial reply visible. */
  cancelStream: () => void;
  /**
   * Replace the last user message and regenerate its reply (issue #65).
   * No-op while streaming; surfaces backend errors via `error`.
   */
  editLastAndRegenerate: (content: string) => Promise<void>;
  /** True when the last generation ended because the user cancelled it. */
  lastCancelled: boolean;
}

export function useChat({
  conversationId,
}: UseChatOptions): UseChatReturn {
  const [messages, setMessages] = useState<Message[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const abortControllerRef = useRef<AbortController | null>(null);
  const cancelRequestedRef = useRef(false);
  const [lastCancelled, setLastCancelled] = useState(false);
  const mountedRef = useRef(true);

  const clearError = useCallback(() => {
    setError(null);
  }, []);

  /** Mark the trailing assistant message as an interrupted partial (#65). */
  const markLastInterrupted = useCallback(() => {
    setMessages((prev) => {
      const last = prev[prev.length - 1];
      if (!last || last.role !== "assistant" || !last.content) return prev;
      const copy = [...prev];
      copy[copy.length - 1] = { ...last, interrupted: true };
      return copy;
    });
  }, []);

  /**
   * User-initiated cancel (issue #65): signal the backend first so it
   * stops provider spend and finalizes as a cancellation, then abort
   * the local SSE fetch. The partial reply stays visible, marked
   * interrupted.
   */
  const cancelStream = useCallback(() => {
    if (!abortControllerRef.current) return;
    cancelRequestedRef.current = true;
    const controller = abortControllerRef.current;
    void (async () => {
      try {
        await cancelGeneration(conversationId);
      } catch {
        // Backend unreachable: the abort below still stops the local
        // stream; the disconnect path finalizes the turn server-side.
      }
      controller.abort();
    })();
  }, [conversationId]);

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
    async (
      content: string,
      image?: ChatImageInput,
      pdfDocument?: ChatDocumentInput
    ) => {
      // Abort any in-flight stream so a new message replaces it instead of
      // being blocked by a stale `isStreaming` guard.
      abortStream();

      // Persist-optimistic: show the user message immediately.
      const userMessage: Message = {
        role: "user",
        content,
        ...(image ? { image: image.data_url } : {}),
        ...(pdfDocument
          ? {
              document: {
                filename: pdfDocument.filename ?? "documento.pdf",
              },
            }
          : {}),
      };
      setMessages((prev) => [...prev, userMessage]);

      setLastCancelled(false);
      setIsStreaming(true);
      setError(null);

      const controller = new AbortController();
      abortControllerRef.current = controller;

      try {
        for await (const event of streamChat(conversationId, content, {
          signal: controller.signal,
          image,
          document: pdfDocument,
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
              if (cancelRequestedRef.current) {
                // The backend finalized as a cancellation before our
                // abort landed: still a user-cancelled turn.
                cancelRequestedRef.current = false;
                setLastCancelled(true);
                markLastInterrupted();
              }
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
          // Deliberate abort: user cancel keeps the partial reply and
          // flags it; unmount/new-message aborts stay silent.
          if (cancelRequestedRef.current) {
            cancelRequestedRef.current = false;
            setLastCancelled(true);
            markLastInterrupted();
          }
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
    [conversationId, isStreaming, abortStream, markLastInterrupted]
  );

  const editLastAndRegenerate = useCallback(
    async (content: string) => {
      const trimmed = content.trim();
      if (!trimmed || isStreaming) return;
      setError(null);
      try {
        const result = await editLastMessage(conversationId, trimmed);
        if (!result.edited) {
          // Same text: no edit happened, so no regeneration (issue
          // #65 excludes regenerate-without-edit; it would also
          // charge credits for an identical reply).
          return;
        }
      } catch (err) {
        if (mountedRef.current) {
          setError(
            err instanceof Error ? err.message : "Falha ao editar a mensagem."
          );
        }
        return;
      }
      // Reflect the edit locally: replace the last user message and
      // drop the superseded assistant reply after it.
      setMessages((prev) => {
        const lastUserIdx = prev.map((m) => m.role).lastIndexOf("user");
        if (lastUserIdx === -1) return prev;
        const next = prev.slice(0, lastUserIdx + 1);
        next[lastUserIdx] = { ...next[lastUserIdx], content: trimmed };
        return next;
      });
      setLastCancelled(false);
      setIsStreaming(true);

      const controller = new AbortController();
      abortControllerRef.current = controller;
      try {
        for await (const event of streamChat(conversationId, trimmed, {
          signal: controller.signal,
          regenerate: true,
        })) {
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
              if (cancelRequestedRef.current) {
                cancelRequestedRef.current = false;
                setLastCancelled(true);
                markLastInterrupted();
              }
              setIsStreaming(false);
              abortControllerRef.current = null;
              break;
            case "error":
              setError(event.data.message);
              setIsStreaming(false);
              abortControllerRef.current = null;
              break;
            default:
              break;
          }
        }
      } catch (err) {
        if (abortControllerRef.current !== controller) return;
        if (err instanceof Error && err.name === "AbortError") {
          if (cancelRequestedRef.current) {
            cancelRequestedRef.current = false;
            setLastCancelled(true);
            markLastInterrupted();
          }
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
    [conversationId, isStreaming, markLastInterrupted]
  );

  return {
    messages,
    isStreaming,
    error,
    sendMessage,
    setMessages,
    clearError,
    cancelStream,
    editLastAndRegenerate,
    lastCancelled,
  };
}
