import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, act } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ChatView from "../../src/pages/ChatView";
import {
  fetchHistory,
  HistoryFetchError,
  streamChat,
  deleteConversation,
  fetchAudit,
  uploadFile,
  type SSEEvent,
} from "../../src/api/client";

vi.mock("../../src/api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../src/api/client")>();
  return {
    ...actual,
    fetchHistory: vi.fn(),
    streamChat: vi.fn(),
    deleteConversation: vi.fn(),
    fetchAudit: vi.fn(),
    uploadFile: vi.fn(),
  };
});

async function* emptyHistory(): AsyncGenerator<SSEEvent> {
  yield { type: "done", data: { latency_ms: 0 } };
}

function renderChatView() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });

  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/chat/conv-1"]}>
        <nav>
          <Link to="/chat/conv-2">Outra conversa</Link>
          <Link to="/chat/conv-1">Conversa inicial</Link>
        </nav>
        <Routes>
          <Route path="/chat/:id" element={<ChatView />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  vi.mocked(fetchHistory).mockReset().mockImplementation(emptyHistory);
  vi.mocked(streamChat).mockReset();
  vi.mocked(deleteConversation).mockReset();
  vi.mocked(fetchAudit).mockReset();
  vi.mocked(uploadFile).mockReset();
  vi.spyOn(window, "alert").mockImplementation(() => {});
});

afterEach(() => {
  vi.clearAllMocks();
  vi.restoreAllMocks();
});

describe("ChatView history states", () => {
  it("shows a designed not-found state with a way back on 404", async () => {
    vi.mocked(fetchHistory).mockImplementation(async function* () {
      throw new HistoryFetchError(404);
    });
    renderChatView();
    expect(
      await screen.findByText("Esta conversa não foi encontrada")
    ).toBeInTheDocument();
    expect(screen.getByText("Voltar para suas conversas")).toBeInTheDocument();
    expect(screen.queryByText(/Failed to fetch history/)).not.toBeInTheDocument();
  });

  it("shows a legible retry state on transient failure and retries on click", async () => {
    vi.mocked(fetchHistory)
      .mockImplementationOnce(async function* () {
        throw new HistoryFetchError(502);
      })
      .mockImplementation(emptyHistory);
    renderChatView();
    expect(
      await screen.findByText("Algo interrompeu o carregamento")
    ).toBeInTheDocument();
    expect(screen.queryByText(/502/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByText("Tentar novamente"));
    await waitFor(() => {
      expect(screen.queryByText("Algo interrompeu o carregamento")).not.toBeInTheDocument();
    });
  });
});

describe("ChatView", () => {
  it("enables Send as the draft changes and streams successive messages on Enter", async () => {
    let startFirstStream: () => void = () => {};
    const firstStreamStarted = new Promise<void>((resolve) => {
      startFirstStream = resolve;
    });
    let continueFirstStream: () => void = () => {};
    const firstTokenGate = new Promise<void>((resolve) => {
      continueFirstStream = resolve;
    });
    let continueCompletion: () => void = () => {};
    const completionGate = new Promise<void>((resolve) => {
      continueCompletion = resolve;
    });

    vi.mocked(streamChat).mockImplementation(async function* (_id, content) {
      if (content === "Minha pergunta") {
        startFirstStream();
        await firstTokenGate;
        yield { type: "token", data: "Resposta " };
        await completionGate;
        yield { type: "token", data: "completa" };
      } else {
        yield { type: "token", data: "Segunda resposta" };
      }
      yield { type: "done", data: { latency_ms: 1 } };
    });

    const user = userEvent.setup();
    renderChatView();
    const input = await screen.findByPlaceholderText(/escreva uma mensagem/i);
    const sendButton = screen.getByRole("button", { name: "Enviar mensagem" });

    expect(sendButton).toBeDisabled();
    await user.type(input, "Minha pergunta");
    expect(sendButton).toBeEnabled();
    await user.keyboard("{Enter}");

    expect(await screen.findByText("Minha pergunta")).toBeInTheDocument();
    await firstStreamStarted;
    expect(screen.queryByText(/Resposta/)).not.toBeInTheDocument();
    // Before first token: "Digitando…" indicator shows
    expect(screen.getByText(/digitando/i)).toBeInTheDocument();

    continueFirstStream();
    expect(await screen.findByText("Resposta")).toBeInTheDocument();
    // After first token: streaming content visible, "Digitando…" hidden
    expect(screen.queryByText(/digitando/i)).not.toBeInTheDocument();
    expect(streamChat).toHaveBeenCalledWith(
      "conv-1",
      "Minha pergunta",
      expect.objectContaining({ signal: expect.any(AbortSignal) })
    );

    continueCompletion();
    expect(await screen.findByText("Resposta completa")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByText(/digitando/i)).not.toBeInTheDocument();
      expect(sendButton).toBeDisabled();
    });

    await user.type(input, "Segunda pergunta");
    expect(sendButton).toBeEnabled();
    await user.keyboard("{Enter}");
    expect(await screen.findByText("Segunda pergunta")).toBeInTheDocument();
    expect(await screen.findByText("Segunda resposta")).toBeInTheDocument();
    expect(streamChat).toHaveBeenCalledTimes(2);
  });

  it("renders a legible stream error without leaving the conversation", async () => {
    vi.mocked(streamChat).mockImplementation(async function* () {
      yield { type: "error", data: { message: "Falha temporária no stream." } };
    });

    const user = userEvent.setup();
    renderChatView();
    const input = await screen.findByPlaceholderText(/escreva uma mensagem/i);
    await user.type(input, "Minha pergunta");
    await user.click(screen.getByRole("button", { name: "Enviar mensagem" }));

    expect(
      await screen.findByRole("alert")
    ).toHaveTextContent("Falha temporária no stream.");
    expect(screen.getByText("Minha pergunta")).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/escreva uma mensagem/i)).toBeInTheDocument();
  });

  it("replays persisted history after switching conversations and returning", async () => {
    vi.mocked(fetchHistory).mockImplementation(async function* (conversationId) {
      yield {
        type: "message",
        data: { role: "assistant", content: `Histórico ${conversationId}` },
      };
      yield { type: "done", data: { latency_ms: 0 } };
    });

    const user = userEvent.setup();
    renderChatView();
    expect(await screen.findByText("Histórico conv-1")).toBeInTheDocument();

    await user.click(screen.getByRole("link", { name: "Outra conversa" }));
    expect(await screen.findByText("Histórico conv-2")).toBeInTheDocument();

    await user.click(screen.getByRole("link", { name: "Conversa inicial" }));
    expect(await screen.findByText("Histórico conv-1")).toBeInTheDocument();
    expect(fetchHistory).toHaveBeenNthCalledWith(1, "conv-1");
    expect(fetchHistory).toHaveBeenNthCalledWith(2, "conv-2");
    expect(fetchHistory).toHaveBeenNthCalledWith(3, "conv-1");
  });

  describe("delete conversation", () => {
    beforeEach(() => {
      vi.mocked(fetchHistory).mockImplementation(async function* () {
        yield { type: "message", data: { role: "user", content: "Olá" } };
        yield { type: "message", data: { role: "assistant", content: "Oi!" } };
        yield { type: "done", data: { latency_ms: 0 } };
      });
    });

    it("opens delete confirmation modal when delete button in header is clicked", async () => {
      const user = userEvent.setup();
      renderChatView();

      // Wait for history to load and messages to appear
      await waitFor(() => {
        expect(screen.getByText("Olá")).toBeInTheDocument();
      });

      // Click delete button in header (trash icon)
      const deleteButton = screen.getByRole("button", { name: /excluir esta conversa/i });
      await user.click(deleteButton);

      // Modal should appear
      await waitFor(() => {
        expect(screen.getByText(/excluir conversa\?/i)).toBeInTheDocument();
      });
      expect(screen.getByText(/o histórico será apagado/i)).toBeInTheDocument();
    });

    it("cancels delete when cancel button is clicked", async () => {
      const user = userEvent.setup();
      renderChatView();

      await waitFor(() => {
        expect(screen.getByText("Olá")).toBeInTheDocument();
      });

      const deleteButton = screen.getByRole("button", { name: /excluir esta conversa/i });
      await user.click(deleteButton);

      await waitFor(() => {
        expect(screen.getByText(/excluir conversa\?/i)).toBeInTheDocument();
      });

      const cancelButton = screen.getByRole("button", { name: /cancelar/i });
      await user.click(cancelButton);

      await waitFor(() => {
        expect(screen.queryByText(/excluir conversa\?/i)).not.toBeInTheDocument();
      });
      expect(vi.mocked(deleteConversation)).not.toHaveBeenCalled();
    });

    it("confirms delete and calls deleteConversation API", async () => {
      vi.mocked(deleteConversation).mockResolvedValueOnce(undefined);

      const user = userEvent.setup();
      renderChatView();

      await waitFor(() => {
        expect(screen.getByText("Olá")).toBeInTheDocument();
      });

      const deleteButton = screen.getByRole("button", { name: /excluir esta conversa/i });
      await user.click(deleteButton);

      await waitFor(() => {
        expect(screen.getByText(/excluir conversa\?/i)).toBeInTheDocument();
      });

      const confirmButton = screen.getByRole("button", { name: /excluir$/i });
      await user.click(confirmButton);

      // Allow async function to process
      await new Promise((resolve) => setTimeout(resolve, 0));

      // ChatView calls deleteConversation directly with just the conversationId
      expect(vi.mocked(deleteConversation)).toHaveBeenCalledWith("conv-1");
    });

    it("shows error in modal when delete fails", async () => {
      vi.mocked(deleteConversation).mockRejectedValueOnce(new Error("Failed to delete"));

      const user = userEvent.setup();
      renderChatView();

      await waitFor(() => {
        expect(screen.getByText("Olá")).toBeInTheDocument();
      });

      const deleteButton = screen.getByRole("button", { name: /excluir esta conversa/i });
      await user.click(deleteButton);

      await waitFor(() => {
        expect(screen.getByText(/excluir conversa\?/i)).toBeInTheDocument();
      });

      const confirmButton = screen.getByRole("button", { name: /excluir$/i });
      await user.click(confirmButton);

      await new Promise((resolve) => setTimeout(resolve, 0));

      // Error should be displayed in the modal (uses err.message from the caught error)
      await waitFor(() => {
        expect(screen.getByText(/Failed to delete/i)).toBeInTheDocument();
      });
    });
  });
});

describe("ChatView audit panel", () => {
  it("opens the audit panel and totals only settled credits", async () => {
    // Realistic event shapes: credit_reserved carries the pre-turn
    // estimate (not spent), message_completed repeats the settled token
    // count, and title generation settles its own small cost. The total
    // must count settled tokens/cost once (issue #24 stranger test).
    const base = {
      status: "succeeded",
      tool_name: null,
      model: null,
      latency_ms: null,
      error_message: null,
      correlation_id: "corr-1",
    };
    vi.mocked(fetchAudit).mockResolvedValue([
      { ...base, id: "e1", event_name: "message_sent", tokens_used: null, cost_cents: null, created_at: "2026-12-16T13:00:00Z" },
      { ...base, id: "e2", event_name: "credit_reserved", tokens_used: null, cost_cents: 5, created_at: "2026-12-16T13:00:00Z" },
      { ...base, id: "e3", event_name: "credit_settled", model: "nvidia/nemotron", tokens_used: 42, cost_cents: 3, latency_ms: 900, created_at: "2026-12-16T13:00:01Z" },
      { ...base, id: "e4", event_name: "message_completed", model: "nvidia/nemotron", tokens_used: 42, cost_cents: null, latency_ms: 900, created_at: "2026-12-16T13:00:01Z" },
      { ...base, id: "e5", event_name: "credit_settled", model: "nvidia/nemotron", tokens_used: 10, cost_cents: 1, created_at: "2026-12-16T13:00:01Z" },
    ]);
    const user = userEvent.setup();
    renderChatView();
    await user.click(await screen.findByRole("button", { name: /ver auditoria/i }));
    expect(await screen.findByText("message_completed")).toBeInTheDocument();
    expect(screen.getByText(/Total: 52 tokens · 4¢/)).toBeInTheDocument();
  });

  it("shows a legible error with retry when the audit fetch fails", async () => {
    vi.mocked(fetchAudit).mockRejectedValue(new Error("boom"));
    const user = userEvent.setup();
    renderChatView();
    await user.click(await screen.findByRole("button", { name: /ver auditoria/i }));
    expect(
      await screen.findByText("Não foi possível carregar a auditoria.")
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /tentar novamente/i })).toBeInTheDocument();
  });
});

describe("ChatView vision (issue #9)", () => {
  it("renders the image attached to a replayed user message", async () => {
    vi.mocked(fetchHistory).mockImplementation(async function* () {
      yield {
        type: "message",
        data: {
          role: "user",
          content: "olha isso",
          image: "data:image/png;base64,iVBORw0KGgo=",
        },
      };
      yield { type: "done", data: { latency_ms: 0 } };
    });

    renderChatView();
    const img = await screen.findByRole("img", { name: "Imagem enviada" });
    expect(img).toHaveAttribute("src", "data:image/png;base64,iVBORw0KGgo=");
    expect(screen.getByText("olha isso")).toBeInTheDocument();
  });

  it("sends the attached image structurally with the message", async () => {
    vi.mocked(uploadFile).mockResolvedValue({
      id: "u1",
      filename: "foto.png",
      contentType: "image/png",
      sizeBytes: 123,
      base64: "data:image/png;base64,AAA",
      previewUrl: "",
    });
    vi.mocked(streamChat).mockImplementation(async function* () {
      yield { type: "token", data: "Vejo uma foto." };
      yield { type: "done", data: { latency_ms: 1 } };
    });

    const user = userEvent.setup();
    const { container } = renderChatView();
    const input = await screen.findByPlaceholderText(/escreva uma mensagem/i);

    const fileInput = container.querySelector('input[type="file"]');
    expect(fileInput).not.toBeNull();
    await user.upload(
      fileInput as HTMLInputElement,
      new File(["fake-png"], "foto.png", { type: "image/png" })
    );
    expect(await screen.findByAltText("foto.png")).toBeInTheDocument();

    await user.type(input, "o que é isso?");
    await user.click(screen.getByRole("button", { name: "Enviar mensagem" }));

    await waitFor(() => expect(streamChat).toHaveBeenCalledTimes(1));
    expect(streamChat).toHaveBeenCalledWith(
      "conv-1",
      "o que é isso?",
      expect.objectContaining({
        image: { data_url: "data:image/png;base64,AAA", filename: "foto.png" },
      })
    );
    expect(
      await screen.findByRole("img", { name: "Imagem enviada" })
    ).toHaveAttribute("src", "data:image/png;base64,AAA");
  });

  it("rejects an image over the 5 MB analysis cap with a legible error", async () => {
    vi.mocked(uploadFile).mockResolvedValue({
      id: "u2",
      filename: "grande.png",
      contentType: "image/png",
      sizeBytes: 6 * 1024 * 1024,
      base64: "data:image/png;base64,AAA",
      previewUrl: "",
    });

    const user = userEvent.setup();
    const { container } = renderChatView();
    await screen.findByPlaceholderText(/escreva uma mensagem/i);

    const fileInput = container.querySelector('input[type="file"]');
    await user.upload(
      fileInput as HTMLInputElement,
      new File(["fake-png"], "grande.png", { type: "image/png" })
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /imagem muito grande para análise \(máx\. 5 mb\)/i
    );
    expect(screen.queryByAltText("grande.png")).not.toBeInTheDocument();
  });
});


describe("ChatView PDF (issue #10)", () => {
  it("renders the PDF attached to a replayed user message", async () => {
    vi.mocked(fetchHistory).mockImplementation(async function* () {
      yield {
        type: "message",
        data: {
          role: "user",
          content: "qual é o código?",
          document: { filename: "contrato.pdf", page_count: 3 },
        },
      };
      yield { type: "done", data: { latency_ms: 0 } };
    });

    renderChatView();

    expect(await screen.findByLabelText("PDF enviado")).toHaveTextContent(
      "contrato.pdf"
    );
    expect(screen.getByText(/3 páginas/i)).toBeInTheDocument();
  });

  it("sends the attached PDF structurally with the message", async () => {
    vi.mocked(uploadFile).mockResolvedValue({
      id: "u-pdf",
      filename: "contrato.pdf",
      contentType: "application/pdf",
      sizeBytes: 456,
      base64: "data:application/pdf;base64,AAA",
      previewUrl: "",
    });
    vi.mocked(streamChat).mockImplementation(async function* () {
      yield { type: "token", data: "O código é TRILHA-310 (p. 3)." };
      yield { type: "done", data: { latency_ms: 1 } };
    });

    const user = userEvent.setup();
    const { container } = renderChatView();
    const input = await screen.findByPlaceholderText(/escreva uma mensagem/i);

    const fileInput = container.querySelector('input[type="file"]');
    expect(fileInput).not.toBeNull();
    await user.upload(
      fileInput as HTMLInputElement,
      new File(["fake-pdf"], "contrato.pdf", { type: "application/pdf" })
    );
    expect(await screen.findByText("contrato.pdf")).toBeInTheDocument();

    await user.type(input, "qual é o código?");
    await user.click(screen.getByRole("button", { name: "Enviar mensagem" }));

    await waitFor(() => expect(streamChat).toHaveBeenCalledTimes(1));
    expect(streamChat).toHaveBeenCalledWith(
      "conv-1",
      "qual é o código?",
      expect.objectContaining({
        document: {
          data_url: "data:application/pdf;base64,AAA",
          filename: "contrato.pdf",
        },
      })
    );
    expect(await screen.findByLabelText("PDF enviado")).toHaveTextContent(
      "contrato.pdf"
    );
  });
});
