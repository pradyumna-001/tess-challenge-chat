/**
 * Component tests for `ProtectedRoute` (`src/routes/ProtectedRoute.tsx`).
 *
 * Renders children only when a JWT is present in sessionStorage; otherwise
 * redirects to /login. All calls are synchronous — no network.
 */

import { describe, it, expect, beforeEach, afterEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";
import ProtectedRoute from "../../src/routes/ProtectedRoute";
import { getToken, setToken, clearToken } from "../../src/api/client";

beforeEach(() => {
  clearToken();
});

afterEach(() => {
  clearToken();
});

function renderWithRoutes(token: string | null) {
  if (token) setToken(token);
  else clearToken();

  return render(
    <MemoryRouter initialEntries={["/chat/1"]}>
      <Routes>
        <Route
          path="/chat/:id"
          element={
            <ProtectedRoute>
              <div data-testid="chat-content">Chat view</div>
            </ProtectedRoute>
          }
        />
        <Route path="/login" element={<div data-testid="login-content">Login</div>} />
      </Routes>
    </MemoryRouter>
  );
}

describe("ProtectedRoute", () => {
  it("renders children when a token is present", () => {
    renderWithRoutes("tok-123");
    expect(getToken()).toBe("tok-123");
    expect(screen.getByTestId("chat-content")).toBeInTheDocument();
    expect(screen.queryByTestId("login-content")).not.toBeInTheDocument();
  });

  it("redirects to /login when no token is present", () => {
    renderWithRoutes(null);
    expect(getToken()).toBeNull();
    expect(screen.getByTestId("login-content")).toBeInTheDocument();
    expect(screen.queryByTestId("chat-content")).not.toBeInTheDocument();
  });
});
