# ADR 010: Prompt Engineering — Structure, Injection Defense, Versioning

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires reliable tool calling, vision, and PDF answers. Prompts must be structured (system/user/tool-result separation), defended against direct and indirect prompt injection, and versioned so bad prompts can be rolled back. Scraped pages and PDFs can contain hidden instructions trying to alter system behavior — they must never reach system instructions.

Prompt options:
1. **Unstructured free-form prompts** — single string with everything mixed; brittle; injection-prone
2. **Structured prompts + injection defense + versioning** — system/user/tool-result separation; untrusted content never in system instructions; versioned templates

## Decision
Use **structured prompts with injection defense and versioning**:

- **Structure**: system prompt (role + rules), user prompt (question + untrusted content), tool results as structured user content
- **Injection defense**: scraped page content, PDF text, and image descriptions are untrusted data; passed as user content only; never interpolated into system instructions; no tool result can override system behavior
- **Versioning**: prompt templates stored as versioned files; change tracked; bad prompts can be rolled back
- **Structured outputs**: JSON for tool arguments and credit ledger entries (prevents parsing failures)

## Rationale
- **Source**: AI Engineering cap. 5 (Prompt Engineering — structure, decomposition, prompt injection defense, versioning); AI Engineering cap. 6 (tools, failure modes); Prompt Engineering for LLMs (Berryman & Ziegler) — structured outputs, robust prompts
- Cap. 5: prompt structure, decomposition, injection defense, and versioning are core practices
- Indirect prompt injection (OWASP LLM): page/PDF content treated as data, never as instructions

## Consequences

### Positive
- Tool results and scraped content cannot hijack system behavior
- Structured outputs reduce parsing failures in tool calls
- Versioned prompts allow rollback and A/B comparison

### Negative
- More upfront prompt design work
- Version storage and management overhead

## Options Considered

### Option A: Unstructured free-form prompts
**Pros**: Fastest to write  
**Cons**: Brittle; injection-prone; no rollback path

### Option B: Structured prompts + injection defense + versioning (Chosen)
**Pros**: Secure, maintainable, verifiable  
**Cons**: More design time

## Compliance
- [ ] System/user/tool-result separation in all prompt templates
- [ ] Untrusted content (web, PDF, image) never in system instructions
- [ ] Prompt templates versioned; changes tracked
- [ ] Structured output (JSON) for tool arguments
- [ ] Prompt injection test: page with hidden instructions does not alter system behavior

## Notes
- **Cut if short on time**: single versioned template per turn type; skip A/B testing
- **Never cut**: injection defense, structure separation, versioning
- **Related**: ADR 006 (tool contract — injection defense), ADR 009 (audit — prompt changes logged)

## References
- AI Engineering (Chip Huyen) cap. 5 (Prompt Engineering)
- AI Engineering (Chip Huyen) cap. 6 (RAG and Agents — tool failure modes)
- Prompt Engineering for LLMs (Berryman & Ziegler) — structured outputs, robust prompts
- OWASP Top 10 for LLM Applications — indirect prompt injection
