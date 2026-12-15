/**
 * Component tests for `App` (`src/App.tsx`).
 *
 * Verifies route guards: /login renders Login; root redirects to /login
 * without a token; /chat/:id with no token redirects to login.
 * `window.location.pathname` is set before each render to simulate the
 * initial URL. `apiClient`/`setToken` are not needed — App only reads
 * `getToken()` from sessionStorage.
 */

import { describe, it, expect, beforeEach, afterEach } from "vitest";
import { render, screen } from "@testing-library/react";
import App from "../../src/App";
import { getToken, setToken, clearToken } from "../../src/api/client";

beforeEach(() => {
  clearToken();
});

afterEach(() => {
  clearToken();
});

function renderAt(path: string) {
  window.history.pushState({}, "", path);
  return render(<App />);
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

  it("does not redirect to login at /chat/:id when a token is present", () => {
    setToken("tok-123");
    renderAt("/chat/abc-123");
    expect(getToken()).toBe("tok-123");
    // ChatView should render (history loading state), not Login.
    expect(screen.queryByText(/entrar — trilha/i)).not.toBeInTheDocument();
    expect(screen.getByText(/carregando histórico/i)).toBeInTheDocument();
  });
});
