import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient, createConversation, Conversation } from "../api/client";
import LogoutButton from "../components/LogoutButton";

/**
 * ChatList — lists the current user's conversations and lets them create
 * a new one or open an existing one.
 *
 * Routes: /conversations
 */

export default function ChatList() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();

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

  const handleCreate = () => {
    createMutation.mutate();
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
        <h1 className="header__title">Trilha — Suas conversas</h1>
        <div className="header__actions">
          <LogoutButton />
        </div>
      </header>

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
            <svg className="conversation-item__chevron" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M9 18l6-6-6-6"/>
            </svg>
          </li>
        ))}
      </ul>
    </main>
  );
}