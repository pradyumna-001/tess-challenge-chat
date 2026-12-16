## PR Review: feat(frontend): abort in-flight SSE stream on unmount/navigation and new sendMessage (issue #40)

Recommendation: Comment
Mode: standard
Criticality: P2 — contained feature logic / frontend UI (SSE stream lifecycle), no auth, payments, data writes, or deploy surface
Proof checked: tests run locally in an isolated worktree (34/34 pass), `vite build` passes, `tsc --noEmit` passes; PR body's embedded CI log is stale (see below)

### Summary
The PR wires `AbortController` through `useChat` so in-flight SSE streams are aborted on unmount/navigation and before each new `sendMessage`, with deliberate aborts handled silently (no error UI). `streamChat` already accepted a `signal` (client.ts:232-241) and forwards it to `fetch`, so the abort genuinely cancels the HTTP request. Logic, tests (7 new/updated), build, and typecheck all verified green in isolation. The only issue is a stale/self-contradicting proof log embedded in the PR body.

### Blockers
None.

### Major
None.

### Minor
- `PR body` — The "Verification" section embeds a test run showing "34 failed (34)" while the text immediately above claims "All 34 frontend tests pass". These contradict. I ran the suite on this exact branch in an isolated worktree: **34 passed (34)**, build passes, `tsc --noEmit` clean. The embedded log is stale (captured mid-development) and weakens the proof claim even though the acceptance criterion ("Tests + build pass") is genuinely met. Fix: replace the stale embedded log with the accurate result (34 pass) or remove it.

### Spec
- Behavior matches issue #40 as described in the PR body / ADR 038: abort on unmount/navigation, abort-and-replace on new `sendMessage`, silent deliberate abort. No behavior was added that wasn't requested. Spec source: PR body + `docs/adr/038-frontend-abortable-streams.md` (new). No gaps.

### Standards
- `docs/adr/038-frontend-abortable-streams.md` follows the CLAUDE.md §4 decision-memo format (Decisão / Alternativas consideradas / Fonte / Trade-off aceito / Como o avaliador percebe). No eslint/prettier config exists in `frontend/`, so no lint rules apply.
- Nit: `sendMessage`'s dependency array includes `isStreaming` (`[conversationId, isStreaming, abortStream]`) but `isStreaming` is no longer read inside the body (the old `if (isStreaming) return;` guard was removed). Harmless, but removes a stale closure and avoids unnecessary recreation if dropped.

### Tests and proof
- Ran `vitest run` on this branch in an isolated worktree: **6 files, 34 tests, all pass** (including the 7 `useChat` tests: streaming, error frame, abort-on-new-message, abort-on-unmount, silent abort, clearError).
- `vite build` passes; `tsc --noEmit` exit 0.
- `streamChat` is mocked in tests (no real network), consistent with the existing suite.
- Missing: no CI workflow run was observable from this repo checkout; proof is local-run only. The PR references a frontend vitest CI job (added in #41) but I could not confirm GitHub Actions status from here.
- The PR's embedded CI log is stale (shows 34 failed); disregard it.

### Security and blast radius
- No secrets, PII, or auth changes. Blast radius limited to the `useChat` hook and its consumers (chat UI). Each `sendMessage` now replaces rather than blocks a stale stream — the intended behavior change. AbortError is caught before any error UI, so navigation/unmount never surfaces a spurious error toast. Protected by the `abortControllerRef.current !== controller` guard so a superseded stream can never clobber state from a newer stream or write state after unmount.

### Questions
None that change the verdict. (CI status of the frontend vitest job would be nice to confirm but is not required to merge.)

### Praise
- Correct guard ordering: the stale-stream check (`abortControllerRef.current !== controller`) runs *before* processing each yielded event, so an aborted stream can't write state.
- `AbortError` is distinguished from real errors and handled silently — deliberate aborts don't set error state.
- Functional state updates (`setMessages(prev => ...)`) used throughout; no stale-closure state bugs.
- The previously-ignored "sendMessage while streaming" case is now explicitly tested (abort count, start count, new content renders).

### Smallest next action
Correct the stale embedded test log in the PR body so the "Verification" section matches reality (34 pass / build passes / tsc clean), then merge. No code changes required.

---

Draft only — I have not posted, approved, requested changes, or merged anything. Let me know if you'd like me to post this to the PR.