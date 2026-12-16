import { useEffect, useState } from "react";
import { useParams, useNavigate } from "react-router-dom";
import { useChat } from "../hooks/useChat";
import { fetchHistory, Message } from "../api/client";
import LogoutButton from "../components/LogoutButton";
import { WelcomeState } from "../components/WelcomeState";
import { MarkdownRenderer } from "../components/MarkdownRenderer";

/**
 * ChatView — displays a single conversation and streams assistant responses.
 *
 * Route: /chat/:id  (protected by ProtectedRoute)
 *
 * - Loads persisted history via SSE replay (GET /api/chat/:id/stream)
 * - Sends new messages via SSE stream (POST /api/chat/:id/message)
 * - Renders tokens as they arrive, with loading and error states
 */

export default function ChatView() {
  const { id: conversationId } = useParams();
  const navigate = useNavigate();

  const {
    messages,
    isStreaming,
    error,
    sendMessage,
    setMessages,
    clearError,
  } = useChat({ conversationId: conversationId ?? "" });

  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [draft, setDraft] = useState("");

  // Enabled capabilities at runtime — chips only show for enabled features.
  // TODO: derive from backend feature flags / user tier when available.
  const enabledCapabilities = new Set<string>(["web", "vision", "pdf", "memory"]);

  // Load persisted history on mount / conversation change.
  useEffect(() => {
    let cancelled = false;

    const loadHistory = async () => {
      setHistoryLoading(true);
      setHistoryError(null);
      const history: Message[] = [];

      try {
        for await (const event of fetchHistory(conversationId ?? "")) {
          if (cancelled) return;
          if (event.type === "message") {
            history.push(event.data);
          } else if (event.type === "done") {
            break;
          } else if (event.type === "error") {
            setHistoryError(event.data.message);
            break;
          }
        }
        if (!cancelled) {
          setMessages(history);
        }
      } catch (err) {
        if (!cancelled) {
          setHistoryError(
            err instanceof Error ? err.message : "Failed to load history"
          );
        }
      } finally {
        if (!cancelled) {
          setHistoryLoading(false);
        }
      }
    };

    loadHistory();

    return () => {
      cancelled = true;
    };
  }, [conversationId, setMessages]);

  // Show welcome state only for new conversations (no messages) after history loads.
  const showWelcome = !historyLoading && messages.length === 0;

  const handleStarterPrompt = (prompt: string) => {
    sendMessage(prompt);
    setDraft("");
  };

  const handleSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const content = draft.trim();
    if (!content || isStreaming) return;
    sendMessage(content);
    setDraft("");
  };

  if (historyLoading) {
    return (
      <main className="page page--centered">
        <div className="streaming-indicator">
          <span className="streaming-indicator__dots" aria-hidden="true">
            <span className="streaming-indicator__dot"></span>
            <span className="streaming-indicator__dot"></span>
            <span className="streaming-indicator__dot"></span>
          </span>
          <span>Carregando histórico…</span>
        </div>
      </main>
    );
  }

  if (historyError) {
    return (
      <main className="page page--centered">
        <div role="alert" className="alert alert--error">
          {historyError}
        </div>
      </main>
    );
  }

  return (
    <main className="page" style={{ flex: 1, display: "flex", flexDirection: "column" }}>
      <header className="header">
        <button
          onClick={() => navigate("/conversations")}
          aria-label="Voltar às conversas"
          className="btn btn--ghost"
        >
          ← Conversas
        </button>
        <LogoutButton />
      </header>

      {error && (
        <div role="alert" className="alert alert--error mb-4">
          {error}
          <button onClick={clearError} aria-label="Fechar erro" className="btn btn--ghost" style={{ marginLeft: "auto" }}>
            Dispensar
          </button>
        </div>
      )}

      <div
        aria-live="polite"
        className="message-list"
        role="log"
        aria-label="Histórico da conversa"
      >
        {showWelcome ? (
          <WelcomeState
            enabledCapabilities={enabledCapabilities}
            onSend={handleStarterPrompt}
            isStreaming={isStreaming}
          />
        ) : (
          <>
            {messages.map((msg, i) => {
              const isLastMessage = i === messages.length - 1;
              const isStreamingMessage = isStreaming && isLastMessage && msg.role === "assistant";

              return (
                <div
                  key={i}
                  className={`message ${msg.role === "user" ? "message--user" : "message--assistant"}`}
                  role="article"
                  aria-label={msg.role === "user" ? "Sua mensagem" : "Resposta do assistente"}
                >
                  {msg.role === "assistant" ? (
                    <MarkdownRenderer content={msg.content} isStreaming={isStreamingMessage} />
                  ) : (
                    // User messages: plain text, preserve whitespace
                    <pre style={{
                      margin: 0,
                      fontFamily: "inherit",
                      fontSize: "inherit",
                      lineHeight: "inherit",
                      whiteSpace: "pre-wrap",
                      wordWrap: "break-word",
                    }}>
                      {msg.content}
                    </pre>
                  )}
                </div>
              );
            })}
            {/* Show typing indicator only when streaming but no assistant message yet (first token) */}
            {isStreaming && messages.length > 0 && messages[messages.length - 1].role === "user" && (
              <div className="message message--streaming" aria-live="polite" aria-label="Digitando">
                <span className="streaming-indicator" style={{ padding: "var(--space-2) var(--space-4)" }}>
                  <span className="streaming-indicator__dots" aria-hidden="true">
                    <span className="streaming-indicator__dot"></span>
                    <span className="streaming-indicator__dot"></span>
                    <span className="streaming-indicator__dot"></span>
                  </span>
                  <span>Digitando…</span>
                </span>
              </div>
            )}
          </>
        )}
      </div>

      <form onSubmit={handleSubmit} className="composer" role="search">
        <div className="composer__input-wrapper">
          <input
            type="text"
            placeholder="Escreva uma mensagem…"
            value={draft}
            onChange={(event) => setDraft(event.currentTarget.value)}
            disabled={isStreaming}
            autoFocus
            className="composer__input"
            aria-label="Escreva uma mensagem"
          />
        </div>
        <button
          type="submit"
          aria-label={isStreaming ? "Enviando mensagem…" : "Enviar mensagem"}
          disabled={isStreaming || !draft.trim()}
          className="composer__send"
        >
          <svg className="composer__send-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M22 2L11 13M22 2l-7 20-4-9-9-4 20-7z"/>
          </svg>
        </button>
      </form>
    </main>
  );
}