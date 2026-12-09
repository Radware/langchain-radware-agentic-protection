"""Radware Agentic AI Protection for LangChain.

Two modes - use exactly ONE per deployment:

In-path (via the Radware proxy; provider segment selects openai | anthropic |
google | a custom provider):

    from langchain_radware_agentic_protection import protected_chat_openai
    model = protected_chat_openai(model="gpt-4o")   # key from $RADWARE_IN_PATH_API_KEY

Out-of-path (any provider; inspection around the untouched model path):

    from langchain.agents import create_agent
    from langchain_radware_agentic_protection import RadwareAgenticProtection
    agent = create_agent(model, tools, middleware=[RadwareAgenticProtection()])
"""

from .client import (DigesterClient, RadwareInspectionError, Verdict,
                     block_text, redact)
from .inpath import is_blocked_message, protected_chat_openai, resolve_base_url
from .middleware import RadwareAgenticProtection

__version__ = "0.1.2"
__all__ = [
    "DigesterClient",
    "RadwareAgenticProtection",
    "RadwareInspectionError",
    "Verdict",
    "block_text",
    "is_blocked_message",
    "protected_chat_openai",
    "redact",
    "resolve_base_url",
]
