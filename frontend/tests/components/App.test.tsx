/**
 * Component tests for `App` (`src/App.tsx`).
 *
 * Verifies route guards: /login renders Login; root redirects to /login
 * without a token; /chat/:id with no token redirects to login.
 *
 * `fetch` is mocked so ChatView's `fetchHistory` (SSE replay) never makes a
 * real network call — the test is not environment-dependent.
 */

import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import App from "../../src/App";
import { getToken, setToken, clearToken } from "../../src/api/client";

beforeEach(() => {
  clearToken();
});

afterEach(() => {
  clearToken();
  vi.unstubAllGlobals();
});

function renderAt(path: string) {
  window.history.pushState({}, "", path);
  return render(<App />);
}

/** Mock fetch to return an SSE stream that never resolves, so ChatView stays
 *  in its synchronous loading state and the test is not environment-dependent. */
function mockFetchHistoryPending() {
  const response = new Response(
    new ReadableStream({
      start() {
        // never enqueue / never close -> reader.read() never resolves
      },
    }),
    { status: 200, headers: { "content-type": "text/event-stream" } }
  );
  vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(response)));
}

describe("App", () => {
  it("renders the Login page at /login", () => {
    renderAt("/login");
    expect(screen.getByText(/entrar — trilha/i)).toBeInTheDocument();
  });

  it("redirects root to /login when there is no token", () => {
    renderAt("/");
    expect(getToken()).toBeNull();
    expect(screen.getByText(/entrar — trilha/i)).toBeInTheDocument();
  });

  it("redirects /chat/:id to /login when there is no token", () => {
    renderAt("/chat/abc-123");
    expect(screen.getByText(/entrar — trilha/i)).toBeInTheDocument();
  });

  it("redirects /conversations to /login when there is no token", () => {
    renderAt("/conversations");
    expect(screen.getByText(/entrar — trilha/i)).toBeInTheDocument();
  });

  it("renders a not-found page with a way back for unknown routes", () => {
    renderAt("/pagina-que-nao-existe");
    expect(
      screen.getByText(/página não encontrada — trilha/i)
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /voltar ao início/i })
    ).toHaveAttribute("href", "/");
  });

  it("renders the not-found page for unknown routes even with a token", () => {
    setToken("tok-123");
    renderAt("/rota/inexistente");
    expect(
      screen.getByText(/página não encontrada — trilha/i)
    ).toBeInTheDocument();
    expect(screen.queryByText(/entrar — trilha/i)).not.toBeInTheDocument();
  });

  it("shows a visible error after invalid login without triggering an auth redirect", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve(new Response(null, { status: 401 })))
    );

    renderAt("/login");
    fireEvent.change(screen.getByLabelText(/e-mail/i), {
      target: { value: "a@b.com" },
    });
    fireEvent.change(screen.getByLabelText(/senha/i), {
      target: { value: "wrong-password" },
    });
    fireEvent.click(screen.getByRole("button", { name: /entrar/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Email ou senha inválidos."
    );
    expect(screen.getByRole("button", { name: "Entrar" })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/login");
  });

  it("does not redirect to login at /chat/:id when a token is present", () => {
    mockFetchHistoryPending();
    setToken("tok-123");
    renderAt("/chat/abc-123");
    expect(getToken()).toBe("tok-123");
    // ChatView mounts under the token (synchronous loading state), not Login.
    expect(screen.queryByText(/entrar — trilha/i)).not.toBeInTheDocument();
    expect(screen.getByText(/carregando histórico/i)).toBeInTheDocument();
  });

  it("logs in to conversations, keeps the tab session on reload, and logs out", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(
          new Response(JSON.stringify({ access_token: "tok-123" }), {
            status: 200,
          })
        )
        .mockResolvedValueOnce(new Response(JSON.stringify([]), { status: 200 }))
        .mockResolvedValueOnce(new Response(JSON.stringify([]), { status: 200 }))
    );

    const app = renderAt("/login");
    fireEvent.change(screen.getByLabelText(/e-mail/i), {
      target: { value: "a@b.com" },
    });
    fireEvent.change(screen.getByLabelText(/senha/i), {
      target: { value: "senha123" },
    });
    fireEvent.click(screen.getByRole("button", { name: /entrar/i }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Sair" })).toBeInTheDocument();
    });
    expect(getToken()).toBe("tok-123");

    app.unmount();
    renderAt("/conversations");
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Sair" })).toBeInTheDocument();
    });
    expect(getToken()).toBe("tok-123");

    fireEvent.click(screen.getByRole("button", { name: "Sair" }));
    expect(getToken()).toBeNull();
    await waitFor(() => {
      expect(screen.getByText(/entrar — trilha/i)).toBeInTheDocument();
    });
  });
});
