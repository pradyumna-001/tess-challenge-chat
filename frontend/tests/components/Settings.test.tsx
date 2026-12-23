/**
 * Component tests for `Settings` connectors section (issue #46).
 * apiClient mocked; real QueryClient as in production.
 */

import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import Settings from "../../src/pages/Settings";
import { apiClient } from "../../src/api/client";

vi.mock("../../src/api/client", () => ({
  apiClient: vi.fn(),
}));

function renderSettings() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <Settings />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

function statusResponse(body: object) {
  return new Response(JSON.stringify(body), { status: 200 });
}

beforeEach(() => {
  vi.mocked(apiClient).mockClear();
});

describe("Settings connectors", () => {
  it("shows Connect when configured and not connected, redirects to consent", async () => {
    vi.mocked(apiClient)
      .mockResolvedValueOnce(
        statusResponse({
          provider: "google_drive",
          configured: true,
          connected: false,
        })
      )
      .mockResolvedValueOnce(
        statusResponse({ authorize_url: "https://accounts.google.com/o/oauth2/v2/auth?x=1" })
      );
    const hrefSpy = vi.fn();
    Object.defineProperty(window, "location", {
      value: { set href(v: string) { hrefSpy(v); } },
      writable: true,
    });

    renderSettings();
    const button = await screen.findByRole("button", {
      name: /Conectar Google Drive/i,
    });
    fireEvent.click(button);

    await waitFor(() =>
      expect(apiClient).toHaveBeenCalledWith(
        "/api/connectors/google-drive/authorize"
      )
    );
    await waitFor(() =>
      expect(hrefSpy).toHaveBeenCalledWith(
        "https://accounts.google.com/o/oauth2/v2/auth?x=1"
      )
    );
  });

  it("shows Revoke when connected and calls DELETE", async () => {
    vi.mocked(apiClient)
      .mockResolvedValueOnce(
        statusResponse({
          provider: "google_drive",
          configured: true,
          connected: true,
        })
      )
      .mockResolvedValueOnce(statusResponse({ revoked: true }))
      .mockResolvedValueOnce(
        statusResponse({
          provider: "google_drive",
          configured: true,
          connected: false,
        })
      );

    renderSettings();
    const button = await screen.findByRole("button", {
      name: /Revogar acesso ao Google Drive/i,
    });
    fireEvent.click(button);

    await waitFor(() =>
      expect(apiClient).toHaveBeenCalledWith("/api/connectors/google-drive", {
        method: "DELETE",
      })
    );
  });

  it("shows legible message and no button when not configured", async () => {
    vi.mocked(apiClient).mockResolvedValueOnce(
      statusResponse({
        provider: "google_drive",
        configured: false,
        connected: false,
      })
    );

    renderSettings();
    expect(
      await screen.findByText(/Não configurado neste servidor/i)
    ).toBeTruthy();
    expect(
      screen.queryByRole("button", { name: /Conectar Google Drive/i })
    ).toBeNull();
  });
});
