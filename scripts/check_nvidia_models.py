"""
Check available NVIDIA NIM models (embedding + chat).

Reads NVIDIA_API_KEY / NVIDIA_BASE_URL from .env at repo root.
Lists models available on the NVIDIA NIM endpoint, filtering for
embedding models and chat/completion models.

Never print the API key. Never commit .env.
"""

import asyncio
import os
import sys
from pathlib import Path

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


def load_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.exists():
        print(f"[FATAL] .env not found at {path}", file=sys.stderr)
        sys.exit(1)
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        env[key.strip()] = value.strip()
    return env


env = load_env(ENV_PATH)

NVIDIA_API_KEY = env.get("NVIDIA_API_KEY", "")
NVIDIA_BASE_URL = env.get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")

if not NVIDIA_API_KEY:
    print("[FATAL] NVIDIA_API_KEY not set in .env", file=sys.stderr)
    sys.exit(1)

print(f"Base URL: {NVIDIA_BASE_URL}")
print(f"API key present: {bool(NVIDIA_API_KEY)} (prefix {NVIDIA_API_KEY[:8]}...)")
print()

import httpx


async def main() -> None:
    # NVIDIA NIM models endpoint: GET /models
    models_url = f"{NVIDIA_BASE_URL.rstrip('/')}/models"

    headers = {
        "Authorization": f"Bearer {NVIDIA_API_KEY}",
        "Accept": "application/json",
    }

    async with httpx.AsyncClient(timeout=30.0) as client:
        try:
            resp = await client.get(models_url, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPStatusError as e:
            print(f"[ERROR] HTTP {e.response.status_code}: {e.response.text[:500]}")
            return
        except Exception as e:  # noqa: BLE001
            print(f"[ERROR] {e.__class__.__name__}: {e}")
            return

    models = data.get("data", [])
    if not models:
        print("No models returned.")
        return

    embedding_models: list[dict] = []
    chat_models: list[dict] = []
    other_models: list[dict] = []

    for m in models:
        model_id = m.get("id", "")
        model_type = m.get("type", "")
        owned_by = m.get("owned_by", "")
        lower_id = model_id.lower()

        if "embed" in lower_id or "embedding" in lower_id or "bge" in lower_id or "e5" in lower_id:
            embedding_models.append(m)
        elif "chat" in lower_id or "completion" in lower_id or "nemotron" in lower_id or "llama" in lower_id:
            chat_models.append(m)
        else:
            other_models.append(m)

    print("=" * 60)
    print("EMBEDDING MODELS")
    print("=" * 60)
    if embedding_models:
        for m in embedding_models:
            print(f"  - {m.get('id', '?')} (type={m.get('type', '?')}, owned_by={m.get('owned_by', '?')})")
    else:
        print("  (none found)")

    print()
    print("=" * 60)
    print("CHAT / COMPLETION MODELS")
    print("=" * 60)
    if chat_models:
        for m in chat_models:
            print(f"  - {m.get('id', '?')} (type={m.get('type', '?')}, owned_by={m.get('owned_by', '?')})")
    else:
        print("  (none found)")

    print()
    print("=" * 60)
    print("OTHER MODELS")
    print("=" * 60)
    if other_models:
        for m in other_models:
            print(f"  - {m.get('id', '?')} (type={m.get('type', '?')}, owned_by={m.get('owned_by', '?')})")
    else:
        print("  (none found)")

    print()
    print("=" * 60)
    print("RECOMMENDATION FOR EMBEDDING (ADR 022)")
    print("=" * 60)
    if embedding_models:
        print(f"  Primary candidate: {embedding_models[0].get('id', '?')}")
        print("  Verify: model returns embeddings array, dimensions, and usage tokens.")
    else:
        print("  No embedding models found via /models endpoint.")
        print("  May need to check NVIDIA build.nvidia.com catalog directly.")
        print("  Fallback: consider sentence-transformers (local) as option A.")

    print()
    print("Check complete.")


if __name__ == "__main__":
    asyncio.run(main())
