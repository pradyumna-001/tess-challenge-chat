import { useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { apiClient, setToken, jsonBody } from "../api/client";
import logoMark from "../assets/logo-mark.svg";

/** bcrypt consumes at most 72 bytes; the backend rejects longer passwords. */
export const MAX_PASSWORD_BYTES = 72;

export function passwordByteLength(password: string): number {
  return new TextEncoder().encode(password).length;
}

/**
 * Mirror of the backend `_is_valid_email` (app/api/routes/auth.py):
 * non-empty, at most 255 chars, no spaces, split on the first "@" with a
 * non-empty local part and a domain containing a dot. The backend trims
 * and lowercases before validating, so the client does the same.
 */
export function isValidEmail(email: string): boolean {
  const value = email.trim().toLowerCase();
  if (!value || value.length > 255 || value.includes(" ")) return false;
  const at = value.indexOf("@");
  if (at === -1) return false;
  const local = value.slice(0, at);
  const domain = value.slice(at + 1);
  return Boolean(local && domain && domain.includes("."));
}

export interface RegisterFieldErrors {
  email?: string;
  password?: string;
  confirm?: string;
}

/**
 * Client-side validation mirroring POST /api/auth/register. Returns one
 * PT-BR message per invalid field; an empty object means the form may be
 * submitted. The confirmation is only flagged when a password was typed,
 * so an empty password reports a single, clear error.
 */
export function validateRegisterForm(
  email: string,
  password: string,
  confirm: string
): RegisterFieldErrors {
  const errors: RegisterFieldErrors = {};
  if (!isValidEmail(email)) {
    errors.email = "E-mail inválido. Use o formato nome@dominio.com.";
  }
  if (!password) {
    errors.password = "Informe uma senha.";
  } else if (passwordByteLength(password) > MAX_PASSWORD_BYTES) {
    errors.password = "A senha é longa demais (máximo de 72 bytes).";
  }
  if (password && confirm !== password) {
    errors.confirm = "As senhas não coincidem.";
  }
  return errors;
}

/** Map a backend 400 `detail` to the field it blames, when recognizable. */
function mapBackendFieldError(detail: string): RegisterFieldErrors | null {
  switch (detail) {
    case "invalid email":
      return { email: "E-mail inválido. Use o formato nome@dominio.com." };
    case "password required":
      return { password: "Informe uma senha." };
    case "password too long":
      return { password: "A senha é longa demais (máximo de 72 bytes)." };
    default:
      return null;
  }
}

async function readDetail(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    return typeof body.detail === "string" ? body.detail : "";
  } catch {
    return "";
  }
}

export default function Register() {
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [fieldErrors, setFieldErrors] = useState<RegisterFieldErrors>({});
  const [formError, setFormError] = useState("");
  const [emailTaken, setEmailTaken] = useState(false);
  const [accountCreated, setAccountCreated] = useState(false);
  const [loading, setLoading] = useState(false);
  // Ref guard (not just the `loading` state) so a second submit fired
  // before React re-renders cannot slip a duplicate register call through.
  const submittingRef = useRef(false);

  function clearFieldError(field: keyof RegisterFieldErrors) {
    setFieldErrors((prev) => ({ ...prev, [field]: undefined }));
  }

  async function handleRegister(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submittingRef.current) return;

    const errors = validateRegisterForm(email, password, confirm);
    setFieldErrors(errors);
    setFormError("");
    setEmailTaken(false);
    setAccountCreated(false);
    if (Object.keys(errors).length > 0) return;

    const normalizedEmail = email.trim().toLowerCase();
    submittingRef.current = true;
    setLoading(true);
    try {
      const response = await apiClient("/api/auth/register", {
        method: "POST",
        body: jsonBody({ email: normalizedEmail, password }),
        dispatchUnauthorizedEvent: false,
      });

      if (response.status === 409) {
        setEmailTaken(true);
        return;
      }

      if (response.status === 400) {
        const mapped = mapBackendFieldError(await readDetail(response));
        if (mapped) {
          setFieldErrors(mapped);
        } else {
          setFormError("Não foi possível criar a conta agora. Tente novamente.");
        }
        return;
      }

      if (!response.ok) {
        setFormError("Não foi possível criar a conta agora. Tente novamente.");
        return;
      }

      // 201: log in immediately with the same credentials so the new user
      // lands in /conversations without typing the password again.
      try {
        const loginResponse = await apiClient("/api/auth/login", {
          method: "POST",
          body: jsonBody({ email: normalizedEmail, password }),
          dispatchUnauthorizedEvent: false,
        });
        const data = loginResponse.ok ? await loginResponse.json() : null;
        if (data?.access_token) {
          setToken(data.access_token);
          navigate("/conversations", { replace: true });
          return;
        }
      } catch {
        // Fall through: the account exists, only the auto-login failed.
      }
      setAccountCreated(true);
    } catch {
      setFormError("Não foi possível conectar ao servidor. Tente novamente.");
    } finally {
      submittingRef.current = false;
      setLoading(false);
    }
  }

  return (
    <main className="page page--centered">
      <section className="login-card" aria-labelledby="register-title">
        <img className="login-card__logo" src={logoMark} alt="" aria-hidden="true" width="72" height="72" />
        <h1 id="register-title" className="login-card__title">Criar conta — Trilha</h1>

        {emailTaken && (
          <div role="alert" className="alert alert--error mb-4">
            <span>
              Este e-mail já está cadastrado. <Link to="/login">Entrar</Link>
            </span>
          </div>
        )}

        {accountCreated && (
          <div role="alert" className="alert alert--info mb-4">
            <span>
              Conta criada, mas não foi possível entrar automaticamente.{" "}
              <Link to="/login">Entrar</Link>
            </span>
          </div>
        )}

        {formError && (
          <div role="alert" className="alert alert--error mb-4">
            {formError}
          </div>
        )}

        <form onSubmit={handleRegister} noValidate>
          <div className="form-group">
            <label htmlFor="email" className="form-label">E-mail</label>
            <input
              id="email"
              type="email"
              name="email"
              required
              autoComplete="email"
              className={`form-input${fieldErrors.email ? " form-input--invalid" : ""}`}
              placeholder="seu@email.com"
              value={email}
              disabled={loading}
              aria-invalid={fieldErrors.email ? true : undefined}
              aria-describedby={fieldErrors.email ? "email-error" : undefined}
              onChange={(event) => {
                setEmail(event.target.value);
                clearFieldError("email");
              }}
            />
            {fieldErrors.email && (
              <p id="email-error" className="form-error">{fieldErrors.email}</p>
            )}
          </div>

          <div className="form-group">
            <label htmlFor="senha" className="form-label">Senha</label>
            <input
              id="senha"
              type="password"
              name="password"
              required
              autoComplete="new-password"
              className={`form-input${fieldErrors.password ? " form-input--invalid" : ""}`}
              placeholder="Crie uma senha"
              value={password}
              disabled={loading}
              aria-invalid={fieldErrors.password ? true : undefined}
              aria-describedby={fieldErrors.password ? "senha-error" : "senha-hint"}
              onChange={(event) => {
                setPassword(event.target.value);
                clearFieldError("password");
              }}
            />
            {!fieldErrors.password && (
              <p id="senha-hint" className="form-hint">
                Qualquer senha serve — máximo de 72 bytes (cerca de 72 caracteres).
              </p>
            )}
            {fieldErrors.password && (
              <p id="senha-error" className="form-error">{fieldErrors.password}</p>
            )}
          </div>

          <div className="form-group">
            <label htmlFor="confirmar-senha" className="form-label">Confirmar senha</label>
            <input
              id="confirmar-senha"
              type="password"
              name="confirm"
              required
              autoComplete="new-password"
              className={`form-input${fieldErrors.confirm ? " form-input--invalid" : ""}`}
              placeholder="Repita a senha"
              value={confirm}
              disabled={loading}
              aria-invalid={fieldErrors.confirm ? true : undefined}
              aria-describedby={fieldErrors.confirm ? "confirmar-senha-error" : undefined}
              onChange={(event) => {
                setConfirm(event.target.value);
                clearFieldError("confirm");
              }}
            />
            {fieldErrors.confirm && (
              <p id="confirmar-senha-error" className="form-error">{fieldErrors.confirm}</p>
            )}
          </div>

          <button type="submit" className="btn btn--primary w-full" disabled={loading}>
            {loading ? "Criando conta…" : "Criar conta"}
          </button>
        </form>

        <p className="login-card__switch">
          Já tem conta? <Link to="/login">Entrar</Link>
        </p>
      </section>
    </main>
  );
}
