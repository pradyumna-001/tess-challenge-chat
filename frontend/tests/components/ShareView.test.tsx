import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  fetchShare: vi.fn(),
}));

vi.mock("../../src/api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../src/api/client")>();
  return { ...actual, fetchShare: mocks.fetchShare };
});

import ShareView from "../../src/pages/ShareView";
import { ShareFetchError } from "../../src/api/client";

function renderShareView() {
  return render(
    <MemoryRouter initialEntries={["/share/token-abc"]}>
      <Routes>
        <Route path="/share/:token" element={<ShareView />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("ShareView (issue #23)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders the shared conversation read-only, without a composer", async () => {
    mocks.fetchShare.mockResolvedValue({
      title: "Conversa compartilhada",
      shared_at: "2026-12-19T13:00:00Z",
      messages: [
        {
          id: "m1",
          role: "user",
          content: "pergunta",
          image: null,
          document: null,
          interrupted: false,
        },
        {
          id: "m2",
          role: "assistant",
          content: "resposta **formatada**",
          image: null,
          document: null,
          interrupted: true,
        },
      ],
    });
    renderShareView();

    expect(await screen.findByText("Conversa compartilhada")).toBeInTheDocument();
    expect(screen.getByText("pergunta")).toBeInTheDocument();
    expect(screen.getByText("formatada")).toBeInTheDocument();
    expect(
      screen.getByText("Geração interrompida — resposta parcial mantida."),
    ).toBeInTheDocument();
    // Read-only: no composer, no send button.
    expect(screen.queryByPlaceholderText(/Escreva uma mensagem/)).toBeNull();
    expect(screen.queryByRole("button", { name: /enviar/i })).toBeNull();
    expect(
      screen.getByText("Conversa compartilhada · somente leitura"),
    ).toBeInTheDocument();
  });

  it("shows the denial message for a revoked link", async () => {
    mocks.fetchShare.mockRejectedValue(
      new ShareFetchError(410, "Este link de compartilhamento foi revogado."),
    );
    renderShareView();
    expect(
      await screen.findByText("Este link de compartilhamento foi revogado."),
    ).toBeInTheDocument();
  });

  it("shows the not-found message for an unknown link", async () => {
    mocks.fetchShare.mockRejectedValue(
      new ShareFetchError(404, "Link de compartilhamento não encontrado."),
    );
    renderShareView();
    expect(
      await screen.findByText("Link de compartilhamento não encontrado."),
    ).toBeInTheDocument();
  });
});
