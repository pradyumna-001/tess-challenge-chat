/**
 * Component tests for `ChatList` (`src/pages/ChatList.tsx`).
 *
 * `apiClient`, `createConversation`, and `deleteConversation` are mocked; `useNavigate` is mocked.
 * A real `QueryClient` is provided so TanStack Query works as in production.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, act, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import ChatList from "../../src/pages/ChatList";
import { apiClient, createConversation, deleteConversation } from "../../src/api/client";

const navigateMock = vi.fn();

vi.mock("react-router-dom", async (importOriginal) => {
  const actual = await importOriginal<typeof import("react-router-dom")>();
  return {
    ...actual,
    useNavigate: vi.fn(() => navigateMock),
  };
});

vi.mock("../../src/api/client", () => ({
  apiClient: vi.fn(),
  createConversation: vi.fn(),
  deleteConversation: vi.fn(),
}));

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: false, staleTime: Infinity },
  },
});

beforeEach(() => {
  navigateMock.mockClear();
  vi.mocked(apiClient).mockClear();
  vi.mocked(createConversation).mockClear();
  vi.mocked(deleteConversation).mockClear();
  queryClient.clear();
  // Mock window.alert for error handling tests
  vi.spyOn(window, "alert").mockImplementation(() => {});
  // Default: conversations list is empty.
  vi.mocked(apiClient).mockResolvedValue(
    new Response(JSON.stringify([]), { status: 200 })
  );
});

afterEach(() => {
  sessionStorage.removeItem("trilha_token");
  vi.restoreAllMocks();
});

function renderChatList() {
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/conversations"]}>
        <ChatList />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("ChatList", () => {
  it("renders loading state, then the conversation list", async () => {
    const conversations = [
      { id: "c1", title: "Conversa 1", updated_at: "2026-12-15T09:00:00Z" },
      { id: "c2", title: null, updated_at: "2026-12-15T09:30:00Z" },
    ];
    vi.mocked(apiClient).mockResolvedValueOnce(
      new Response(JSON.stringify(conversations), {
        status: 200,
        headers: { "content-type": "application/json" },
      })
    );

    renderChatList();
    expect(screen.getByText(/carregando conversas/i)).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText("Conversa 1")).toBeInTheDocument();
    });
    expect(screen.getByText("Conversa sem título")).toBeInTheDocument();
  });

  it("renders brand logo and hero banner below the header", async () => {
    const { container } = renderChatList();

    await waitFor(() => {
      expect(screen.getByText("Cada turno, auditado")).toBeInTheDocument();
    });
    expect(screen.getByLabelText("Apresentação da Trilha")).toBeInTheDocument();
    const logo = container.querySelector(".header__logo");
    expect(logo?.getAttribute("src")).toContain("logo-mark");
    const art = container.querySelector(".hero-banner__art");
    expect(art?.getAttribute("src")).toContain("hero-trail");
    expect(art).toHaveAttribute("aria-hidden", "true");
  });

  it("keeps the hero banner visible once conversations exist", async () => {
    vi.mocked(apiClient).mockResolvedValueOnce(
      new Response(
        JSON.stringify([
          { id: "c1", title: "Conversa 1", updated_at: "2026-12-15T09:00:00Z" },
        ]),
        { status: 200, headers: { "content-type": "application/json" } }
      )
    );

    renderChatList();

    await waitFor(() => {
      expect(screen.getByText("Conversa 1")).toBeInTheDocument();
    });
    expect(screen.getByText("Cada turno, auditado")).toBeInTheDocument();
    expect(screen.getByLabelText("Apresentação da Trilha")).toBeInTheDocument();
  });

  it("shows empty state when there are no conversations", async () => {
    renderChatList();
    await waitFor(() => {
      expect(screen.getByText(/nenhuma conversa ainda/i)).toBeInTheDocument();
    });
  });

  it("creates a conversation and navigates to its chat", async () => {
    vi.mocked(createConversation).mockResolvedValueOnce({
      id: "conv-new",
      title: null,
      created_at: "2026-12-15T09:00:00Z",
    });

    renderChatList();
    await waitFor(() => {
      expect(screen.getByText(/nenhuma conversa ainda/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /nova conversa/i }));

    await waitFor(() => {
      expect(navigateMock).toHaveBeenCalledWith("/chat/conv-new");
    });
    expect(vi.mocked(createConversation)).toHaveBeenCalled();
  });

  it("navigates to a conversation when an item is clicked", async () => {
    const conversations = [
      { id: "c1", title: "Conversa 1", updated_at: "2026-12-15T09:00:00Z" },
    ];
    vi.mocked(apiClient).mockResolvedValueOnce(
      new Response(JSON.stringify(conversations), { status: 200 })
    );

    renderChatList();
    await waitFor(() => {
      expect(screen.getByText("Conversa 1")).toBeInTheDocument();
    });

    const item = screen.getByText("Conversa 1").closest("li");
    act(() => {
      fireEvent.click(item);
    });

    expect(navigateMock).toHaveBeenCalledWith("/chat/c1");
  });

  describe("delete conversation", () => {
    const conversations = [
      { id: "c1", title: "Conversa 1", updated_at: "2026-12-15T09:00:00Z" },
      { id: "c2", title: "Conversa 2", updated_at: "2026-12-15T09:30:00Z" },
    ];

    beforeEach(async () => {
      vi.mocked(apiClient).mockResolvedValueOnce(
        new Response(JSON.stringify(conversations), { status: 200 })
      );
      renderChatList();
      await waitFor(() => {
        expect(screen.getByText("Conversa 1")).toBeInTheDocument();
      });
    });

    it("opens delete confirmation modal when delete button is clicked", async () => {
      const deleteButton = screen.getByRole("button", { name: /excluir conversa 1/i });
      act(() => {
        fireEvent.click(deleteButton);
      });

      await waitFor(() => {
        expect(screen.getByText(/excluir conversa\?/i)).toBeInTheDocument();
      });
      expect(screen.getByText(/o histórico será apagado/i)).toBeInTheDocument();
    });

    it("cancels delete when cancel button is clicked", async () => {
      const deleteButton = screen.getByRole("button", { name: /excluir conversa 1/i });
      act(() => {
        fireEvent.click(deleteButton);
      });

      await waitFor(() => {
        expect(screen.getByText(/excluir conversa\?/i)).toBeInTheDocument();
      });

      const cancelButton = screen.getByRole("button", { name: /cancelar/i });
      act(() => {
        fireEvent.click(cancelButton);
      });

      await waitFor(() => {
        expect(screen.queryByText(/excluir conversa\?/i)).not.toBeInTheDocument();
      });
      expect(vi.mocked(deleteConversation)).not.toHaveBeenCalled();
    });

    it("confirms delete and calls deleteConversation API", async () => {
      vi.mocked(deleteConversation).mockResolvedValueOnce(undefined);

      const deleteButton = screen.getByRole("button", { name: /excluir conversa 1/i });
      act(() => {
        fireEvent.click(deleteButton);
      });

      await waitFor(() => {
        expect(screen.getByText(/excluir conversa\?/i)).toBeInTheDocument();
      });

      const confirmButton = screen.getByRole("button", { name: /excluir$/i });
      await act(async () => {
        fireEvent.click(confirmButton);
      });

      // Allow mutation to process
      await new Promise((resolve) => setTimeout(resolve, 0));

      // TanStack Query calls mutationFn with (variables, { client, meta, mutationKey })
      expect(vi.mocked(deleteConversation)).toHaveBeenCalledWith("c1", expect.any(Object));
    });

    it("shows error when delete fails", async () => {
      vi.mocked(deleteConversation).mockRejectedValueOnce(new Error("Failed to delete"));

      const deleteButton = screen.getByRole("button", { name: /excluir conversa 1/i });
      act(() => {
        fireEvent.click(deleteButton);
      });

      await waitFor(() => {
        expect(screen.getByText(/excluir conversa\?/i)).toBeInTheDocument();
      });

      const confirmButton = screen.getByRole("button", { name: /excluir$/i });
      act(() => {
        fireEvent.click(confirmButton);
      });

      await waitFor(() => {
        expect(window.alert).toHaveBeenCalledWith(expect.stringContaining("Erro ao excluir"));
      });
    });
  });
});
