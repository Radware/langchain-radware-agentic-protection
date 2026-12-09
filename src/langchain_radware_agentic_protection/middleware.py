"""Radware Agentic AI Protection - out-of-path middleware for LangChain agents.

Attach to `create_agent(..., middleware=[RadwareAgenticProtection(...)])` and
every model call and tool execution of that agent is inspected by Radware:

- prompt stage   (before_model): the conversation content that is new since the
  last check (tool results, earlier messages this process has not seen) is
  checked once, before the model gets it. Content Radware blocks is replaced in
  the agent state by a notice with the Event ID, so the model never receives it
  and the conversation goes on. Then a new user prompt is checked with the
  conversation as context, and a blocked prompt ends the run.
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
import uuid
from typing import Any, Callable

from langchain.agents.middleware import AgentMiddleware, hook_config

logger = logging.getLogger("langchain_radware_agentic_protection")

try:  # LangChain v1 re-exports; fall back to core for older minors
    from langchain.messages import AIMessage, RemoveMessage, ToolMessage
except ImportError:  # pragma: no cover
    from langchain_core.messages import AIMessage, RemoveMessage, ToolMessage

from .client import DigesterClient, Verdict, block_text
from .history import (ContentVerdicts, history_check_prompt, history_pieces,
                      message_text, overlapping_parts, pack, replace_content,
                      withheld_notice)

_MAX_CONTEXT_CHARS = 8000
# Characters of conversation content per history check (a longer piece goes in
# overlapping parts), the same size as the context the other checks carry.
_HISTORY_CHARS = _MAX_CONTEXT_CHARS


def _text(content: object) -> str:
    """Flatten message content (str or content blocks) to text."""
    return message_text(content)


def _latest_human_index(messages: list) -> int:
    for i in range(len(messages) - 1, -1, -1):
        if getattr(messages[i], "type", "") == "human":
            return i
    return -1


def _split_conversation(messages: list) -> tuple[str, str]:
    """Return (latest user prompt, prior context) from agent state messages.

    Context includes prior turns, model responses, and tool results - the
    digester assesses intent better with history (skimping degrades detection).
    """
    prompt_idx = _latest_human_index(messages)
    prompt = _text(messages[prompt_idx].content) if prompt_idx >= 0 else ""
    parts = []
    for i, msg in enumerate(messages):
        if i == prompt_idx:
            continue
        text = _text(getattr(msg, "content", ""))
        if text:
            parts.append(f"{getattr(msg, 'type', 'message')}: {text}")
    context = "\n".join(parts)
    return prompt, context[-_MAX_CONTEXT_CHARS:]


def _context_window(messages: list) -> tuple[int, dict]:
    """Where each message sits in the context _split_conversation builds: returns
    (first character the context keeps, {message index: (start, end)})."""
    prompt_idx = _latest_human_index(messages)
    spans: dict = {}
    position = 0
    for i, msg in enumerate(messages):
        if i == prompt_idx:
            continue
        text = _text(getattr(msg, "content", ""))
        if text:
            line = f"{getattr(msg, 'type', 'message')}: {text}"
            spans[i] = (position, position + len(line))
            position += len(line) + 1
    total = max(0, position - 1)
    return max(0, total - _MAX_CONTEXT_CHARS), spans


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
        withhold_history: bool = True,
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
        # WITHHOLD-1: content Radware blocks in the conversation is replaced by a
        # notice (see history.py). False restores the 0.1.1 behaviour, where a
        # blocked file in the history blocked every later step of the conversation.
        self.withhold_history = bool(withhold_history)
        self.verdicts = ContentVerdicts()
        self._warned_no_id = False

    def _note_if_failed(self, verdict, stage: str) -> None:
        """Fail-open leaves inspection_failed set; the middleware is the only
        place a middleware user can observe it, so log loudly here."""
        if getattr(verdict, "inspection_failed", False):
            logger.warning(
                "Radware inspection failed at %s stage; fail-open allowed the "
                "interaction (agent=%s). %s", stage, self.user_identifier,
                verdict.failure or "")

    def _inspect(self, stage: str, **fields: Any) -> Verdict:
        verdict = self.client.inspect(ModelToUse=self.model_to_use,
                                      UserIdentifier=self.user_identifier, **fields)
        self._note_if_failed(verdict, stage)
        return verdict

    # -- the conversation a check belongs to ----------------------------------
    def _session(self) -> tuple[str, str]:
        """(scope for remembered verdicts, session label for ConversationIDs): the
        LangGraph thread when the agent runs with one, else this agent's user."""
        thread = None
        try:
            from langgraph.config import get_config
            thread = (get_config().get("configurable") or {}).get("thread_id")
        except Exception:  # not inside a graph run, or no config: use the user
            thread = None
        if thread is not None and str(thread) != "":
            return "t:" + str(thread), str(thread)
        return "u:" + self.user_identifier, self.user_identifier

    # -- WITHHOLD-1: blocked content in the history ---------------------------
    def _withhold_known(self, messages: list, pieces: list, updates: dict,
                        scope: str) -> int:
        """Puts the notice in place of every piece with a blocked verdict in force,
        in `messages` and in `updates` (message id -> replacement). Returns how many."""
        count = 0
        for piece in pieces:
            if piece.withheld:
                continue
            verdict = self.verdicts.get(scope, piece.text)
            if not verdict or not verdict[0]:
                continue
            original = messages[piece.index]
            if not getattr(original, "id", None):
                # Without an id the state cannot be changed, so the model would still
                # get the content: leave it, and the checks block as before.
                if not self._warned_no_id:
                    logger.warning("Radware could not withhold a blocked message: it has "
                                   "no id in the agent state (agent=%s).", self.user_identifier)
                    self._warned_no_id = True
                continue
            notice = withheld_notice(piece.kind, verdict[1])
            replacement = replace_content(original, notice)
            messages[piece.index] = replacement
            updates[replacement.id] = replacement
            piece.withheld = True
            count += 1
            # The notice this code wrote needs no check of its own in this conversation.
            # Only its exact text is trusted, and only here: content that merely looks
            # like a notice is checked like anything else.
            self.verdicts.put(scope, notice, False, ttl=self.verdicts.blocked_ttl)
            logger.info("Radware withheld a %s from the conversation (Event ID %s, "
                        "agent=%s).", "tool result" if piece.kind == "tool" else "message",
                        verdict[1] or "none", self.user_identifier)
        return count

    def _check_pieces(self, pieces: list, scope: str, session: str) -> None:
        """Checks pieces in as few calls as the size limit allows and remembers each verdict."""
        seen: set = set()
        todo = []
        for piece in pieces:
            if piece.text not in seen:
                seen.add(piece.text)
                todo.append(piece)
        for batch in pack(todo, _HISTORY_CHARS):
            self._judge(batch, scope, session)

    def _judge(self, batch: list, scope: str, session: str) -> None:
        """Checks one batch; a blocked batch of several pieces is split until the
        blocked pieces are known. Pieces blocked only together are all withheld."""
        text = "\n".join(p.line() for p in batch)
        verdicts = [
            self._inspect("history", UserPrompt=history_check_prompt(batch), UserContext=part,
                          ConversationID=f"{session}~h{uuid.uuid4().hex[:8]}")
            for part in overlapping_parts(text, _HISTORY_CHARS)]
        blocked = [v for v in verdicts if v.is_blocked]
        if not blocked:
            if not any(v.inspection_failed for v in verdicts):
                for piece in batch:
                    self.verdicts.put(scope, piece.text, False)
            return  # fail-open: nothing remembered, so the next model call asks again
        event_id = blocked[0].event_id
        if len(batch) == 1:
            self.verdicts.put(scope, batch[0].text, True, event_id)
            return
        middle = len(batch) // 2
        self._judge(batch[:middle], scope, session)
        self._judge(batch[middle:], scope, session)
        known = [self.verdicts.get(scope, p.text) for p in batch]
        if all(v is not None and not v[0] for v in known):
            for piece in batch:
                self.verdicts.put(scope, piece.text, True, event_id)

    def _protect_history(self, messages: list, updates: dict, scope: str, session: str,
                         new_prompt: bool) -> None:
        """Withholds what is known to be blocked, then checks the pieces this process
        has not seen. Tool results and earlier messages are checked BEFORE the prompt
        check, so the prompt check never carries a piece still to be found blocked
        (otherwise the portal shows the user's prompt blocked once before recovery).
        On a new prompt, the model's own earlier answers that the prompt check carries
        whole are left to that check, so a new turn costs no extra check."""
        pieces = history_pieces(messages, new_prompt)
        self._withhold_known(messages, pieces, updates, scope)
        unknown = [p for p in pieces
                   if not p.withheld and self.verdicts.get(scope, p.text) is None]
        if new_prompt and any(p.kind == "ai" for p in unknown):
            start, spans = _context_window(messages)
            unknown = [p for p in unknown
                       if p.kind != "ai" or spans.get(p.index, (-1, -1))[0] < start]
        if unknown:
            self._check_pieces(unknown, scope, session)
            self._withhold_known(messages, pieces, updates, scope)

    # -- prompt stage --------------------------------------------------------
    @hook_config(can_jump_to=["end"])
    def before_model(self, state, runtime) -> dict[str, Any] | None:
        if "prompt" not in self.stages:
            return None
        if not self.withhold_history:
            return self._released_prompt_check(state["messages"])
        messages = list(state["messages"])
        scope, session = self._session()
        new_prompt = bool(messages) and getattr(messages[-1], "type", "") == "human"
        updates: dict = {}
        self._protect_history(messages, updates, scope, session, new_prompt)
        if not new_prompt:
            # An agent step that brings tool results: they were judged above, and the
            # tool calls they lead to are judged at the tool stage.
            return {"messages": list(updates.values())} if updates else None
        return self._check_prompt(messages, updates, scope, session)

    def _check_prompt(self, messages: list, updates: dict, scope: str,
                      session: str) -> dict[str, Any] | None:
        """The prompt check. When it is blocked and carried context, the prompt is
        checked alone; if Radware allows it alone, the block came from the history:
        the pieces it carried are checked, the blocked ones withheld, and the prompt
        checked again with the notice in their place."""
        attempt = 1
        while True:
            prompt, context = _split_conversation(messages)
            if not prompt:
                return {"messages": list(updates.values())} if updates else None
            verdict = self._inspect("prompt", UserPrompt=prompt, UserContext=context or None)
            if not (verdict.is_blocked and attempt == 1 and context):
                break
            alone = self._inspect("prompt", UserPrompt=prompt,
                                  ConversationID=f"{session}~p{uuid.uuid4().hex[:8]}")
            if alone.is_blocked or alone.inspection_failed:
                break  # the prompt itself, or no answer: the block stands
            start, spans = _context_window(messages)
            pieces = history_pieces(messages, True)
            suspects = [p for p in pieces if not p.withheld
                        and spans.get(p.index, (-1, -1))[1] > start]
            if suspects:
                self._check_pieces(suspects, scope, session)
            if not self._withhold_known(messages, pieces, updates, scope):
                break  # nothing in the history is blocked alone: the block stands
            attempt = 2
        if verdict.is_blocked:
            # The conversation keeps a blocked prompt: later turns withhold it.
            self.verdicts.put(scope, prompt, True, verdict.event_id)
            return {"messages": [*updates.values(), AIMessage(block_text(verdict, "request"))],
                    "jump_to": "end"}
        if not verdict.inspection_failed:
            self.verdicts.put(scope, prompt, False)
            if context:  # what this check carried whole and Radware allowed needs no check of its own
                start, spans = _context_window(messages)
                for piece in history_pieces(messages, True):
                    if (spans.get(piece.index, (-1, -1))[0] >= start
                            and self.verdicts.get(scope, piece.text) is None):
                        self.verdicts.put(scope, piece.text, False)
        return {"messages": list(updates.values())} if updates else None

    def _released_prompt_check(self, messages: list) -> dict[str, Any] | None:
        """withhold_history=False: the 0.1.1 prompt stage, on every model call."""
        prompt, context = _split_conversation(messages)
        if not prompt:
            return None
        verdict = self._inspect("prompt", UserPrompt=prompt, UserContext=context or None)
        if verdict.is_blocked:
            return {"messages": [AIMessage(block_text(verdict, "request"))],
                    "jump_to": "end"}
        return None

    @hook_config(can_jump_to=["end"])
    async def abefore_model(self, state, runtime) -> dict[str, Any] | None:
        """Async twin: the checks are blocking calls, so they run in a worker thread
        instead of on the event loop."""
        return await asyncio.to_thread(self.before_model, state, runtime)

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
        verdict = self._inspect("response", UserPrompt=prompt or "(no user prompt)",
                                UserContext="LLM response to inspect: " + content)
        if verdict.is_blocked:
            return {"messages": [RemoveMessage(id=last.id),
                                 AIMessage(block_text(verdict, "response"))],
                    "jump_to": "end"}
        if self.withhold_history and not verdict.inspection_failed:
            # Radware allowed this answer: it needs no history check of its own later.
            self.verdicts.put(self._session()[0], content, False)
        return None

    @hook_config(can_jump_to=["end"])
    async def aafter_model(self, state, runtime) -> dict[str, Any] | None:
        """Async twin of after_model (see abefore_model)."""
        return await asyncio.to_thread(self.after_model, state, runtime)

    # -- tool stage (behavioral) ----------------------------------------------
    def _inspect_tool_call(self, request):
        """Shared logic: inspect a tool call; return a blocking ToolMessage or
        None to allow. Used by both the sync and async tool hooks."""
        tool_call = getattr(request, "tool_call", None) or {}
        name = tool_call.get("name", "")
        args = tool_call.get("args", {}) or {}
        state = getattr(request, "state", None) or {}
        messages = list(state.get("messages", []))
        if self.withhold_history:
            # The context carries the notice in place of content known to be blocked.
            self._withhold_known(messages, history_pieces(messages, False), {},
                                 self._session()[0])
        prompt, context = _split_conversation(messages)
        verdict = self._inspect(
            "tool", UserPrompt=prompt or f"Agent requested tool {name}",
            UserContext=context or None,
            ToolsInput=[self._tool_schema(request)], ToolName=name, ArgsInput=args)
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
