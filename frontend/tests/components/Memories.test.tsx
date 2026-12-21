/**
 * Component tests for `Memories` (`src/pages/Memories.tsx`, issue #69).
 *
 * `apiClient` is mocked; `useNavigate` is mocked. A real
 * `QueryClient` is provided so TanStack Query works as in production.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import Memories from "../../src/pages/Memories";
import { apiClient } from "../../src/api/client";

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
}));

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: false, staleTime: Infinity },
  },
});

const SAMPLE = [
  {
    id: "m1",
    fact: "Usuário mora em Saquarema",
    category: "identity",
    entities: ["Saquarema"],
    confidence: 0.95,
    status: "active",
    source_conversation_id: "c1",
    source_message_id: "msg1",
    superseded_by_id: null,
    created_at: "2026-12-21T10:00:00Z",
    updated_at: "2026-12-21T10:00:00Z",
  },
];

beforeEach(() => {
  navigateMock.mockClear();
  vi.mocked(apiClient).mockClear();
  queryClient.clear();
  vi.spyOn(window, "alert").mockImplementation(() => {});
  vi.mocked(apiClient).mockResolvedValue(
    new Response(JSON.stringify(SAMPLE), { status: 200 })
  );
});

afterEach(() => {
  vi.restoreAllMocks();
});

function renderMemories() {
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/memories"]}>
        <Memories />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("Memories", () => {
  it("lists facts with provenance and active status", async () => {
    renderMemories();
    expect(
      await screen.findByText("Usuário mora em Saquarema")
    ).toBeInTheDocument();
    expect(screen.getByText(/Identidade/)).toBeInTheDocument();
    expect(screen.getByText(/Ativa/)).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /conversa de origem/i })
    ).toBeInTheDocument();
  });

  it("deletes one memory after confirmation", async () => {
    renderMemories();
    await screen.findByText("Usuário mora em Saquarema");

    // DELETE removes the fact; the refetch that follows returns [].
    vi.mocked(apiClient).mockImplementation(async (_url, init) => {
      if (init?.method === "DELETE") {
        return new Response(JSON.stringify({ deleted: true, id: "m1" }), {
          status: 200,
        });
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });
    fireEvent.click(
      screen.getByRole("button", { name: /apagar memória/i })
    );
    fireEvent.click(screen.getByRole("button", { name: /^apagar$/i }));

    await waitFor(() => {
      expect(vi.mocked(apiClient)).toHaveBeenCalledWith("/api/memories/m1", {
        method: "DELETE",
      });
    });
  });

  it("shows the empty state when nothing was learned", async () => {
    vi.mocked(apiClient).mockResolvedValue(
      new Response(JSON.stringify([]), { status: 200 })
    );
    renderMemories();
    expect(
      await screen.findByText(/nenhuma memória ainda/i)
    ).toBeInTheDocument();
  });
});
