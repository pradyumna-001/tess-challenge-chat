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
      <div style={{ padding: "2rem", textAlign: "center" }}>Carregando conversas…</div>
    );
  }

  if (error) {
    return (
      <div style={{ padding: "2rem", textAlign: "center", color: "#c00" }}>
        Erro ao carregar conversas.{error.message && " " + error.message}
      </div>
    );
  }

  return (
    <div style={{ padding: "2rem", maxWidth: "800px", margin: "0 auto" }}>
      <header
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: "1.5rem",
        }}
      >
        <h1>Trilha — Suas conversas</h1>
        <LogoutButton />
      </header>

      <button
        onClick={handleCreate}
        aria-label={createMutation.isPending ? "Criando conversa…" : "Nova conversa"}
        disabled={createMutation.isPending}
        style={{
          marginBottom: "1.5rem",
          padding: "0.6rem 1.2rem",
          fontSize: "1rem",
          cursor: "pointer",
        }}
      >
        {createMutation.isPending ? "Criando…" : "Nova conversa"}
      </button>

      {conversations.length === 0 && (
        <p style={{ color: "#666" }}>Nenhuma conversa ainda. Crie uma nova para começar.</p>
      )}

      <ul
        style={{
          listStyle: "none",
          padding: 0,
        }}
      >
        {conversations.map((conv) => (
          <li
            key={conv.id}
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              padding: "0.75rem 1rem",
              borderBottom: "1px solid #eee",
              cursor: "pointer",
            }}
            onClick={() => navigate(`/chat/${conv.id}`)}
          >
            <div>
              <div style={{ fontWeight: 600 }}>{conv.title || "Conversa sem título"}</div>
              <div style={{ fontSize: "0.85rem", color: "#666" }}>
                {new Date(conv.updated_at).toLocaleString()}
              </div>
            </div>
            <span style={{ color: "#999" }}>▸</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
