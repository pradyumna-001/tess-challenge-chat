/**
 * useChat — manages SSE streaming chat for a single conversation.
 *
 * Handles:
 *  - Adding user messages to the message list
 *  - Streaming assistant tokens into the last assistant message
 *  - `done` / `error` SSE events
 *  - 401 / network errors with clear error state
 *  - No infinite spinner: error state offers a retry affordance
 *
 * The caller is responsible for loading history (via `setMessages`) and
 * passing it to the UI.
 */

import { useCallback, useState } from "react";
import { Message, streamChat } from "../api/client";

export interface UseChatOptions {
  conversationId: string;
}

export interface UseChatReturn {
  messages: Message[];
  isStreaming: boolean;
  error: string | null;
  /** Send a user message and stream the assistant response. */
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

  const clearError = useCallback(() => {
    setError(null);
  }, []);

  const sendMessage = useCallback(
    async (content: string) => {
      if (isStreaming) return;

      // Persist-optimistic: show the user message immediately.
      const userMessage: Message = { role: "user", content };
      setMessages((prev) => [...prev, userMessage]);

      setIsStreaming(true);
      setError(null);

      try {
        for await (const event of streamChat(conversationId, content)) {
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
              break;

            case "error":
              setError(event.data.message);
              setIsStreaming(false);
              break;

            default:
              // ignore unknown event types (e.g. "message" from history replay)
              break;
          }
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Unknown error");
        setIsStreaming(false);
      }
    },
    [conversationId, isStreaming]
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
