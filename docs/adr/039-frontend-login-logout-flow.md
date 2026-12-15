# ADR 039: Frontend login redirect and logout

## Status
Accepted (2026-12-15)

## Decision
- On successful login, navigate directly to `/conversations` instead of `/`. The root route's redirect depends on the token read by `App`, which is outside the nested router and is not guaranteed to re-render when login only changes the router location.
- Protect `/conversations` with the existing `ProtectedRoute`, matching the chat view's auth guard.
- Show login failures as an accessible alert, and retain the generic credential message for rejected credentials.
- Add a logout control to the conversation list and chat view. Logout clears the `sessionStorage` token and React Query cache, then replaces the current route with `/login`.

## Alternatives considered
- Continue navigating to `/` and rely on the root redirect: rejected because it can read stale auth state and strand the user at login.
- Keep logout hidden/manual: rejected because an authenticated visitor needs a visible way to end the tab session.
- Add a backend logout endpoint: not needed for this JWT/sessionStorage flow; removing the client token ends this browser-tab session, while the existing token expiry remains unchanged.

## Source
- Issue #49 observations and acceptance criteria.
- ADR 003 (JWT auth), ADR 026 (React Router and user-facing error states), ADR 035 (sessionStorage behavior).
- AI Engineering, Chip Huyen, cap. 10 (user feedback and application UX); Designing Machine Learning Systems, Chip Huyen, cap. 11 (user experience).
- Building Secure and Reliable Systems is not present in `books/`; the auth mechanism is unchanged, and this fix follows the existing auth ADRs.

## Trade-off accepted
Logout clears browser-side access and cached private data but does not revoke a copied JWT before its existing expiry.

## Test/eval
- Frontend tests verify direct navigation after successful login, visible generic login failure, session survival across reload, and logout returning to `/login`.
- Run `npm run test -- --run` and `npm run build` in `frontend/`.
- Validation result: all 36 frontend tests passed and the production build succeeded.

## Audit and cost impact
- `auth_login` remains unchanged. Logout is client-side only and creates no server audit event.
- No model, tool, latency, or usage cost impact.

## Cut if short on time
None; the redirect, error feedback, and logout affordance are all in scope for issue #49.
