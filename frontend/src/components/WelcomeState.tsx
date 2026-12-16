import { MouseEvent } from "react";
import welcomeHills from "../assets/welcome-hills.svg";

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
    <div className="empty-state" role="region" aria-label="Boas-vindas">
      <img
        className="empty-state__art"
        src={welcomeHills}
        alt=""
        aria-hidden="true"
        width="1200"
        height="675"
      />

      <h1 className="empty-state__title">
        Olá. O que vamos investigar hoje?
      </h1>

      <p className="empty-state__subtitle">
        Trilha — chat com agentes, memória compactada e auditoria completa.
      </p>

      <div className="empty-state__chips" role="list" aria-label="Sugestões de início">
        {availablePrompts.map((item) => (
          <button
            key={item.capability}
            role="listitem"
            className="chip"
            aria-label={item.label}
            onClick={(e) => handleChipClick(item.prompt, e)}
            disabled={isStreaming}
          >
            {item.label}
          </button>
        ))}
      </div>
    </div>
  );
}