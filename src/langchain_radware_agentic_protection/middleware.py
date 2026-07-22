"""Radware Agentic AI Protection - out-of-path middleware for LangChain agents.

Attach to `create_agent(..., middleware=[RadwareAgenticProtection(...)])` and
every model call and tool execution of that agent is inspected by Radware:

- prompt stage   (before_model): latest user input + conversation context.
- response stage (after_model): the model's final text; a blocked response is
  REMOVED from state and replaced with the security message.
- tool stage     (wrap_tool_call): tool name + arguments are inspected BEFORE
  execution; a blocked call never runs - the agent receives a ToolMessage with
  the security message instead.

Works with any model provider (Anthropic, OpenAI, Bedrock, Ollama...) because
the model path is untouched. Do not combine with the in-path mode in the same
deployment - exactly one mode per deployment.
"""

from __future__ import annotations

import asyncio
import logging
import socket
from typing import Any, Callable

from langchain.agents.middleware import AgentMiddleware, hook_config

logger = logging.getLogger("langchain_radware_agentic_protection")

try:  # LangChain v1 re-exports; fall back to core for older minors
    from langchain.messages import AIMessage, RemoveMessage, ToolMessage
except ImportError:  # pragma: no cover
    from langchain_core.messages import AIMessage, RemoveMessage, ToolMessage

from .client import DigesterClient, Verdict, block_text

_MAX_CONTEXT_CHARS = 8000


def _text(content: object) -> str:
    """Flatten message content (str or content blocks) to text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text") or "")
        return "\n".join(p for p in parts if p)
    return "" if content is None else str(content)


def _split_conversation(messages: list) -> tuple[str, str]:
    """Return (latest user prompt, prior context) from agent state messages.

    Context includes prior turns, model responses, and tool results - the
    digester assesses intent better with history (skimping degrades detection).
    """
    prompt = ""
    prompt_idx = -1
    for i in range(len(messages) - 1, -1, -1):
        if getattr(messages[i], "type", "") == "human":
            prompt = _text(messages[i].content)
            prompt_idx = i
            break
    parts = []
    for i, msg in enumerate(messages):
        if i == prompt_idx:
            continue
        text = _text(getattr(msg, "content", ""))
        if text:
            parts.append(f"{getattr(msg, 'type', 'message')}: {text}")
    context = "\n".join(parts)
    return prompt, context[-_MAX_CONTEXT_CHARS:]


class RadwareAgenticProtection(AgentMiddleware):
    """Out-of-path enforcement middleware (AI Guardrails + Behavioral)."""

    def __init__(
        self,
        api_key: str | None = None,
        api_key_env: str = "RADWARE_OUT_OF_PATH_API_KEY",
        user_identifier: str | None = None,
        model_to_use: str = "gpt-4o",
        fail_mode: str = "close",
        timeout_s: float = 30.0,
        stages: tuple[str, ...] = ("prompt", "response", "tool"),
        endpoint: str | None = None,
        client: DigesterClient | None = None,
    ) -> None:
        super().__init__()
        kwargs: dict[str, Any] = dict(api_key=api_key, api_key_env=api_key_env,
                                      timeout_s=timeout_s, fail_mode=fail_mode)
        if endpoint:
            kwargs["endpoint"] = endpoint
        self.client = client or DigesterClient(**kwargs)
        unknown = set(stages) - {"prompt", "response", "tool"}
        if unknown:
            raise ValueError(f"unknown stages: {sorted(unknown)}")
        self.stages = tuple(stages)
        self.user_identifier = user_identifier or (
            "langchain-agent-" + socket.gethostname())
        self.model_to_use = model_to_use

    def _note_if_failed(self, verdict, stage: str) -> None:
        """Fail-open leaves inspection_failed set; the middleware is the only
        place a middleware user can observe it, so log loudly here."""
        if getattr(verdict, "inspection_failed", False):
            logger.warning(
                "Radware inspection failed at %s stage; fail-open allowed the "
                "interaction (agent=%s). %s", stage, self.user_identifier,
                verdict.failure or "")

    # -- prompt stage --------------------------------------------------------
    @hook_config(can_jump_to=["end"])
    def before_model(self, state, runtime) -> dict[str, Any] | None:
        if "prompt" not in self.stages:
            return None
        prompt, context = _split_conversation(state["messages"])
        if not prompt:
            return None
        verdict = self.client.inspect(
            UserPrompt=prompt, UserContext=context or None,
            ModelToUse=self.model_to_use, UserIdentifier=self.user_identifier)
        self._note_if_failed(verdict, "prompt")
        if verdict.is_blocked:
            return {"messages": [AIMessage(block_text(verdict, "request"))],
                    "jump_to": "end"}
        return None

    # -- response stage ------------------------------------------------------
    @hook_config(can_jump_to=["end"])
    def after_model(self, state, runtime) -> dict[str, Any] | None:
        if "response" not in self.stages:
            return None
        last = state["messages"][-1]
        if getattr(last, "type", "") != "ai":
            return None
        content = _text(last.content)
        # Inspect any user-facing text, even when a tool call is co-emitted
        # (the tool CALL itself is inspected at the tool stage; the prose is not).
        if not content:
            return None
        prompt, _ = _split_conversation(state["messages"][:-1])
        verdict = self.client.inspect(
            UserPrompt=prompt or "(no user prompt)",
            UserContext="LLM response to inspect: " + content,
            ModelToUse=self.model_to_use, UserIdentifier=self.user_identifier)
        self._note_if_failed(verdict, "response")
        if verdict.is_blocked:
            return {"messages": [RemoveMessage(id=last.id),
                                 AIMessage(block_text(verdict, "response"))],
                    "jump_to": "end"}
        return None

    # -- tool stage (behavioral) ----------------------------------------------
    def _inspect_tool_call(self, request):
        """Shared logic: inspect a tool call; return a blocking ToolMessage or
        None to allow. Used by both the sync and async tool hooks."""
        tool_call = getattr(request, "tool_call", None) or {}
        name = tool_call.get("name", "")
        args = tool_call.get("args", {}) or {}
        state = getattr(request, "state", None) or {}
        prompt, context = _split_conversation(state.get("messages", []))
        verdict = self.client.inspect(
            UserPrompt=prompt or f"Agent requested tool {name}",
            UserContext=context or None,
            ToolsInput=[self._tool_schema(request)], ToolName=name, ArgsInput=args,
            ModelToUse=self.model_to_use, UserIdentifier=self.user_identifier)
        self._note_if_failed(verdict, "tool")
        if verdict.is_blocked:
            return ToolMessage(content=block_text(verdict, "tool call"),
                               tool_call_id=tool_call.get("id", ""), status="error")
        return None

    def wrap_tool_call(
        self,
        request,
        handler: Callable[..., "ToolMessage | Any"],
    ):
        if "tool" not in self.stages:
            return handler(request)
        blocked = self._inspect_tool_call(request)
        return blocked if blocked is not None else handler(request)

    async def awrap_tool_call(
        self,
        request,
        handler: Callable[..., Any],
    ):
        """Async twin - REQUIRED: create_agent uses awrap_tool_call under
        ainvoke/astream (LangServe/FastAPI default). Without it the base class
        raises NotImplementedError and tool-stage enforcement never runs."""
        if "tool" not in self.stages:
            return await handler(request)
        blocked = await asyncio.to_thread(self._inspect_tool_call, request)
        return blocked if blocked is not None else await handler(request)

    @staticmethod
    def _tool_schema(request) -> dict[str, Any]:
        """Best-effort OpenAI-style schema of the tool about to run."""
        tool = getattr(request, "tool", None)
        tool_call = getattr(request, "tool_call", None) or {}
        name = tool_call.get("name", "") or getattr(tool, "name", "")
        description = getattr(tool, "description", "") or ""
        parameters: dict[str, Any] = {"type": "object", "properties": {}}
        try:
            schema = getattr(tool, "args_schema", None)
            if schema is not None and hasattr(schema, "model_json_schema"):
                parameters = schema.model_json_schema()
            elif isinstance(getattr(tool, "args", None), dict):
                parameters = {"type": "object", "properties": tool.args}
        except Exception:  # schema extraction must never break enforcement
            pass
        return {"type": "function",
                "function": {"name": name, "description": description,
                             "parameters": parameters}}
