"""Optional Anthropic LLM helper. Falls back cleanly when ANTHROPIC_API_KEY is unset."""

from __future__ import annotations

import os


def llm_available() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY", "").strip())


def maybe_rewrite(system_prompt: str, user_prompt: str, fallback: str, max_tokens: int = 300) -> tuple[str, str]:
    """Return (text, mode) where mode is 'anthropic' or 'template'.

    Never raises if the API key is missing, the optional SDK is not installed, or the call fails.
    """
    api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        return fallback, "template"
    try:
        import anthropic  # type: ignore[import-not-found]
    except ImportError:
        return fallback, "template"

    model = os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001")
    try:
        client = anthropic.Anthropic(api_key=api_key)
        resp = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}],
        )
        blocks = [b.text for b in resp.content if getattr(b, "type", "") == "text"]
        text = "\n".join(blocks).strip()
        return (text, "anthropic") if text else (fallback, "template")
    except Exception:  # noqa: BLE001
        return fallback, "template"
