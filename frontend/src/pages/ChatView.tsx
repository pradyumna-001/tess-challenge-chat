import { useEffect, useState } from "react";
import { useParams, useNavigate } from "react-router-dom";
import { useChat } from "../hooks/useChat";
import {
  fetchHistory,
  HistoryFetchError,
  deleteConversation,
  fetchAudit,
  AuditEventItem,
  Message,
  UploadResult,
  createShare,
  listShares,
  revokeShare,
  fetchCredits,
  ShareItem,
  CreditBalance,
} from "../api/client";
import LogoutButton from "../components/LogoutButton";
import { FileUpload } from "../components/FileUpload";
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
 * - Allows deleting the current conversation
 */

export default function ChatView() {
  const { id: conversationId } = useParams();
  const navigate = useNavigate();
  const [deleteConfirm, setDeleteConfirm] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);
  const [auditOpen, setAuditOpen] = useState(false);
  const [auditEvents, setAuditEvents] = useState<AuditEventItem[] | null>(null);
  const [auditError, setAuditError] = useState<string | null>(null);
  const [auditLoading, setAuditLoading] = useState(false);

  const loadAudit = async () => {
    if (!conversationId) return;
    setAuditLoading(true);
    setAuditError(null);
    try {
      setAuditEvents(await fetchAudit(conversationId));
    } catch {
      setAuditError("Não foi possível carregar a auditoria.");
    } finally {
      setAuditLoading(false);
    }
  };

  const handleOpenAudit = () => {
    setAuditOpen(true);
    void loadAudit();
  };

  // Sharing (issues #11/#23): create/list/revoke read-only links.
  const [shareOpen, setShareOpen] = useState(false);
  const [shares, setShares] = useState<ShareItem[] | null>(null);
  const [shareError, setShareError] = useState<string | null>(null);
  const [shareLoading, setShareLoading] = useState(false);
  const [createdLink, setCreatedLink] = useState<string | null>(null);
  const [linkCopied, setLinkCopied] = useState(false);
  const [expiryDays, setExpiryDays] = useState<string>("");

  const loadShares = async () => {
    if (!conversationId) return;
    setShareLoading(true);
    setShareError(null);
    try {
      setShares(await listShares(conversationId));
    } catch {
      setShareError("Não foi possível carregar os links de compartilhamento.");
    } finally {
      setShareLoading(false);
    }
  };

  const handleOpenShare = () => {
    setShareOpen(true);
    setCreatedLink(null);
    setLinkCopied(false);
    void loadShares();
  };

  const handleCreateShare = async () => {
    if (!conversationId) return;
    setShareError(null);
    try {
      const days = expiryDays ? Number(expiryDays) : undefined;
      const created = await createShare(conversationId, days);
      setCreatedLink(`${window.location.origin}${created.share_path}`);
      setLinkCopied(false);
      await loadShares();
    } catch {
      setShareError("Não foi possível criar o link de compartilhamento.");
    }
  };

  const handleRevokeShare = async (shareId: string) => {
    setShareError(null);
    try {
      await revokeShare(shareId);
      await loadShares();
    } catch {
      setShareError("Não foi possível revogar o link.");
    }
  };

  const handleCopyLink = async () => {
    if (!createdLink) return;
    try {
      await navigator.clipboard.writeText(createdLink);
      setLinkCopied(true);
    } catch {
      setLinkCopied(false);
    }
  };

  // Credit balance (issue #23): shown in the header, refreshed after
  // each completed turn so spend is visible as it happens.
  const [credits, setCredits] = useState<CreditBalance | null>(null);

  const loadCredits = async () => {
    try {
      setCredits(await fetchCredits());
    } catch {
      // Balance display is best-effort; chat errors surface separately.
    }
  };

  useEffect(() => {
    void loadCredits();
  }, []);

  const {
    messages,
    isStreaming,
    error,
    sendMessage,
    cancelStream,
    editLastAndRegenerate,
    lastCancelled,
    setMessages,
    clearError,
  } = useChat({ conversationId: conversationId ?? "" });

  // Refresh the credit balance whenever a turn finishes streaming.
  useEffect(() => {
    if (!isStreaming) void loadCredits();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isStreaming]);

  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [historyNotFound, setHistoryNotFound] = useState(false);
  const [historyRetryTick, setHistoryRetryTick] = useState(0);
  const [draft, setDraft] = useState("");
  const [editing, setEditing] = useState(false);
  const [attachedFiles, setAttachedFiles] = useState<UploadResult[]>([]);
  const [attachError, setAttachError] = useState<string | null>(null);

  // Vision analysis cap (issue #9), mirrored by the backend: the image
  // data URL is persisted and re-sent as model context, so it stays small.
  const MAX_IMAGE_BYTES = 5 * 1024 * 1024;

  const handleFileReady = (file: UploadResult) => {
    if (file.contentType.startsWith("image/") && file.sizeBytes > MAX_IMAGE_BYTES) {
      setAttachError(
        "Imagem muito grande para análise (máx. 5 MB). Envie uma imagem menor."
      );
      return;
    }
    setAttachError(null);
    setAttachedFiles((prev) => [...prev, file]);
    setDraft((prev) => (prev ? `${prev} ` : ""));
  };

  const handleRemoveFile = (id: string) => {
    const file = attachedFiles.find((f) => f.id === id);
    if (file?.previewUrl) {
      URL.revokeObjectURL(file.previewUrl);
    }
    setAttachedFiles((prev) => prev.filter((f) => f.id !== id));
  };

  // The first attached image travels structurally (vision, issue #9) and
  // the first attached PDF travels structurally (issue #10); extra
  // attachments keep the textual note.
  const firstImage = attachedFiles.find((f) =>
    f.contentType.startsWith("image/")
  );
  const firstPdf = attachedFiles.find(
    (f) => f.contentType === "application/pdf"
  );

  const buildMessageContent = (): string => {
    const attachments = attachedFiles
      .filter((f) => f !== firstImage && f !== firstPdf)
      .map((f) => `[Anexo: ${f.filename} (${f.contentType})]`)
      .join(" ");
    return `${attachments} ${draft}`.trim() || draft;
  };

  // Enabled capabilities at runtime — chips only show for enabled features.
  // TODO: derive from backend feature flags / user tier when available.
  const enabledCapabilities = new Set<string>(["web", "vision", "pdf", "memory"]);

  // Load persisted history on mount / conversation change.
  useEffect(() => {
    let cancelled = false;

    const loadHistory = async () => {
      setHistoryLoading(true);
      setHistoryError(null);
      setHistoryNotFound(false);
      const history: Message[] = [];

      try {
        for await (const event of fetchHistory(conversationId ?? "")) {
          if (cancelled) return;
          if (event.type === "message") {
            history.push(event.data);
          } else if (event.type === "done") {
            break;
          } else if (event.type === "error") {
            setHistoryError(
              "Não foi possível carregar esta conversa agora. Tente novamente em instantes."
            );
            break;
          }
        }
        if (!cancelled) {
          setMessages(history);
        }
      } catch (err) {
        if (!cancelled) {
          if (err instanceof HistoryFetchError && err.status === 404) {
            setHistoryNotFound(true);
          } else {
            setHistoryError(
              "Não foi possível carregar esta conversa agora. Tente novamente em instantes."
            );
          }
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
      // Revoke blob URLs for any still-attached files on unmount.
      attachedFiles.forEach((f) => {
        if (f.previewUrl) {
          URL.revokeObjectURL(f.previewUrl);
        }
      });
    };
  }, [conversationId, setMessages, historyRetryTick]);

  // Show welcome state only for new conversations (no messages) after history loads.
  const showWelcome = !historyLoading && messages.length === 0;

  const handleStarterPrompt = (prompt: string) => {
    sendMessage(prompt);
    setDraft("");
  };

  const lastUserIndex = messages.map((m) => m.role).lastIndexOf("user");

  const handleStartEdit = () => {
    if (isStreaming || lastUserIndex === -1) return;
    setDraft(messages[lastUserIndex].content);
    setEditing(true);
    setAttachedFiles([]);
  };

  const handleCancelEdit = () => {
    setEditing(false);
    setDraft("");
  };

  const handleSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (editing) {
      const content = draft.trim();
      if (!content || isStreaming) return;
      setEditing(false);
      setDraft("");
      void editLastAndRegenerate(content);
      return;
    }
    const content = buildMessageContent();
    const image = firstImage
      ? { data_url: firstImage.base64, filename: firstImage.filename }
      : undefined;
    const pdfDocument = firstPdf
      ? { data_url: firstPdf.base64, filename: firstPdf.filename }
      : undefined;
    if ((!content && !image && !pdfDocument) || isStreaming) return;
    sendMessage(content, image, pdfDocument);
    setDraft("");
    // Revoke blob URLs for attached files before clearing state.
    attachedFiles.forEach((f) => {
      if (f.previewUrl) {
        URL.revokeObjectURL(f.previewUrl);
      }
    });
    setAttachedFiles([]);
  };

  const handleDeleteClick = () => {
    setDeleteConfirm(true);
  };

  const handleConfirmDelete = async () => {
    if (!conversationId || isDeleting) return;
    setIsDeleting(true);
    setDeleteError(null);
    try {
      await deleteConversation(conversationId);
      setDeleteConfirm(false);
      navigate("/conversations");
    } catch (err) {
      setDeleteError(err instanceof Error ? err.message : "Falha ao excluir conversa");
      setIsDeleting(false);
    }
  };

  const handleCancelDelete = () => {
    setDeleteConfirm(false);
    setDeleteError(null);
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

  if (historyNotFound) {
    return (
      <main className="page page--centered">
        <div className="empty-state">
          <h1 className="empty-state__title">Esta conversa não foi encontrada</h1>
          <p className="empty-state__text">
            Ela pode ter sido excluída ou o link não é mais válido.
          </p>
          <button
            type="button"
            className="btn btn--primary"
            onClick={() => navigate("/conversations")}
          >
            Voltar para suas conversas
          </button>
        </div>
      </main>
    );
  }

  if (historyError) {
    return (
      <main className="page page--centered">
        <div className="empty-state">
          <h1 className="empty-state__title">Algo interrompeu o carregamento</h1>
          <p className="empty-state__text">{historyError}</p>
          <div className="empty-state__actions">
            <button
              type="button"
              className="btn btn--primary"
              onClick={() => setHistoryRetryTick((tick) => tick + 1)}
            >
              Tentar novamente
            </button>
            <button
              type="button"
              className="btn btn--ghost"
              onClick={() => navigate("/conversations")}
            >
              Voltar para suas conversas
            </button>
          </div>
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
        <div className="header__actions">
          {credits && (
            <span
              role="status"
              aria-label={`Créditos disponíveis: ${credits.available_cents} de ${credits.cap_cents} centavos`}
              style={{ fontSize: "0.875em", color: credits.cap_reached ? "var(--color-danger, #b3261e)" : "var(--color-muted)" }}
            >
              Créditos: {credits.available_cents}¢ / {credits.cap_cents}¢
            </span>
          )}
          <button
            onClick={handleOpenShare}
            aria-label="Compartilhar esta conversa"
            className="btn btn--ghost"
          >
            Compartilhar
          </button>
          <button
            onClick={handleOpenAudit}
            aria-label="Ver auditoria desta conversa"
            className="btn btn--ghost"
          >
            Auditoria
          </button>
          <button
            onClick={handleDeleteClick}
            aria-label="Excluir esta conversa"
            className="btn btn--ghost btn--icon"
            disabled={isDeleting}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <polyline points="3 6 5 6 21 6"></polyline>
              <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path>
              <line x1="10" y1="11" x2="10" y2="17"></line>
              <line x1="14" y1="11" x2="14" y2="17"></line>
            </svg>
          </button>
          <LogoutButton />
        </div>
      </header>

      {error && (
        <div role="alert" className="alert alert--error mb-4">
          {error}
          <button onClick={clearError} aria-label="Fechar erro" className="btn btn--ghost" style={{ marginLeft: "auto" }}>
            Dispensar
          </button>
        </div>
      )}

      {credits?.cap_reached && (
        <div role="alert" className="alert alert--error mb-4">
          Limite de créditos atingido ({credits.spent_cents}¢ de{" "}
          {credits.cap_cents}¢ utilizados). Novas mensagens ficarão
          indisponíveis até o limite ser renovado.
        </div>
      )}

      {auditOpen && (
        <div className="modal-overlay" role="dialog" aria-modal="true" aria-labelledby="audit-title">
          <div className="modal" style={{ maxWidth: "640px", width: "100%", maxHeight: "80vh", overflowY: "auto", textAlign: "left" }}>
            <h2 id="audit-title" className="modal__title">Auditoria da conversa</h2>
            {auditLoading && <p className="modal__text">Carregando eventos…</p>}
            {auditError && (
              <div role="alert" className="alert alert--error mb-4">
                {auditError}
                <button onClick={() => void loadAudit()} className="btn btn--ghost" style={{ marginLeft: "auto" }}>
                  Tentar novamente
                </button>
              </div>
            )}
            {!auditLoading && !auditError && auditEvents !== null && auditEvents.length === 0 && (
              <p className="modal__text">Nenhum evento registrado ainda.</p>
            )}
            {!auditLoading && auditEvents !== null && auditEvents.length > 0 && (
              <>
                <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: "var(--space-2)" }}>
                  {auditEvents.map((e) => (
                    <li key={e.id} style={{ borderBottom: "1px solid var(--color-border)", paddingBottom: "var(--space-2)", fontSize: "0.875em" }}>
                      <div>
                        <strong>{e.event_name}</strong> · {e.status}
                        {e.tool_name ? ` · tool: ${e.tool_name}` : ""}
                        {e.tokens_used != null ? ` · ${e.tokens_used} tokens` : ""}
                        {e.cost_cents != null ? ` · ${e.cost_cents}¢` : ""}
                        {e.latency_ms != null ? ` · ${e.latency_ms}ms` : ""}
                      </div>
                      <div style={{ color: "var(--color-muted)" }}>
                        {new Date(e.created_at).toLocaleString("pt-BR")}
                        {e.error_code ? ` · ${e.error_code}` : ""}
                        {e.error_message ? ` · ${e.error_message}` : ""}
                      </div>
                      {e.event_name === "conversation_titled" &&
                        e.event_metadata &&
                        (() => {
                          const m = e.event_metadata as Record<string, unknown>;
                          const attempts = Array.isArray(m.attempts)
                            ? (m.attempts as Record<string, unknown>[])
                            : [];
                          const parts: string[] = [];
                          if (m.reason) parts.push(`motivo: ${String(m.reason)}`);
                          if (m.finish_reason)
                            parts.push(`finish: ${String(m.finish_reason)}`);
                          if (m.content_source)
                            parts.push(`fonte: ${String(m.content_source)}`);
                          if (attempts.length > 0)
                            parts.push(
                              `tentativas: ${attempts
                                .map(
                                  (a) =>
                                    `${String(a.model ?? "?")}(${String(a.reason ?? "?")}${a.finish_reason ? `/${String(a.finish_reason)}` : ""})`,
                                )
                                .join(", ")}`,
                            );
                          return parts.length > 0 ? (
                            <div style={{ color: "var(--color-muted)" }}>
                              {parts.join(" · ")}
                            </div>
                          ) : null;
                        })()}
                    </li>
                  ))}
                </ul>
                <p className="modal__text" style={{ marginTop: "var(--space-3)" }}>
                  {/* Totals come from credit_settled only: credit_reserved
                      carries the pre-turn estimate (not spent) and
                      message_completed repeats the settled token count,
                      so summing every event double-counts (issue #24). */}
                  Total:{" "}
                  {auditEvents
                    .filter((e) => e.event_name === "credit_settled")
                    .reduce((acc, e) => acc + (e.tokens_used ?? 0), 0)}{" "}
                  tokens ·{" "}
                  {auditEvents
                    .filter((e) => e.event_name === "credit_settled")
                    .reduce((acc, e) => acc + (e.cost_cents ?? 0), 0)}
                  ¢
                </p>
              </>
            )}
            <div className="modal__actions">
              <button onClick={() => setAuditOpen(false)} className="btn btn--ghost">
                Fechar
              </button>
            </div>
          </div>
        </div>
      )}

      {shareOpen && (
        <div className="modal-overlay" role="dialog" aria-modal="true" aria-labelledby="share-title">
          <div className="modal" style={{ maxWidth: "560px", width: "100%", maxHeight: "80vh", overflowY: "auto", textAlign: "left" }}>
            <h2 id="share-title" className="modal__title">Compartilhar conversa</h2>
            <p className="modal__text">
              Quem tiver o link poderá ver esta conversa em modo somente
              leitura, sem precisar de conta. Você pode revogar o acesso
              a qualquer momento.
            </p>
            {shareError && (
              <div role="alert" className="alert alert--error mb-4">
                {shareError}
              </div>
            )}
            <div style={{ display: "flex", gap: "var(--space-2)", alignItems: "center", marginTop: "var(--space-3)" }}>
              <label htmlFor="share-expiry">Expiração</label>
              <select
                id="share-expiry"
                value={expiryDays}
                onChange={(e) => setExpiryDays(e.target.value)}
              >
                <option value="">Sem expiração</option>
                <option value="7">7 dias</option>
                <option value="30">30 dias</option>
              </select>
              <button onClick={() => void handleCreateShare()} className="btn btn--primary">
                Criar link
              </button>
            </div>
            {createdLink && (
              <div style={{ marginTop: "var(--space-3)" }}>
                <label htmlFor="share-link">Link criado (mostrado uma única vez)</label>
                <div style={{ display: "flex", gap: "var(--space-2)", marginTop: "var(--space-1)" }}>
                  <input
                    id="share-link"
                    readOnly
                    value={createdLink}
                    style={{ flex: 1 }}
                    onFocus={(e) => e.target.select()}
                  />
                  <button onClick={() => void handleCopyLink()} className="btn btn--ghost">
                    {linkCopied ? "Copiado" : "Copiar"}
                  </button>
                </div>
              </div>
            )}
            {shareLoading && <p className="modal__text">Carregando links…</p>}
            {!shareLoading && shares !== null && shares.length === 0 && (
              <p className="modal__text">Nenhum link criado ainda.</p>
            )}
            {!shareLoading && shares !== null && shares.length > 0 && (
              <ul style={{ listStyle: "none", margin: "var(--space-3) 0 0", padding: 0, display: "flex", flexDirection: "column", gap: "var(--space-2)" }}>
                {shares.map((s) => (
                  <li key={s.id} style={{ borderBottom: "1px solid var(--color-border)", paddingBottom: "var(--space-2)", fontSize: "0.875em", display: "flex", justifyContent: "space-between", alignItems: "center", gap: "var(--space-2)" }}>
                    <span>
                      Criado em {new Date(s.created_at).toLocaleString("pt-BR")}
                      {s.expires_at
                        ? ` · expira em ${new Date(s.expires_at).toLocaleDateString("pt-BR")}`
                        : " · sem expiração"}
                      {s.is_revoked ? " · revogado" : " · ativo"}
                    </span>
                    {!s.is_revoked && (
                      <button
                        onClick={() => void handleRevokeShare(s.id)}
                        className="btn btn--ghost btn--small"
                        aria-label="Revogar este link"
                      >
                        Revogar
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            )}
            <div className="modal__actions">
              <button onClick={() => setShareOpen(false)} className="btn btn--ghost">
                Fechar
              </button>
            </div>
          </div>
        </div>
      )}

      {deleteConfirm && (
        <div className="modal-overlay" role="dialog" aria-modal="true" aria-labelledby="delete-confirm-title">
          <div className="modal modal--confirm">
            <h2 id="delete-confirm-title" className="modal__title">Excluir conversa?</h2>
            <p className="modal__text">
              O histórico será apagado e links compartilhados deixarão de funcionar.
            </p>
            {deleteError && (
              <div role="alert" className="alert alert--error mb-4" style={{ textAlign: "left" }}>
                {deleteError}
              </div>
            )}
            <div className="modal__actions">
              <button
                onClick={handleCancelDelete}
                className="btn btn--ghost"
                disabled={isDeleting}
              >
                Cancelar
              </button>
              <button
                onClick={handleConfirmDelete}
                className="btn btn--danger"
                disabled={isDeleting}
              >
                {isDeleting ? "Excluindo…" : "Excluir"}
              </button>
            </div>
          </div>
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
                    <>
                      <MarkdownRenderer content={msg.content} isStreaming={isStreamingMessage} />
                      {msg.interrupted && (
                        <div role="status" style={{ color: "var(--color-muted)", fontSize: "0.875em", marginTop: "var(--space-2)" }}>
                          Geração interrompida — resposta parcial mantida.
                        </div>
                      )}
                    </>
                  ) : (
                    <>
                      {msg.image && (
                        <img
                          src={msg.image}
                          alt="Imagem enviada"
                          className="message__image"
                        />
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
                      {i === lastUserIndex && !isStreaming && !editing && (
                        <button
                          type="button"
                          className="btn btn--ghost btn--small"
                          onClick={handleStartEdit}
                          aria-label="Editar última mensagem"
                        >
                          Editar
                        </button>
                      )}
                    </>
                  )}
                </div>
              );
            })}
            {lastCancelled && !isStreaming && !messages[messages.length - 1]?.interrupted && (
              <div className="message message--cancelled" role="status" style={{ padding: "var(--space-2) var(--space-4)", color: "var(--color-muted)", fontSize: "0.875em" }}>
                {messages.length > 0 && messages[messages.length - 1].role === "assistant" && messages[messages.length - 1].content
                  ? "Geração interrompida — a resposta parcial acima foi mantida."
                  : "Geração interrompida."}
              </div>
            )}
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

      <div className="composer__attach">
        {attachError && (
          <div role="alert" className="alert alert--error mb-4">
            {attachError}
          </div>
        )}
        <FileUpload
          onFileReady={handleFileReady}
          isStreaming={isStreaming}
        />
        {attachedFiles.length > 0 && (
          <div className="composer__attached" role="list" aria-label="Anexos">
            {attachedFiles.map((file) => (
              <div
                key={file.id}
                className="composer__attached-item"
                role="listitem"
              >
                {file.contentType.startsWith("image/") ? (
                  <img src={file.base64} alt={file.filename} className="attached__thumb" />
                ) : (
                  <span className="attached__icon">📄</span>
                )}
                <span className="attached__name" title={file.filename}>
                  {file.filename}
                </span>
                <button
                  type="button"
                  onClick={() => handleRemoveFile(file.id)}
                  className="btn btn--ghost btn--small"
                  aria-label={`Remover anexo ${file.filename}`}
                >
                  ✕
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      <form onSubmit={handleSubmit} className="composer" role="search">
        <div className="composer__input-wrapper">
          <input
            type="text"
            placeholder={editing ? "Edite sua mensagem…" : "Escreva uma mensagem…"}
            value={draft}
            onChange={(event) => setDraft(event.currentTarget.value)}
            disabled={isStreaming}
            autoFocus
            className="composer__input"
            aria-label={editing ? "Edite sua mensagem" : "Escreva uma mensagem"}
          />
          {editing && (
            <button
              type="button"
              className="btn btn--ghost btn--small"
              onClick={handleCancelEdit}
            >
              Cancelar edição
            </button>
          )}
        </div>
        {isStreaming ? (
          <button
            type="button"
            aria-label="Parar geração"
            onClick={cancelStream}
            className="composer__send composer__send--stop"
          >
            <svg className="composer__send-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
              <rect x="6" y="6" width="12" height="12" rx="2"/>
            </svg>
          </button>
        ) : (
          <button
            type="submit"
            aria-label={editing ? "Salvar edição e regenerar" : "Enviar mensagem"}
            disabled={editing ? !draft.trim() : !draft.trim() && attachedFiles.length === 0}
            className="composer__send"
          >
            <svg className="composer__send-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M22 2L11 13M22 2l-7 20-4-9-9-4 20-7z"/>
            </svg>
          </button>
        )}
      </form>
    </main>
  );
}