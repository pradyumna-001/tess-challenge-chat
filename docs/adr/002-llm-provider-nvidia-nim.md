# ADR 002: LLM Provider — NVIDIA NIM + nemotron-3.5-super-vl-120b-a12b

## Status
Accepted (2026-12-14)

## Context
Tess challenge requires: tools with internet/web scraping (tool calling), images/vision, PDFs, and a credit/token cap with real consumption accounting (not a fake UI number). The LLM provider must return real `usage` (prompt/completion/total tokens) per call.

finAgent (Gabriel's main project) uses NVIDIA NIM via `AsyncOpenAI` at `https://integrate.api.nvidia.com/v1`. finAgent's current primary model `nvidia/nemotron-3-ultra-550b-a55b` is **text-only** (Input Type(s): Text, Format: String) and fails the mandatory vision requirement — it cannot be Trilha's sole model, nor a fallback for image turns.

Provider options:
1. **NVIDIA NIM + nemotron-3.5-super-vl-120b-a12b** — VLM, tool calling, 1M context, OpenAI-compatible, free tier (~1,000–5,000 credits, ~40 RPM)
2. **OpenAI (gpt-4o-mini / gpt-4o)** — tool calling + vision mature, usage per call; per-call cost can add up
3. **Anthropic Claude (Sonnet / Haiku)** — strong vision/tools, usage per call; different API surface
4. **Google Gemini (1.5 / 2.0)** — strong vision, large context, free tier; OpenAI-compatible endpoint available as emergency fallback
5. **Local/self-hosted (Ollama)** — free, no per-call cost; tool calling + vision reliability varies; real usage accounting harder

## Decision
Use **NVIDIA NIM** (`https://integrate.api.nvidia.com/v1`) via `AsyncOpenAI`, matching finAgent's client pattern.

- **Primary model**: `nvidia/nemotron-3.5-super-vl-120b-a12b` (vision-language, tool calling, 1M context)
- **Fallback**: another NIM VLM that supports tool calling (e.g., `meta/llama-4-scout-17b-16e-instruct`) — `nemotron-3-ultra-550b-a55b` is text-only and cannot serve as fallback for image turns
- **Emergency swap**: `NVIDIA_MODEL` env var can point to Google Gemini's OpenAI-compatible endpoint without code change

Configuration:
```python
NVIDIA_API_KEY: str            # never committed
NVIDIA_BASE_URL: str = "https://integrate.api.nvidia.com/v1"
NVIDIA_MODEL: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
NVIDIA_FALLBACK_MODEL: str = "<another NIM VLM with tool calling>"
```

Client pattern (finAgent `app/services/llm.py`):
- `AsyncOpenAI(api_key=..., base_url=...)`
- `chat.completions.create(model=..., messages=..., tools=..., stream=True, stream_options={"include_usage": True})`
- Guard `if chunk.choices:` before indexing `chunk.choices[0].delta` (final usage chunk has `choices=[]`)

## Rationale
- **Source**: NVIDIA model pages (build.nvidia.com/nvidia/nemotron-3.5-super-vl-120b-a12b; /nemotron-3-ultra-550b-a55b); NVIDIA NIM docs (tool calling + MCP, multimodal input); AI Engineering caps. 4 and 9 (model selection, cost/latency); finAgent `app/services/llm.py` and `app/core/config.py`
- `nemotron-3.5-super-vl-120b-a12b` supports **Text, Image, Video** input; documents as page images; tool calling via OpenAI-compatible `tools`/`tool_choice`; real `usage` per call (non-streaming and streaming with `stream_options`)
- `nemotron-3-ultra-550b-a55b` is text-only — rejected (fails mandatory vision)
- Single provider + model = one SDK, one env config, simpler integration

## Consequences

### Positive
- Tool calling, vision, and real per-call token usage on one OpenAI-compatible endpoint
- Matches finAgent code pattern (`AsyncOpenAI`, fallback structure, `pydantic-settings`)
- Free-tier viable for the evaluation window (max one week after delivery)

### Negative
- NVIDIA NIM free-tier ~40 RPM and 1,000–5,000 credits could exhaust under evaluator traffic
- PDFs not ingested natively — backend must preprocess (extract text with `pypdf`/`pymupdf`, render pages to images for scanned/visual PDFs)

### Risk
- Quota exhaustion or 429s during evaluation; mitigated by env-var model swap to Gemini and real usage accounting so the credit cap degrades gracefully instead of failing silently

## Verification (probes run, scripts/test_nvidia_provider.py)
- **Probe 1 — tool calling**: `add` function invoked with `{"a":23,"b":47}`, streamed `tool_calls` deltas, real `usage` (`prompt_tokens=296, completion_tokens=154, total_tokens=450`)
- **Probe 2 — vision**: base64 `data:image/png;base64,...` accepted, model responded, real `usage` (`total_tokens=434`)
- **Probe 3 — streaming + usage**: final chunk emits `chunk.usage` with `choices=[]` (guard `if chunk.choices` before indexing)

## Options Considered

### Option A: NVIDIA NIM + nemotron-3.5-super-vl-120b-a12b (Chosen)
**Pros**: VLM + tool calling + real usage; OpenAI-compatible; matches finAgent; free tier  
**Cons**: ~40 RPM quota; PDF preprocessing required

### Option B: OpenAI (gpt-4o-mini / gpt-4o)
**Pros**: Mature tool calling + vision; usage per call  
**Cons**: Per-call cost can add up; different base URL/key than finAgent

### Option C: Anthropic Claude (Sonnet / Haiku)
**Pros**: Strong vision/tools; usage per call  
**Cons**: Different API surface to adapt in LangGraph

### Option D: Google Gemini (1.5 / 2.0)
**Pros**: Strong vision; large context; free tier; OpenAI-compatible endpoint  
**Cons**: Tool-calling ecosystem slightly different; kept as emergency fallback

### Option E: nemotron-3-ultra-550b-a55b (finAgent's current)
**Pros**: Already in finAgent config  
**Cons**: **Text-only — fails mandatory vision requirement**; rejected

## Compliance
- [ ] `scripts/test_nvidia_provider.py` passes tool calling + vision + usage probes
- [ ] `NVIDIA_API_KEY` never in repo, README, logs, or vídeo
- [ ] Credit ledger records real `prompt_tokens`/`completion_tokens`/`total_tokens` per call (no estimation)
- [ ] Cap blocks/degrades on exhaustion and emits `credit_cap_reached`

## Notes
- **PDF strategy**: extract text per page; render pages to PNG/JPEG (`pypdfium2`) for scanned/visual PDFs; supply page images + accompanying text to the VLM (per NIM model card: "Documents can be supplied as page images with accompanying text")
- **Fallback for image turns**: must be a VLM that also supports function calling — `nemotron-3-ultra-550b-a55b` cannot fill this role
- **Related**: ADR 001 (stack), ADR 003 (auth)

## References
- https://build.nvidia.com/nvidia/nemotron-3.5-super-vl-120b-a12b (model page)
- https://build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b (model page — text-only, rejected)
- https://docs.nvidia.com/nim/large-language-models/advanced-use-cases/tool-calling-and-mcp
- https://docs.nvidia.com/nim/large-language-models/advanced-use-cases/multimodal-input
- AI Engineering (Chip Huyen) cap. 4 (Evaluate AI Systems), cap. 9 (Inference Optimization)
