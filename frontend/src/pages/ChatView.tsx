import { useEffect, useState } from "react";
import { useParams, useNavigate } from "react-router-dom";
import { useChat } from "../hooks/useChat";
import { fetchHistory, Message } from "../api/client";
import LogoutButton from "../components/LogoutButton";
import { WelcomeState } from "../components/WelcomeState";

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
      <div style={{ padding: "2rem", textAlign: "center" }}>
        Carregando histórico…
      </div>
    );
  }

  if (historyError) {
    return (
      <div style={{ padding: "2rem", textAlign: "center", color: "#c00" }}>
        {historyError}
      </div>
    );
  }

  return (
    <div style={{ padding: "2rem", maxWidth: "800px", margin: "0 auto" }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: "1rem",
        }}
      >
        <button
          onClick={() => navigate("/conversations")}
          aria-label="Voltar às conversas"
          style={{
            textAlign: "left",
            background: "none",
            border: "none",
            color: "#666",
            cursor: "pointer",
            fontSize: "0.95rem",
            padding: 0,
          }}
        >
          ← Conversas
        </button>
        <LogoutButton />
      </div>

      {error && (
        <div
          role="alert"
          style={{
            padding: "0.75rem",
            background: "#fee",
            border: "1px solid #c00",
            color: "#c00",
            marginBottom: "1rem",
            display: "flex",
            alignItems: "center",
            gap: "0.5rem",
          }}
        >
          {error}
          <button onClick={clearError} aria-label="Fechar erro" style={{ marginLeft: "auto" }}>
            Dispensar
          </button>
        </div>
      )}

      <div
        aria-live="polite"
        style={{
          border: "1px solid #ddd",
          borderRadius: "8px",
          padding: "1rem",
          height: "400px",
          overflowY: "auto",
          display: "flex",
          flexDirection: "column",
          gap: "0.75rem",
          marginBottom: "1rem",
        }}
      >
        {showWelcome ? (
          <WelcomeState
            enabledCapabilities={enabledCapabilities}
            onSend={handleStarterPrompt}
            isStreaming={isStreaming}
          />
        ) : (
          <>
            {messages.map((msg, i) => (
              <div
                key={i}
                style={{
                  padding: "0.5rem 0.75rem",
                  borderRadius: "8px",
                  maxWidth: "80%",
                  alignSelf:
                    msg.role === "user" ? "flex-end" : "flex-start",
                  background:
                    msg.role === "user" ? "#0066cc" : "#f0f0f0",
                  color: msg.role === "user" ? "#fff" : "#000",
                }}
              >
                {msg.content}
              </div>
            ))}
            {isStreaming && (
              <div style={{ alignSelf: "flex-start", fontStyle: "italic", color: "#666" }}>
                Digitando…
              </div>
            )}
          </>
        )}
      </div>

      <form
        onSubmit={handleSubmit}
        style={{ display: "flex", gap: "0.5rem" }}
      >
        <input
          type="text"
          placeholder="Escreva uma mensagem…"
          value={draft}
          onChange={(event) => setDraft(event.currentTarget.value)}
          disabled={isStreaming}
          autoFocus
          style={{
            flex: 1,
            padding: "0.6rem",
            fontSize: "1rem",
          }}
        />
        <button
          type="submit"
          aria-label={isStreaming ? "Enviando mensagem…" : "Enviar mensagem"}
          disabled={isStreaming || !draft.trim()}
          style={{
            padding: "0.6rem 1.2rem",
            fontSize: "1rem",
            cursor: "pointer",
          }}
        >
          {isStreaming ? "Enviando…" : "Enviar"}
        </button>
      </form>
    </div>
  );
}
