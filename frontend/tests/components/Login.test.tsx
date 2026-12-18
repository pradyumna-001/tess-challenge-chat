/**
 * Component tests for `Login` (`src/pages/Login.tsx`).
 *
 * `apiClient`, `setToken` and `react-router-dom`'s `useNavigate` are mocked,
 * so no network or real navigation happens. Renders are wrapped in
 * `MemoryRouter` because the page links to `/register` (issue #113).
 */

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, act } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import Login from "../../src/pages/Login";
import { apiClient, setToken } from "../../src/api/client";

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
  setToken: vi.fn(),
  jsonBody: vi.fn(() => "{}"),
}));

beforeEach(() => {
  navigateMock.mockClear();
  vi.mocked(apiClient).mockClear();
  vi.mocked(setToken).mockClear();
  sessionStorage.removeItem("trilha_token");
});

afterEach(() => {
  sessionStorage.removeItem("trilha_token");
});

function renderLogin() {
  return render(
    <MemoryRouter>
      <Login />
    </MemoryRouter>
  );
}

describe("Login", () => {
  it("stores the token and navigates to the conversation list on successful login", async () => {
    vi.mocked(apiClient).mockResolvedValueOnce(
      new Response(JSON.stringify({ access_token: "tok-123" }), {
        status: 200,
      })
    );

    renderLogin();

    fireEvent.change(screen.getByLabelText(/e-mail/i), {
      target: { value: "a@b.com" },
    });
    fireEvent.change(screen.getByLabelText(/senha/i), {
      target: { value: "senha123" },
    });
    fireEvent.click(screen.getByRole("button", { name: /entrar/i }));

    await act(async () => {
      // flush the async login flow
    });

    expect(vi.mocked(apiClient)).toHaveBeenCalledTimes(1);
    const call = vi.mocked(apiClient).mock.calls[0];
    expect(call[0]).toBe("/api/auth/login");
    expect(call[1].method).toBe("POST");
    expect(vi.mocked(setToken)).toHaveBeenCalledWith("tok-123");
    expect(navigateMock).toHaveBeenCalledWith("/conversations", { replace: true });
  });

  it("shows an error when credentials are invalid (401)", async () => {
    vi.mocked(apiClient).mockResolvedValueOnce(new Response(null, { status: 401 }));

    renderLogin();

    fireEvent.change(screen.getByLabelText(/e-mail/i), {
      target: { value: "a@b.com" },
    });
    fireEvent.change(screen.getByLabelText(/senha/i), {
      target: { value: "senha123" },
    });
    fireEvent.click(screen.getByRole("button", { name: /entrar/i }));

    await act(async () => {
      // flush
    });

    expect(screen.getByText(/email ou senha inválidos/i)).toBeInTheDocument();
    expect(vi.mocked(setToken)).not.toHaveBeenCalled();
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("shows a connection error when the API call fails", async () => {
    vi.mocked(apiClient).mockRejectedValueOnce(new Error("network down"));

    renderLogin();

    fireEvent.change(screen.getByLabelText(/e-mail/i), {
      target: { value: "a@b.com" },
    });
    fireEvent.change(screen.getByLabelText(/senha/i), {
      target: { value: "senha123" },
    });
    fireEvent.click(screen.getByRole("button", { name: /entrar/i }));

    await act(async () => {
      // flush
    });

    expect(screen.getByText(/não foi possível conectar/i)).toBeInTheDocument();
  });

  it("offers a path to account creation (issue #113)", () => {
    renderLogin();

    expect(screen.getByRole("link", { name: /criar conta/i })).toHaveAttribute(
      "href",
      "/register"
    );
  });
});
