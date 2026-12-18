import { Link } from "react-router-dom";
import logoMark from "../assets/logo-mark.svg";

/**
 * Catch-all page for unknown routes (issue #24 stranger test).
 *
 * The SPA fallback serves index.html for every non-API path, so without
 * this route an unknown URL rendered a blank page. The link goes to "/",
 * which routes by session: /conversations with a token, /login without.
 */
export default function NotFound() {
  return (
    <main className="page page--centered">
      <section className="login-card" aria-labelledby="not-found-title">
        <img className="login-card__logo" src={logoMark} alt="" aria-hidden="true" width="72" height="72" />
        <h1 id="not-found-title" className="login-card__title">Página não encontrada — Trilha</h1>
        <p className="login-card__note">
          O endereço que você abriu não existe nesta trilha. Confira o link
          ou volte para o início.
        </p>
        <p className="login-card__switch">
          <Link to="/">Voltar ao início</Link>
        </p>
      </section>
    </main>
  );
}
