import { useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { apiClient } from "../api/client";

/**
 * Settings — account settings with the Connectors section (issue #46).
 *
 * Google Drive: shows configured/connected status, Connect calls the
 * authorize endpoint with the session token and redirects to the
 * Google consent URL, Revoke deletes the grant (audited server-side).
 * The OAuth callback redirects back here with ?connected=1.
 *
 * Routes: /settings
 */

interface ConnectorStatus {
  provider: string;
  configured: boolean;
  connected: boolean;
}

export default function Settings() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [searchParams] = useSearchParams();
  const [actionError, setActionError] = useState<string | null>(null);
  const justConnected = searchParams.get("connected") === "1";

  const {
    data: status,
    isLoading,
    error,
  } = useQuery<ConnectorStatus, Error>({
    queryKey: ["connector-google-drive"],
    queryFn: async () => {
      const response = await apiClient(
        "/api/connectors/google-drive/status"
      );
      if (!response.ok) {
        throw new Error("Failed to load connector status");
      }
      return (await response.json()) as ConnectorStatus;
    },
  });

  const connectMutation = useMutation({
    mutationFn: async () => {
      const response = await apiClient(
        "/api/connectors/google-drive/authorize"
      );
      if (!response.ok) {
        let detail = "";
        try {
          detail = (await response.json())?.detail || "";
        } catch {
          detail = "";
        }
        throw new Error(detail || `authorize failed: ${response.status}`);
      }
      const data = (await response.json()) as { authorize_url: string };
      return data.authorize_url;
    },
    onSuccess: (authorizeUrl) => {
      window.location.href = authorizeUrl;
    },
    onError: (err) => {
      setActionError(`Erro ao conectar: ${err.message}`);
    },
  });

  const revokeMutation = useMutation({
    mutationFn: async () => {
      const response = await apiClient("/api/connectors/google-drive", {
        method: "DELETE",
      });
      if (!response.ok) {
        throw new Error(`revoke failed: ${response.status}`);
      }
    },
    onSuccess: () => {
      setActionError(null);
      queryClient.invalidateQueries({
        queryKey: ["connector-google-drive"],
      });
    },
    onError: (err) => {
      setActionError(`Erro ao revogar: ${err.message}`);
    },
  });

  return (
    <main className="page">
      <header className="header">
        <div className="header__brand">
          <h1 className="header__title">Trilha — Configurações</h1>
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

      <section aria-label="Conectores">
        <h2>Conectores</h2>
        <p className="modal__text">
          Conecte serviços externos para a Trilha usar nas conversas,
          sempre com a sua permissão. Cada uso e cada revogação ficam
          na auditoria.
        </p>

        {justConnected && status?.connected && (
          <div role="status" className="alert">
            Google Drive conectado. Peça no chat para listar seus
            arquivos.
          </div>
        )}
        {actionError && (
          <div role="alert" className="alert alert--error">
            {actionError}
          </div>
        )}

        <ul className="conversation-list" role="list" aria-label="Lista de conectores">
          <li className="conversation-item">
            <div className="conversation-item__content">
              <div className="conversation-item__title">Google Drive</div>
              <div className="conversation-item__meta" role="status">
                {isLoading && "Carregando status…"}
                {error && "Erro ao carregar o status do conector."}
                {status &&
                  (!status.configured
                    ? "Não configurado neste servidor."
                    : status.connected
                      ? "Conectado (somente leitura de metadados)."
                      : "Não conectado.")}
              </div>
            </div>
            <div className="conversation-item__actions">
              {status?.configured && !status.connected && (
                <button
                  onClick={() => connectMutation.mutate()}
                  className="btn btn--primary"
                  aria-label="Conectar Google Drive"
                  disabled={connectMutation.isPending}
                >
                  Conectar
                </button>
              )}
              {status?.configured && status.connected && (
                <button
                  onClick={() => revokeMutation.mutate()}
                  className="btn btn--danger"
                  aria-label="Revogar acesso ao Google Drive"
                  disabled={revokeMutation.isPending}
                >
                  Revogar
                </button>
              )}
            </div>
          </li>
        </ul>
      </section>
    </main>
  );
}
