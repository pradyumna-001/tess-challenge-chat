import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { apiClient, createConversation, deleteConversation, Conversation } from "../api/client";
import LogoutButton from "../components/LogoutButton";
import logoMark from "../assets/logo-mark.svg";
import heroTrail from "../assets/hero-trail.svg";

/**
 * ChatList — lists the current user's conversations and lets them create
 * a new one, open an existing one, or delete a conversation.
 *
 * Routes: /conversations
 */

export default function ChatList() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [deleteConfirmId, setDeleteConfirmId] = useState<string | null>(null);

  const { data: conversations = [], isLoading, error } = useQuery<Conversation[], Error>({
    queryKey: ["conversations"],
    queryFn: async () => {
      const response = await apiClient("/api/conversations");
      if (!response.ok) {
        throw new Error("Failed to load conversations");
      }
      return (await response.json()) as Conversation[];
    },
  });

  const createMutation = useMutation({
    mutationFn: createConversation,
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
      navigate(`/chat/${data.id}`);
    },
  });

  const deleteMutation = useMutation({
    mutationFn: deleteConversation,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
      setDeleteConfirmId(null);
    },
    onError: (err) => {
      setDeleteConfirmId(null);
      alert(`Erro ao excluir: ${err.message}`);
    },
  });

  const handleCreate = () => {
    createMutation.mutate();
  };

  const handleDeleteClick = (id: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setDeleteConfirmId(id);
  };

  const handleConfirmDelete = (id: string) => {
    deleteMutation.mutate(id);
  };

  const handleCancelDelete = () => {
    setDeleteConfirmId(null);
  };

  if (isLoading) {
    return (
      <main className="page page--centered">
        <div className="streaming-indicator">
          <span className="streaming-indicator__dots" aria-hidden="true">
            <span className="streaming-indicator__dot"></span>
            <span className="streaming-indicator__dot"></span>
            <span className="streaming-indicator__dot"></span>
          </span>
          <span>Carregando conversas…</span>
        </div>
      </main>
    );
  }

  if (error) {
    return (
      <main className="page page--centered">
        <div role="alert" className="alert alert--error">
          Erro ao carregar conversas.{error.message && " " + error.message}
        </div>
      </main>
    );
  }

  return (
    <main className="page">
      <header className="header">
        <div className="header__brand">
          <img className="header__logo" src={logoMark} alt="" aria-hidden="true" width="40" height="40" />
          <h1 className="header__title">Trilha — Suas conversas</h1>
        </div>
        <div className="header__actions">
          <button
            onClick={() => navigate("/memories")}
            className="btn btn--ghost"
            aria-label="Ver memórias entre conversas"
          >
            Memórias
          </button>
          <button
            onClick={() => navigate("/settings")}
            className="btn btn--ghost"
            aria-label="Abrir configurações e conectores"
          >
            Configurações
          </button>
          <LogoutButton />
        </div>
      </header>

      <section className="hero-banner" aria-label="Apresentação da Trilha">
        <div className="hero-banner__text">
          <p className="hero-banner__eyebrow">Trilha</p>
          <h2 className="hero-banner__title">Cada turno, auditado</h2>
          <p className="hero-banner__subtitle">
            Um caminho de conversa que nunca perde o lugar: documentado,
            estruturado e auditável, do prompt ao waypoint.
          </p>
        </div>
        <img
          className="hero-banner__art"
          src={heroTrail}
          alt=""
          aria-hidden="true"
          width="1400"
          height="788"
          loading="lazy"
        />
      </section>

      {conversations.length === 0 && (
        <div className="empty-state" role="status">
          <svg className="empty-state__icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
            <path d="M12 5v14M5 12h14" strokeLinecap="round" strokeLinejoin="round"/>
          </svg>
          <p className="empty-state__title">Nenhuma conversa ainda</p>
          <p className="empty-state__subtitle">Crie uma nova conversa para começar a trilha.</p>
          <button
            onClick={handleCreate}
            aria-label={createMutation.isPending ? "Criando conversa…" : "Nova conversa"}
            disabled={createMutation.isPending}
            className="btn btn--primary"
          >
            {createMutation.isPending ? "Criando…" : "Nova conversa"}
          </button>
        </div>
      )}

      {conversations.length > 0 && (
        <button
          onClick={handleCreate}
          aria-label={createMutation.isPending ? "Criando conversa…" : "Nova conversa"}
          disabled={createMutation.isPending}
          className="btn btn--primary mb-4"
        >
          {createMutation.isPending ? "Criando…" : "Nova conversa"}
        </button>
      )}

      <ul className="conversation-list" role="list" aria-label="Lista de conversas">
        {conversations.map((conv) => (
          <li
            key={conv.id}
            className="conversation-item"
            onClick={() => navigate(`/chat/${conv.id}`)}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                navigate(`/chat/${conv.id}`);
              }
            }}
          >
            <div className="conversation-item__content">
              <div className="conversation-item__title">
                {conv.title || "Conversa sem título"}
              </div>
              <div className="conversation-item__meta">
                <time dateTime={conv.updated_at}>
                  {new Date(conv.updated_at).toLocaleString()}
                </time>
              </div>
            </div>
            <div className="conversation-item__actions">
              <button
                onClick={(e) => handleDeleteClick(conv.id, e)}
                aria-label={`Excluir ${conv.title || "conversa sem título"}`}
                className="btn btn--ghost btn--icon"
                disabled={deleteMutation.isPending}
              >
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <polyline points="3 6 5 6 21 6"></polyline>
                  <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path>
                  <line x1="10" y1="11" x2="10" y2="17"></line>
                  <line x1="14" y1="11" x2="14" y2="17"></line>
                </svg>
              </button>
            </div>
          </li>
        ))}
      </ul>

      {deleteConfirmId && (
        <div className="modal-overlay" role="dialog" aria-modal="true" aria-labelledby="delete-confirm-title">
          <div className="modal modal--confirm">
            <h2 id="delete-confirm-title" className="modal__title">Excluir conversa?</h2>
            <p className="modal__text">
              O histórico será apagado e links compartilhados deixarão de funcionar.
            </p>
            <div className="modal__actions">
              <button
                onClick={handleCancelDelete}
                className="btn btn--ghost"
                disabled={deleteMutation.isPending}
              >
                Cancelar
              </button>
              <button
                onClick={() => handleConfirmDelete(deleteConfirmId)}
                className="btn btn--danger"
                disabled={deleteMutation.isPending}
              >
                {deleteMutation.isPending ? "Excluindo…" : "Excluir"}
              </button>
            </div>
          </div>
        </div>
      )}
    </main>
  );
}