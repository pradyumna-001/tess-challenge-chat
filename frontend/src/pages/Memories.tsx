import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { apiClient } from "../api/client";

/**
 * Memories — cross-conversation memory controls (issue #69).
 *
 * Lists the facts Trilha learned from what the user stated about
 * themselves, with provenance (source conversation, date, status),
 * and lets the user delete one fact or all of them. Deletion is
 * immediate: the fact stops being used in new conversations.
 *
 * Routes: /memories
 */

interface MemoryItem {
  id: string;
  fact: string;
  category: string;
  entities: string[];
  confidence: number | null;
  status: string;
  source_conversation_id: string | null;
  source_message_id: string | null;
  superseded_by_id: string | null;
  created_at: string;
  updated_at: string;
}

const CATEGORY_LABELS: Record<string, string> = {
  identity: "Identidade",
  preference: "Preferência",
  context: "Contexto",
  project: "Projeto",
};

export default function Memories() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [deleteConfirmId, setDeleteConfirmId] = useState<string | null>(null);
  const [deleteAllConfirm, setDeleteAllConfirm] = useState(false);

  const {
    data: memories = [],
    isLoading,
    error,
  } = useQuery<MemoryItem[], Error>({
    queryKey: ["memories"],
    queryFn: async () => {
      const response = await apiClient("/api/memories");
      if (!response.ok) {
        throw new Error("Failed to load memories");
      }
      return (await response.json()) as MemoryItem[];
    },
  });

  const deleteMutation = useMutation({
    mutationFn: async (memoryId: string) => {
      const response = await apiClient(`/api/memories/${memoryId}`, {
        method: "DELETE",
      });
      if (!response.ok) {
        throw new Error("Failed to delete memory");
      }
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["memories"] });
      setDeleteConfirmId(null);
    },
    onError: (err) => {
      setDeleteConfirmId(null);
      alert(`Erro ao apagar memória: ${err.message}`);
    },
  });

  const deleteAllMutation = useMutation({
    mutationFn: async () => {
      const response = await apiClient("/api/memories", { method: "DELETE" });
      if (!response.ok) {
        throw new Error("Failed to delete memories");
      }
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["memories"] });
      setDeleteAllConfirm(false);
    },
    onError: (err) => {
      setDeleteAllConfirm(false);
      alert(`Erro ao apagar memórias: ${err.message}`);
    },
  });

  if (isLoading) {
    return (
      <main className="page page--centered">
        <div className="streaming-indicator">
          <span className="streaming-indicator__dots" aria-hidden="true">
            <span className="streaming-indicator__dot"></span>
            <span className="streaming-indicator__dot"></span>
            <span className="streaming-indicator__dot"></span>
          </span>
          <span>Carregando memórias…</span>
        </div>
      </main>
    );
  }

  if (error) {
    return (
      <main className="page page--centered">
        <div role="alert" className="alert alert--error">
          Erro ao carregar memórias.{error.message && " " + error.message}
        </div>
      </main>
    );
  }

  const activeCount = memories.filter((m) => m.status === "active").length;

  return (
    <main className="page">
      <header className="header">
        <div className="header__brand">
          <h1 className="header__title">Trilha — Memórias</h1>
        </div>
        <div className="header__actions">
          <button
            onClick={() => navigate("/conversations")}
            className="btn btn--ghost"
            aria-label="Voltar às conversas"
          >
            Conversas
          </button>
        </div>
      </header>

      <p className="modal__text">
        Fatos que você afirmou sobre si nas conversas e que a Trilha usa
        como contexto em conversas novas. Apagar um fato o remove
        imediatamente das próximas respostas; cada registro e cada
        exclusão ficam na auditoria.
      </p>

      {memories.length === 0 && (
        <div className="empty-state" role="status">
          <p className="empty-state__title">Nenhuma memória ainda</p>
          <p className="empty-state__subtitle">
            Diga algo sobre você em uma conversa — por exemplo, onde
            mora ou como prefere as respostas — e o fato aparece aqui.
          </p>
        </div>
      )}

      {memories.length > 0 && (
        <>
          <p className="modal__text" role="status">
            {activeCount} {activeCount === 1 ? "fato ativo" : "fatos ativos"}
            {memories.length > activeCount &&
              ` · ${memories.length - activeCount} substituído(s) por fatos mais recentes`}
          </p>
          <ul className="conversation-list" role="list" aria-label="Lista de memórias">
            {memories.map((memory) => (
              <li key={memory.id} className="conversation-item">
                <div className="conversation-item__content">
                  <div className="conversation-item__title">{memory.fact}</div>
                  <div className="conversation-item__meta">
                    <span>
                      {CATEGORY_LABELS[memory.category] || memory.category}
                    </span>
                    {" · "}
                    <span>
                      {memory.status === "active" ? "Ativa" : "Substituída"}
                    </span>
                    {" · "}
                    <time dateTime={memory.created_at}>
                      {new Date(memory.created_at).toLocaleDateString()}
                    </time>
                    {memory.source_conversation_id && (
                      <>
                        {" · "}
                        <button
                          className="btn btn--ghost"
                          onClick={() =>
                            navigate(`/chat/${memory.source_conversation_id}`)
                          }
                          aria-label="Ver conversa de origem desta memória"
                        >
                          Conversa de origem
                        </button>
                      </>
                    )}
                  </div>
                </div>
                <div className="conversation-item__actions">
                  <button
                    onClick={() => setDeleteConfirmId(memory.id)}
                    aria-label={`Apagar memória: ${memory.fact}`}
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

          <button
            onClick={() => setDeleteAllConfirm(true)}
            className="btn btn--danger"
            aria-label="Apagar todas as memórias"
            disabled={deleteAllMutation.isPending}
          >
            Apagar todas as memórias
          </button>
        </>
      )}

      {deleteConfirmId && (
        <div className="modal-overlay" role="dialog" aria-modal="true" aria-labelledby="delete-memory-title">
          <div className="modal modal--confirm">
            <h2 id="delete-memory-title" className="modal__title">Apagar esta memória?</h2>
            <p className="modal__text">
              O fato deixa de ser usado nas próximas conversas. A
              exclusão fica registrada na auditoria.
            </p>
            <div className="modal__actions">
              <button
                onClick={() => setDeleteConfirmId(null)}
                className="btn btn--ghost"
                disabled={deleteMutation.isPending}
              >
                Cancelar
              </button>
              <button
                onClick={() => deleteMutation.mutate(deleteConfirmId)}
                className="btn btn--danger"
                disabled={deleteMutation.isPending}
              >
                {deleteMutation.isPending ? "Apagando…" : "Apagar"}
              </button>
            </div>
          </div>
        </div>
      )}

      {deleteAllConfirm && (
        <div className="modal-overlay" role="dialog" aria-modal="true" aria-labelledby="delete-all-memories-title">
          <div className="modal modal--confirm">
            <h2 id="delete-all-memories-title" className="modal__title">Apagar todas as memórias?</h2>
            <p className="modal__text">
              Todos os fatos aprendidos serão removidos e a Trilha
              voltará a não saber nada sobre você entre conversas.
            </p>
            <div className="modal__actions">
              <button
                onClick={() => setDeleteAllConfirm(false)}
                className="btn btn--ghost"
                disabled={deleteAllMutation.isPending}
              >
                Cancelar
              </button>
              <button
                onClick={() => deleteAllMutation.mutate()}
                className="btn btn--danger"
                disabled={deleteAllMutation.isPending}
              >
                {deleteAllMutation.isPending ? "Apagando…" : "Apagar todas"}
              </button>
            </div>
          </div>
        </div>
      )}
    </main>
  );
}
