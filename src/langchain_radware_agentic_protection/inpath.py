"""Radware Agentic AI Protection - in-path helpers for LangChain.

In-path is configuration: point the chat model at the Radware proxy base URL
with the sk-rdwr key. Radware enforces Guardrails + Behavioral protection and
forwards to the LLM provider configured for your agent in the Radware portal.
Fail-closed by construction.

In-path is NOT OpenAI-only. The base URL ends in a provider segment -
`<host>/v1/<provider>` where provider is openai | anthropic | google | a custom
provider name. `protected_chat_openai()` builds a ChatOpenAI against the
`openai` segment (the common case); pass `provider=` to target another segment
and pair it with the chat model class that speaks that provider's API.

The default host is Radware's EU deployment,
https://api-agentic-eu.radwarecloud.com. Pass `host=` only for an account that
Radware serves from another deployment.

`protected_chat_openai()` builds a correctly-configured ChatOpenAI so users
don't hand-assemble the base URL (trailing slashes / double /v1 are the
classic footguns). Requires the `langchain-openai` package.
"""

from __future__ import annotations

import os
import re

DEFAULT_IN_PATH_HOST = "https://api-agentic-eu.radwarecloud.com"
BLOCK_ID = "chatcmpl-block"
BLOCK_TEXT_PREFIX = "Security block"


def resolve_base_url(host: str | None = None, provider: str = "openai") -> str:
    """`<host>/v1/<provider>` with trailing slashes trimmed and the provider
    segment sanitized - never append /v1 twice (shared rule across connectors)."""
    base = (host or DEFAULT_IN_PATH_HOST).strip().rstrip("/")
    if not base.lower().startswith("https://"):
        raise ValueError("Radware in-path host must be an https:// URL")
    provider = re.sub(r"[^A-Za-z0-9_-]", "", provider or "openai") or "openai"
    if re.search(r"/v1/[A-Za-z0-9_-]+$", base):
        return base                       # already a full base URL
    if re.search(r"/v1$", base):
        return f"{base}/{provider}"       # host ends in /v1 - just add provider
    return f"{base}/v1/{provider}"


def protected_chat_openai(
    model: str = "gpt-4o",
    api_key: str | None = None,
    api_key_env: str = "RADWARE_IN_PATH_API_KEY",
    host: str | None = None,
    provider: str = "openai",
    **chat_openai_kwargs,
):
    """A ChatOpenAI whose every call travels through Radware Agentic AI
    Protection. Use it anywhere a LangChain chat model is used (LCEL chains,
    create_agent, LangGraph nodes). Keep streaming off (the default) so every
    response is fully inspected before it reaches your application."""
    from langchain_openai import ChatOpenAI  # optional dependency

    key = api_key or os.environ.get(api_key_env, "")
    if not key:
        raise ValueError(
            f"No Radware in-path key: pass api_key= or set ${api_key_env}")
    return ChatOpenAI(
        model=model,
        api_key=key,
        base_url=resolve_base_url(host, provider),
        **chat_openai_kwargs,
    )


def is_blocked_message(message) -> bool:
    """True when an in-path response is a Radware block decision.

    A block arrives as a NORMAL completion (never an HTTP error): completion
    id `chatcmpl-block` and/or content starting with 'Security block'. Detect
    defensively across whichever metadata the client surfaces."""
    content = getattr(message, "content", "") or ""
    if isinstance(content, list):
        content = " ".join(
            (b.get("text", "") if isinstance(b, dict) else str(b)) for b in content)
    if content.strip().startswith(BLOCK_TEXT_PREFIX):
        return True
    for meta_attr in ("response_metadata", "additional_kwargs"):
        meta = getattr(message, meta_attr, None) or {}
        if isinstance(meta, dict) and BLOCK_ID in str(meta.get("id", "")):
            return True
    return BLOCK_ID in str(getattr(message, "id", ""))
