import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { apiClient, setToken, jsonBody } from "../api/client";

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
    <div style={{ padding: "2rem", maxWidth: "400px", margin: "0 auto" }}>
      <h1>Entrar — Trilha</h1>
      {error && <p role="alert" style={{ color: "#c00" }}>{error}</p>}
      <form onSubmit={handleLogin}>
        <div style={{ marginBottom: "1rem" }}>
          <label htmlFor="email">E-mail</label><br />
          <input
            id="email"
            type="email"
            name="email"
            required
            style={{ width: "100%", padding: "0.5rem" }}
          />
        </div>
        <div style={{ marginBottom: "1rem" }}>
          <label htmlFor="senha">Senha</label><br />
          <input
            id="senha"
            type="password"
            name="password"
            required
            style={{ width: "100%", padding: "0.5rem" }}
          />
        </div>
        <button type="submit" disabled={loading}>
          {loading ? "Entrando…" : "Entrar"}
        </button>
      </form>
      <p style={{ marginTop: "1rem", fontSize: "0.9rem" }}>
        Token é armazenado apenas na sessão da aba (sessionStorage).
      </p>
    </div>
  );
}
