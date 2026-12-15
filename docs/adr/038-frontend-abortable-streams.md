## [2026-12-15] Frontend: abortable useChat streams on unmount/navigation and new message

- **Decisão**: `AbortController.signal` threaded through `apiClient` → `fetch`; `useChat` holds controller in `useRef`, aborts on unmount and before each new `sendMessage`; `AbortError` handled silently (`isStreaming → false`, no error UI)
- **Alternativas consideradas**: `reader.releaseLock()`/`reader.cancel()` from `parseSSEStream` (insufficient alone — doesn't reject pending `read()` or cancel HTTP request); both A+B (no added client benefit)
- **Fonte**: Web fetch/AbortController standard; ADR 026 (frontend stack); ADR 037 (test conventions); CLAUDE.md §3 (decision memo format)
- **Trade-off aceito**: server keeps generating until disconnect detected (inherent to SSE); client-side stale stream never blocks new messages; minimal diff (~50 lines)
- **Como o avaliador percebe**: switching conversations mid-stream doesn't leave "Digitando…" stuck; new message sends immediately; no error toast on navigation abort
