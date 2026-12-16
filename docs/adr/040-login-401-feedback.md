# ADR 040: Preserve feedback for rejected login credentials

## Status
Accepted (2026-12-15)

## Decision
- Keep the API client's global `auth:unauthorized` handling enabled by default for protected requests.
- Allow individual requests to suppress that event while still clearing the stored token on 401.
- Disable the event for `POST /api/auth/login`, so invalid credentials render the generic login alert instead of triggering the app-wide navigation/reload.

## Alternatives considered
- Change the app-wide unauthorized handler: rejected because protected API 401s must still clear the session and return the user to login.
- Match the login URL inside the generic API client: rejected because endpoint-specific behavior should be explicit at the request call site.

## Source
- Live regression evidence after PR #51: wrong credentials returned to the login page without visible feedback.
- Code trace: `apiClient` emitted `auth:unauthorized` for every 401; `App` handled it with a full-page navigation, unmounting `Login` before its error state was visible.
- ADR 003 (JWT auth), ADR 026 (frontend routing and user-facing error states), ADR 039 (login/logout flow).
- AI Engineering, Chip Huyen, cap. 10 (application UX); Designing Machine Learning Systems, Chip Huyen, cap. 11 (user experience).

## Trade-off accepted
The login endpoint still clears any token on a 401, but no global redirect event is dispatched; the login page can display its generic error. Other 401 responses retain the existing global behavior.

## Test/eval
- API-client test verifies a 401 can clear the token without dispatching the global event when explicitly disabled.
- App integration test uses a real 401 response and verifies the visible alert remains on `/login`.
- Run `npm run test -- --run` and `npm run build` in `frontend/`.

## Audit and cost impact
- Backend `auth_login` auditing is unchanged; no new endpoint or event is added.
- No model, tool, latency, or usage cost impact.

## Cut if short on time
None; visible credential failure is required for the stranger login path.
