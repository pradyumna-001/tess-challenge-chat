# ADR 041: Reactive chat draft and form submission

## Status
Accepted (2026-12-15)

## Decision
- Store the chat draft in React state and bind it to the message input. This makes the Send button re-evaluate its disabled state as the user types.
- Keep submission on the form's `onSubmit` path so clicking Send and pressing Enter use the same validation and send logic.
- Clear the draft after submission, guard against empty or concurrent submissions, and expose stream errors with an alert role.

## Alternatives considered
- Continue reading the input value through a ref: rejected because changing a DOM value alone does not trigger a React render to update the disabled button.
- Add a separate keyboard handler or force a render: rejected because the form already provides the semantic submit behavior and draft state is the source of truth.

## Source
- Issue #50 live evidence: typing never enabled Send; no request reached the SSE path.
- Code and failing regression: `ChatView` read `inputRef.current.value` while typing had no state update or render.
- ADR 020 (SSE contract), ADR 037 (frontend component-test pattern), ADR 038 (stream lifecycle).
- Designing Machine Learning Systems, Chip Huyen, cap. 11 (user experience consistency).

## Trade-off accepted
The draft is stored in component state and causes a render per edit; this is small for a single short message field and keeps input, button state, and submission consistent.

## Test/eval
- Component tests cover draft enabling, Enter submission, optimistic user message, token streaming through `done`, a second message, visible stream error, and history replay after switching conversations.
- Frontend suite: 41 tests; production build.
- Backend unit chat tests: 6 passed. Streaming integration tests could not start because the local Docker daemon/testcontainers endpoint was unavailable.
- Live public-link verification remains after deployment.

## Audit and cost impact
- No backend changes: existing `message_sent` and `message_completed` audit events, including failed stream status, remain on the send path.
- No model, tool, latency, or usage cost impact.

## Cut if short on time
None; the enabled send action is required for a functioning chat.
