import { Navigate } from "react-router-dom";
import { getToken } from "../api/client";

/**
 * ProtectedRoute renders `children` only when a JWT is present in
 * sessionStorage. Otherwise redirects to /login.
 *
 * This is a render-time guard: the token is read from sessionStorage on
 * every render. After login sets the token, the parent re-renders and the
 * route becomes accessible. After a 401 clears the token, the
 * `auth:unauthorized` event (handled in App.tsx) redirects to /login.
 */
export default function ProtectedRoute({
  children,
}: {
  children: React.ReactNode;
}) {
  const token = getToken();
  if (!token) {
    return <Navigate to="/login" replace={true} />;
  }
  return <>{children}</>;
}
