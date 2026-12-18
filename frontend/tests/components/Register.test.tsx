/**
 * Component tests for `Register` (`src/pages/Register.tsx`, issue #113).
 *
 * `apiClient`, `setToken` and `react-router-dom`'s `useNavigate` are mocked,
 * so no network or real navigation happens. `jsonBody` keeps its real
 * serialization so payloads can be asserted. Renders are wrapped in
 * `MemoryRouter` because the page links back to `/login`.
 */

import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, act, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import Register, {
  isValidEmail,
  validateRegisterForm,
} from "../../src/pages/Register";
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
  jsonBody: vi.fn((data: unknown) => JSON.stringify(data)),
}));

beforeEach(() => {
  navigateMock.mockClear();
  vi.mocked(apiClient).mockReset();
  vi.mocked(setToken).mockClear();
});

function renderRegister() {
  return render(
    <MemoryRouter>
      <Register />
    </MemoryRouter>
  );
}

function fillForm(email: string, password: string, confirm: string) {
  fireEvent.change(screen.getByLabelText("E-mail"), { target: { value: email } });
  fireEvent.change(screen.getByLabelText("Senha"), { target: { value: password } });
  fireEvent.change(screen.getByLabelText("Confirmar senha"), {
    target: { value: confirm },
  });
}

async function submit() {
  fireEvent.click(screen.getByRole("button", { name: /criar conta/i }));
  await act(async () => {
    // flush the async register/login flow
  });
}

describe("Register", () => {
  it("registers, logs in automatically and lands in /conversations", async () => {
    vi.mocked(apiClient)
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ user: { id: "u1" } }), { status: 201 })
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ access_token: "tok-456" }), { status: 200 })
      );

    renderRegister();
    fillForm(" Novo@Exemplo.com ", "senha123", "senha123");
    await submit();

    expect(vi.mocked(apiClient)).toHaveBeenCalledTimes(2);
    const [registerCall, loginCall] = vi.mocked(apiClient).mock.calls;
    expect(registerCall[0]).toBe("/api/auth/register");
    expect(registerCall[1].method).toBe("POST");
    expect(JSON.parse(registerCall[1].body as string)).toEqual({
      email: "novo@exemplo.com",
      password: "senha123",
    });
    expect(loginCall[0]).toBe("/api/auth/login");
    expect(JSON.parse(loginCall[1].body as string)).toEqual({
      email: "novo@exemplo.com",
      password: "senha123",
    });
    expect(vi.mocked(setToken)).toHaveBeenCalledWith("tok-456");
    expect(navigateMock).toHaveBeenCalledWith("/conversations", { replace: true });
  });

  it("shows the 409 message with a path to login when the email is taken", async () => {
    vi.mocked(apiClient).mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "email already registered" }), {
        status: 409,
      })
    );

    renderRegister();
    fillForm("a@b.com", "senha123", "senha123");
    await submit();

    expect(screen.getByText(/este e-mail já está cadastrado/i)).toBeInTheDocument();
    // Scoped to the alert: the page also has a standing "Entrar" link below.
    expect(
      within(screen.getByRole("alert")).getByRole("link", { name: /entrar/i })
    ).toHaveAttribute("href", "/login");
    expect(vi.mocked(apiClient)).toHaveBeenCalledTimes(1);
    expect(vi.mocked(setToken)).not.toHaveBeenCalled();
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("blocks divergent confirmation on the client without calling the API", async () => {
    renderRegister();
    fillForm("a@b.com", "senha123", "outra456");
    await submit();

    expect(screen.getByText(/as senhas não coincidem/i)).toBeInTheDocument();
    expect(vi.mocked(apiClient)).not.toHaveBeenCalled();
  });

  it("rejects an email without a dot in the domain without calling the API", async () => {
    renderRegister();
    fillForm("a@b", "senha123", "senha123");
    await submit();

    expect(screen.getByText(/e-mail inválido/i)).toBeInTheDocument();
    expect(vi.mocked(apiClient)).not.toHaveBeenCalled();
  });

  it("rejects an empty password without calling the API", async () => {
    renderRegister();
    fillForm("a@b.com", "", "");
    await submit();

    expect(screen.getByText(/informe uma senha/i)).toBeInTheDocument();
    expect(screen.queryByText(/não coincidem/i)).not.toBeInTheDocument();
    expect(vi.mocked(apiClient)).not.toHaveBeenCalled();
  });

  it("rejects a password over 72 bytes, counting multibyte characters", async () => {
    renderRegister();
    fillForm("a@b.com", "á".repeat(37), "á".repeat(37)); // 74 UTF-8 bytes
    await submit();

    expect(screen.getByText(/senha é longa demais/i)).toBeInTheDocument();
    expect(vi.mocked(apiClient)).not.toHaveBeenCalled();
  });

  it("accepts a password of exactly 72 bytes", async () => {
    vi.mocked(apiClient)
      .mockResolvedValueOnce(new Response("{}", { status: 201 }))
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ access_token: "tok-72" }), { status: 200 })
      );

    renderRegister();
    fillForm("a@b.com", "a".repeat(72), "a".repeat(72));
    await submit();

    expect(vi.mocked(apiClient)).toHaveBeenCalledTimes(2);
    expect(navigateMock).toHaveBeenCalledWith("/conversations", { replace: true });
  });

  it("maps a backend 400 to the blamed field message", async () => {
    vi.mocked(apiClient).mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "password too long" }), {
        status: 400,
      })
    );

    renderRegister();
    fillForm("a@b.com", "senha123", "senha123");
    await submit();

    expect(screen.getByText(/senha é longa demais/i)).toBeInTheDocument();
    expect(vi.mocked(apiClient)).toHaveBeenCalledTimes(1);
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("shows a generic retryable message on network failure", async () => {
    vi.mocked(apiClient).mockRejectedValueOnce(new Error("network down"));

    renderRegister();
    fillForm("a@b.com", "senha123", "senha123");
    await submit();

    expect(
      screen.getByText(/não foi possível conectar ao servidor\. tente novamente/i)
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /criar conta/i })).toBeEnabled();
  });

  it("reports the created account when the automatic login fails", async () => {
    vi.mocked(apiClient)
      .mockResolvedValueOnce(new Response("{}", { status: 201 }))
      .mockResolvedValueOnce(new Response(null, { status: 401 }));

    renderRegister();
    fillForm("a@b.com", "senha123", "senha123");
    await submit();

    expect(
      screen.getByText(/conta criada, mas não foi possível entrar automaticamente/i)
    ).toBeInTheDocument();
    expect(
      within(screen.getByRole("alert")).getByRole("link", { name: /entrar/i })
    ).toHaveAttribute("href", "/login");
    expect(vi.mocked(setToken)).not.toHaveBeenCalled();
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("ignores a second submit while the first is in flight", async () => {
    vi.mocked(apiClient).mockImplementation(
      () => new Promise<Response>(() => {})
    );

    const { container } = renderRegister();
    fillForm("a@b.com", "senha123", "senha123");

    const form = container.querySelector("form")!;
    await act(async () => {
      fireEvent.submit(form);
    });
    expect(screen.getByRole("button", { name: /criando conta/i })).toBeDisabled();

    await act(async () => {
      fireEvent.submit(form);
    });
    expect(vi.mocked(apiClient)).toHaveBeenCalledTimes(1);
  });

  it("shows the password rule up front with legible placeholders", () => {
    renderRegister();
    expect(
      screen.getByText(/qualquer senha serve — máximo de 72 bytes/i)
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Senha")).toHaveAttribute(
      "placeholder",
      "Crie uma senha"
    );
    expect(screen.getByLabelText("Confirmar senha")).toHaveAttribute(
      "placeholder",
      "Repita a senha"
    );
  });

  it("links back to the login page", () => {
    renderRegister();
    expect(screen.getByRole("link", { name: /entrar/i })).toHaveAttribute(
      "href",
      "/login"
    );
  });
});

describe("isValidEmail (backend mirror)", () => {
  it("accepts the shapes the backend accepts", () => {
    expect(isValidEmail("a@b.com")).toBe(true);
    expect(isValidEmail("  A@B.COM ")).toBe(true);
    // Backend splits on the first "@": domain "b@c.com" contains a dot.
    expect(isValidEmail("a@b@c.com")).toBe(true);
  });

  it("rejects the shapes the backend rejects", () => {
    expect(isValidEmail("")).toBe(false);
    expect(isValidEmail("a@b")).toBe(false);
    expect(isValidEmail("sem-arroba.com")).toBe(false);
    expect(isValidEmail("@b.com")).toBe(false);
    expect(isValidEmail("a@")).toBe(false);
    expect(isValidEmail("a b@c.com")).toBe(false);
    expect(isValidEmail(`${"a".repeat(250)}@b.com`)).toBe(false); // 256 chars
  });
});

describe("validateRegisterForm", () => {
  it("returns no errors for a valid form", () => {
    expect(validateRegisterForm("a@b.com", "senha123", "senha123")).toEqual({});
  });

  it("flags only the password when it is empty, even with a filled confirmation", () => {
    const errors = validateRegisterForm("a@b.com", "", "algo");
    expect(errors.password).toBeDefined();
    expect(errors.confirm).toBeUndefined();
  });
});
