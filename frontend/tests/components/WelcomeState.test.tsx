import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { WelcomeState } from "../../src/components/WelcomeState";

describe("WelcomeState", () => {
  const mockOnSend = vi.fn();

  const defaultProps = {
    enabledCapabilities: new Set(["web", "vision", "pdf", "memory"]),
    onSend: mockOnSend,
    isStreaming: false,
  };

  beforeEach(() => {
    mockOnSend.mockClear();
  });

  it("renders greeting and product tagline", () => {
    render(<WelcomeState {...defaultProps} />);

    expect(screen.getByText("Olá. O que vamos investigar hoje?")).toBeInTheDocument();
    expect(screen.getByText("Trilha — chat com agentes, memória compactada e auditoria completa.")).toBeInTheDocument();
  });

  it("renders the welcome artwork as decorative image", () => {
    const { container } = render(<WelcomeState {...defaultProps} />);

    const art = container.querySelector(".empty-state__art");
    expect(art).not.toBeNull();
    expect(art?.getAttribute("src")).toContain("welcome-hills");
    expect(art).toHaveAttribute("aria-hidden", "true");
  });

  it("renders four starter chips for all enabled capabilities", () => {
    render(<WelcomeState {...defaultProps} />);

    expect(screen.getByRole("listitem", { name: "Pesquisar na internet" })).toBeInTheDocument();
    expect(screen.getByRole("listitem", { name: "Analisar imagem" })).toBeInTheDocument();
    expect(screen.getByRole("listitem", { name: "Resumir PDF" })).toBeInTheDocument();
    expect(screen.getByRole("listitem", { name: "Testar memória" })).toBeInTheDocument();
  });

  it("calls onSend with correct prompt when a chip is clicked", () => {
    render(<WelcomeState {...defaultProps} />);

    fireEvent.click(screen.getByRole("listitem", { name: "Pesquisar na internet" }));

    expect(mockOnSend).toHaveBeenCalledTimes(1);
    expect(mockOnSend).toHaveBeenCalledWith("Pesquise na internet: qual foi a última notícia sobre IA hoje?");
  });

  it("does not call onSend when streaming", () => {
    render(<WelcomeState {...defaultProps} isStreaming={true} />);

    fireEvent.click(screen.getByRole("listitem", { name: "Pesquisar na internet" }));

    expect(mockOnSend).not.toHaveBeenCalled();
  });

  it("disables chips when streaming", () => {
    render(<WelcomeState {...defaultProps} isStreaming={true} />);

    const chip = screen.getByRole("listitem", { name: "Pesquisar na internet" });
    expect(chip).toBeDisabled();
    expect(chip).toHaveAttribute("disabled");
  });

  it("only renders chips for enabled capabilities", () => {
    render(
      <WelcomeState
        {...defaultProps}
        enabledCapabilities={new Set(["web", "memory"])}
      />
    );

    expect(screen.getByRole("listitem", { name: "Pesquisar na internet" })).toBeInTheDocument();
    expect(screen.getByRole("listitem", { name: "Testar memória" })).toBeInTheDocument();
    expect(screen.queryByRole("listitem", { name: "Analisar imagem" })).not.toBeInTheDocument();
    expect(screen.queryByRole("listitem", { name: "Resumir PDF" })).not.toBeInTheDocument();
  });

  it("renders nothing when no capabilities are enabled", () => {
    render(
      <WelcomeState
        {...defaultProps}
        enabledCapabilities={new Set()}
      />
    );

    expect(screen.queryByText("Olá. O que vamos investigar hoje?")).not.toBeInTheDocument();
  });
});