import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { apiClient, setToken, jsonBody } from "../api/client";
import logoMark from "../assets/logo-mark.svg";

export default function Login() {
  const navigate = useNavigate();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleLogin(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setLoading(true);

    const formData = new FormData(event.currentTarget);
    const email = formData.get("email") as string;
    const password = formData.get("password") as string;

    try {
      const response = await apiClient("/api/auth/login", {
        method: "POST",
        body: jsonBody({ email, password }),
        dispatchUnauthorizedEvent: false,
      });

      if (!response.ok) {
        setError("Email ou senha inválidos.");
        return;
      }

      const data = await response.json();
      if (data.access_token) {
        setToken(data.access_token);
        navigate("/conversations", { replace: true });
      } else {
        setError("Resposta inválida do servidor.");
      }
    } catch {
      setError("Não foi possível conectar ao servidor.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="page page--centered">
      <section className="login-card" aria-labelledby="login-title">
        <img className="login-card__logo" src={logoMark} alt="" aria-hidden="true" width="72" height="72" />
        <h1 id="login-title" className="login-card__title">Entrar — Trilha</h1>

        {error && (
          <div role="alert" className="alert alert--error mb-4">
            {error}
          </div>
        )}

        <form onSubmit={handleLogin} noValidate>
          <div className="form-group">
            <label htmlFor="email" className="form-label">E-mail</label>
            <input
              id="email"
              type="email"
              name="email"
              required
              autoComplete="email"
              className="form-input"
              placeholder="seu@email.com"
            />
          </div>

          <div className="form-group">
            <label htmlFor="senha" className="form-label">Senha</label>
            <input
              id="senha"
              type="password"
              name="password"
              required
              autoComplete="current-password"
              className="form-input"
              placeholder="Sua senha"
            />
          </div>

          <button type="submit" className="btn btn--primary w-full" disabled={loading}>
            {loading ? "Entrando…" : "Entrar"}
          </button>
        </form>

        <p className="login-card__switch">
          Não tem conta? <Link to="/register">Criar conta</Link>
        </p>

        <p className="login-card__note">
          Token é armazenado apenas na sessão da aba (sessionStorage).
        </p>
      </section>
    </main>
  );
}