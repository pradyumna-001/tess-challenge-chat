import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import {
  fetchShare,
  ShareFetchError,
  type SharedConversation,
} from "../api/client";
import { MarkdownRenderer } from "../components/MarkdownRenderer";

/**
 * Public read-only view of a shared conversation (issue #23, ADR 015).
 *
 * No login required and no write path: the page only renders the
 * messages the share API returns. Unknown links show a not-found
 * state; revoked/expired links show the API's denial message.
 */
export default function ShareView() {
  const { token } = useParams<{ token: string }>();
  const [shared, setShared] = useState<SharedConversation | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      if (!token) {
        setError("Link de compartilhamento não encontrado.");
        setLoading(false);
        return;
      }
      try {
        const data = await fetchShare(token);
        if (!cancelled) setShared(data);
      } catch (err) {
        if (cancelled) return;
        if (err instanceof ShareFetchError) {
          setError(err.detail);
        } else {
          setError("Não foi possível carregar esta conversa compartilhada.");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [token]);

  return (
    <main className="page" style={{ flex: 1, display: "flex", flexDirection: "column" }}>
      <header className="header">
        <span aria-label="Trilha">Trilha</span>
        <span style={{ color: "var(--color-muted)", fontSize: "0.875em" }}>
          Conversa compartilhada · somente leitura
        </span>
      </header>

      {loading && <p className="modal__text">Carregando conversa…</p>}

      {!loading && error && (
        <div role="alert" className="alert alert--error mb-4">
          {error}
        </div>
      )}

      {!loading && shared && (
        <>
          <h1 style={{ fontSize: "1.25rem", margin: "var(--space-4) 0" }}>
            {shared.title ?? "Conversa compartilhada"}
          </h1>
          <div
            className="message-list"
            role="log"
            aria-label="Histórico da conversa compartilhada"
          >
            {shared.messages.map((msg) => (
              <div
                key={msg.id}
                className={`message ${msg.role === "user" ? "message--user" : "message--assistant"}`}
                role="article"
                aria-label={msg.role === "user" ? "Mensagem do usuário" : "Resposta do assistente"}
              >
                {msg.role === "assistant" ? (
                  <>
                    <MarkdownRenderer content={msg.content} isStreaming={false} />
                    {msg.interrupted && (
                      <div role="status" style={{ color: "var(--color-muted)", fontSize: "0.875em", marginTop: "var(--space-2)" }}>
                        Geração interrompida — resposta parcial mantida.
                      </div>
                    )}
                  </>
                ) : (
                  <>
                    {msg.image && (
                      <img src={msg.image} alt="Imagem enviada" className="message__image" />
                    )}
                    {msg.document && (
                      <div className="message__document" aria-label="PDF enviado">
                        <span aria-hidden="true">📄</span>
                        <span>{msg.document.filename}</span>
                        {msg.document.page_count ? (
                          <span>
                            {msg.document.page_count}{" "}
                            {msg.document.page_count === 1 ? "página" : "páginas"}
                          </span>
                        ) : null}
                      </div>
                    )}
                    {msg.content && (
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
                  </>
                )}
              </div>
            ))}
          </div>
          <p style={{ color: "var(--color-muted)", fontSize: "0.875em", marginTop: "var(--space-4)" }}>
            Você está vendo uma cópia somente leitura desta conversa. Para
            conversar com a Trilha, crie sua conta.
          </p>
        </>
      )}
    </main>
  );
}
