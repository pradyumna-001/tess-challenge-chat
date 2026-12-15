"""
Probe NVIDIA NIM endpoint for Trilha ADR 2 verification.

Reads NVIDIA_API_KEY / NVIDIA_BASE_URL / NVIDIA_MODEL from .env at repo root.
Tests:
  1. Text + tool calling (tool_choice="required") on nemotron-3.5-super-vl-120b-a12b
  2. Vision (image_url input) on the same model
  3. Real per-call usage (prompt_tokens / completion_tokens / total_tokens)
  4. Streaming with stream_options={"include_usage": True}

Never print the API key. Never commit .env.
"""

import asyncio
import os
import sys
from pathlib import Path

# Load .env from repo root (manual parse, no extra dependency)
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
PRIMARY_MODEL = env.get("NVIDIA_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b")
FALLBACK_MODEL = env.get("NVIDIA_FALLBACK_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b")

# Override primary model for this probe: we want to test the VL model specifically
PROBE_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"

if not NVIDIA_API_KEY:
    print("[FATAL] NVIDIA_API_KEY not set in .env", file=sys.stderr)
    sys.exit(1)

# Mask any accidental key echo
print(f"Base URL: {NVIDIA_BASE_URL}")
print(f"Probe model: {PROBE_MODEL}")
print(f"API key present: {bool(NVIDIA_API_KEY)} (prefix {NVIDIA_API_KEY[:8]}...)")
print()

from openai import (
    APIConnectionError,
    APITimeoutError,
    AsyncOpenAI,
    AuthenticationError,
    RateLimitError,
)

client = AsyncOpenAI(api_key=NVIDIA_API_KEY, base_url=NVIDIA_BASE_URL)


async def probe_text_tool_calling() -> dict:
    """Test 1: text + tool calling with tool_choice='required', streaming + usage."""
    print("=== Probe 1: Text + tool calling (streaming, include_usage) ===")
    result: dict = {"ok": False, "tool_calls": [], "usage": None, "error": None}

    tools = [
        {
            "type": "function",
            "function": {
                "name": "add",
                "description": "Add two numbers",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "a": {"type": "number"},
                        "b": {"type": "number"},
                    },
                    "required": ["a", "b"],
                },
            },
        }
    ]

    try:
        stream = await client.chat.completions.create(
            model=PROBE_MODEL,
            messages=[{"role": "user", "content": "What is 23 + 47?"}],
            tools=tools,
            tool_choice="required",
            stream=True,
            stream_options={"include_usage": True},
        )

        tool_calls: dict[int, dict] = {}
        usage = None
        content_chunks: list[str] = []

        async for chunk in stream:
            if getattr(chunk, "usage", None) is not None:
                usage = chunk.usage
            if chunk.choices and chunk.choices[0].delta:
                delta = chunk.choices[0].delta
                if delta.content:
                    content_chunks.append(delta.content)
                if delta.tool_calls:
                    for tc in delta.tool_calls:
                        entry = tool_calls.setdefault(
                            tc.index,
                            {"id": tc.id, "type": tc.type, "function": {"name": "", "arguments": ""}},
                        )
                        if tc.id:
                            entry["id"] = tc.id
                        if tc.function:
                            if tc.function.name:
                                entry["function"]["name"] = tc.function.name
                            if tc.function.arguments:
                                entry["function"]["arguments"] += tc.function.arguments

        result["ok"] = True
        result["tool_calls"] = list(tool_calls.values())
        result["usage"] = (
            {
                "prompt_tokens": getattr(usage, "prompt_tokens", None),
                "completion_tokens": getattr(usage, "completion_tokens", None),
                "total_tokens": getattr(usage, "total_tokens", None),
            }
            if usage
            else None
        )
        result["content"] = "".join(content_chunks)
        print(f"  tool_calls: {result['tool_calls']}")
        print(f"  usage: {result['usage']}")
        print(f"  content: {result['content'][:120]}")

    except AuthenticationError as e:
        result["error"] = f"AuthenticationError: {e}"
        print(f"  ERROR: {result['error']}")
    except (APIConnectionError, APITimeoutError, RateLimitError) as e:
        result["error"] = f"{e.__class__.__name__}: {e}"
        print(f"  ERROR: {result['error']}")
    except Exception as e:  # noqa: BLE001
        result["error"] = f"{e.__class__.__name__}: {e}"
        print(f"  ERROR: {result['error']}")

    print()
    return result


async def probe_vision() -> dict:
    """Test 2: vision input via base64 image_url on the VL model."""
    print("=== Probe 2: Vision (base64 image_url) ===")
    result: dict = {"ok": False, "content": None, "usage": None, "error": None}

    # Minimal 1x1 red pixel PNG (base64)
    RED_PIXEL_PNG_B64 = (
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
        "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    )

    try:
        resp = await client.chat.completions.create(
            model=PROBE_MODEL,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "What color is this image? Answer with just the color name."},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/png;base64,{RED_PIXEL_PNG_B64}"
                            },
                        },
                    ],
                }
            ],
            stream=True,
            stream_options={"include_usage": True},
        )

        content_chunks: list[str] = []
        usage = None
        async for chunk in resp:
            if getattr(chunk, "usage", None) is not None:
                usage = chunk.usage
            if chunk.choices and chunk.choices[0].delta:
                if chunk.choices[0].delta.content:
                    content_chunks.append(chunk.choices[0].delta.content)

        result["ok"] = True
        result["content"] = "".join(content_chunks)
        result["usage"] = (
            {
                "prompt_tokens": getattr(usage, "prompt_tokens", None),
                "completion_tokens": getattr(usage, "completion_tokens", None),
                "total_tokens": getattr(usage, "total_tokens", None),
            }
            if usage
            else None
        )
        print(f"  content: {result['content'][:200]}")
        print(f"  usage: {result['usage']}")

    except AuthenticationError as e:
        result["error"] = f"AuthenticationError: {e}"
        print(f"  ERROR: {result['error']}")
    except (APIConnectionError, APITimeoutError, RateLimitError) as e:
        result["error"] = f"{e.__class__.__name__}: {e}"
        print(f"  ERROR: {result['error']}")
    except Exception as e:  # noqa: BLE001
        result["error"] = f"{e.__class__.__name__}: {e}"
        print(f"  ERROR: {result['error']}")

    print()
    return result


async def main() -> None:
    print("NVIDIA NIM provider probe for Trilha ADR 2")
    print("=" * 50)
    print()

    await probe_text_tool_calling()
    await probe_vision()

    print("=" * 50)
    print("Probe complete.")


if __name__ == "__main__":
    asyncio.run(main())
