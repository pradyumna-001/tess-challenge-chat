import { MouseEvent, useState } from "react";

export interface StarterPrompt {
  label: string;
  prompt: string;
  capability: "web" | "vision" | "pdf" | "memory";
}

export interface WelcomeStateProps {
  /** List of enabled capabilities at runtime. */
  enabledCapabilities: Set<string>;
  /** Callback when a starter prompt is clicked. */
  onSend: (prompt: string) => void;
  /** Whether a message is currently streaming. */
  isStreaming: boolean;
}

/**
 * WelcomeState — empty-state for new conversations with greeting and starter chips.
 *
 * Only renders when the conversation has no messages and history has loaded.
 * Chips are filtered by enabled capabilities at runtime.
 */
export function WelcomeState({
  enabledCapabilities,
  onSend,
  isStreaming,
}: WelcomeStateProps) {
  const [isMobile, setIsMobile] = useState(false);

  // Detect mobile viewport for responsive layout
  useState(() => {
    const checkMobile = () => setIsMobile(window.innerWidth < 640);
    checkMobile();
    window.addEventListener("resize", checkMobile);
    return () => window.removeEventListener("resize", checkMobile);
  });

  const allPrompts: StarterPrompt[] = [
    {
      label: "Pesquisar na internet",
      prompt: "Pesquise na internet: qual foi a última notícia sobre IA hoje?",
      capability: "web",
    },
    {
      label: "Analisar imagem",
      prompt: "Analise esta imagem",
      capability: "vision",
    },
    {
      label: "Resumir PDF",
      prompt: "Resuma um PDF que eu enviar",
      capability: "pdf",
    },
    {
      label: "Testar memória",
      prompt: "O que você lembra desta conversa?",
      capability: "memory",
    },
  ];

  const availablePrompts = allPrompts.filter((p) =>
    enabledCapabilities.has(p.capability)
  );

  const handleChipClick = (prompt: string, event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    event.stopPropagation();
    if (!isStreaming) {
      onSend(prompt);
    }
  };

  if (availablePrompts.length === 0) {
    return null;
  }

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        height: "100%",
        minHeight: "300px",
        padding: "2rem 1rem",
        textAlign: "center",
        gap: "1.5rem",
      }}
    >
      <div style={{ maxWidth: "500px" }}>
        <h1
          style={{
            margin: 0,
            fontSize: isMobile ? "1.75rem" : "2rem",
            fontWeight: 600,
            color: "#111",
            lineHeight: 1.3,
          }}
        >
          Olá. O que vamos investigar hoje?
        </h1>
        <p
          style={{
            marginTop: "0.5rem",
            marginBottom: 0,
            fontSize: isMobile ? "1rem" : "1.125rem",
            color: "#555",
            lineHeight: 1.5,
          }}
        >
          Trilha — chat com agentes, memória compactada e auditoria completa.
        </p>
      </div>

      <div
        role="list"
        aria-label="Sugestões de início"
        style={{
          display: "flex",
          flexWrap: "wrap",
          gap: "0.5rem",
          justifyContent: "center",
          maxWidth: "100%",
          width: "100%",
        }}
      >
        {availablePrompts.map((item) => (
          <button
            key={item.capability}
            role="listitem"
            aria-label={item.label}
            onClick={(e) => handleChipClick(item.prompt, e)}
            disabled={isStreaming}
            style={{
              padding: "0.6rem 1rem",
              fontSize: isMobile ? "0.875rem" : "0.9375rem",
              fontWeight: 500,
              color: "#0066cc",
              background: "#f0f7ff",
              border: "1px solid #cce0ff",
              borderRadius: "9999px",
              cursor: isStreaming ? "not-allowed" : "pointer",
              opacity: isStreaming ? 0.6 : 1,
              transition: "all 0.15s ease",
              whiteSpace: "nowrap",
              textAlign: "left",
            }}
            onMouseEnter={(e) => {
              if (!isStreaming) {
                e.currentTarget.style.background = "#e0f0ff";
                e.currentTarget.style.borderColor = "#99c2ff";
              }
            }}
            onMouseLeave={(e) => {
              if (!isStreaming) {
                e.currentTarget.style.background = "#f0f7ff";
                e.currentTarget.style.borderColor = "#cce0ff";
              }
            }}
          >
            {item.label}
          </button>
        ))}
      </div>
    </div>
  );
}