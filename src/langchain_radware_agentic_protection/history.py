"""Blocked content in the conversation history (WITHHOLD-1).

Measured 2026-12-02 with Credential & API Keys on Block and Report: an agent read a
file that held a password, and from then on every prompt and tool call of that
conversation was blocked, a user's "hi" included. The middleware sends the
conversation as UserContext, Radware's credential guard reads UserContext, and the
tool result stays in the agent state, so the block could never end.

So each piece of a conversation (a tool result, the text of an earlier message) is
checked once, when it first reaches the middleware, before the next model call. A
piece Radware blocks is withheld: the message in the agent state gets a notice with
the Event ID in place of its content. The model never receives the blocked content,
later checks carry the notice, and the conversation goes on.

Only hashes and verdicts are kept in memory, never the content itself.
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
from collections import OrderedDict
from typing import Any, Callable

WITHHELD_PREFIX = "[Radware Agentic AI Protection withheld this "

# Keeps the notices this module writes well formed, whatever the Event ID holds.
_EVENT_ID_UNSAFE = re.compile(r"[()\[\]\r\n]")


def withheld_notice(kind: str, event_id: str = "") -> str:
    """The text that replaces a blocked piece. `kind` is the message type: "tool" for a
    tool result, anything else for a message.

    Content is never trusted for looking like a notice: the Event ID part could carry
    any text. Only the notices this process wrote are remembered as allowed (by their
    exact text, per conversation). A notice restored from a checkpointer after a restart
    is checked once like any other piece."""
    what = "tool result" if kind == "tool" else "message"
    event_id = _EVENT_ID_UNSAFE.sub("", event_id or "")[:200]
    reference = f" (Event ID {event_id})" if event_id else ""
    return (f"{WITHHELD_PREFIX}{what}: the security policy blocked its content{reference}. "
            "The content was not sent to the model.]")


def message_text(content: object) -> str:
    """Flatten message content (a string or content blocks) to text."""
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


def replace_content(message: Any, notice: str) -> Any:
    """A copy of `message` (same id, same tool calls) whose text is the notice. In a list
    of content blocks the first text block becomes the notice, the other text blocks go,
    and every other block (an image, a tool_use block) stays."""
    content = getattr(message, "content", "")
    if isinstance(content, list):
        new: list = []
        placed = False
        for block in content:
            is_text = isinstance(block, str) or (isinstance(block, dict) and block.get("type") == "text")
            if not is_text:
                new.append(block)
            elif not placed:
                new.append({"type": "text", "text": notice})
                placed = True
        if not placed:
            new.insert(0, {"type": "text", "text": notice})
        content = new
    else:
        content = notice
    return message.model_copy(update={"content": content})


class Piece:
    """One piece of the conversation: a tool result, or the text of a user or assistant
    message, at its index in the message list."""

    __slots__ = ("index", "kind", "name", "text", "withheld")

    def __init__(self, index: int, kind: str, name: str, text: str) -> None:
        self.index, self.kind, self.name, self.text = index, kind, name, text
        self.withheld = False

    def line(self) -> str:
        """The layout the prompt and tool checks give it in UserContext."""
        return f"{self.kind}: {self.text}"


def history_pieces(messages: list, new_prompt: bool) -> list:
    """The pieces of a conversation, without the new prompt itself (the last message when
    it is a user message): the prompt check judges that, and a prompt sent again is
    checked again, never withheld unseen. Notices are pieces too: whether one needs a
    check is decided by the verdict memory, never by its shape."""
    names: dict = {}
    pieces: list = []
    last = len(messages) - 1
    for index, message in enumerate(messages):
        kind = getattr(message, "type", "")
        for call in getattr(message, "tool_calls", None) or []:
            if isinstance(call, dict) and call.get("id"):
                names[str(call["id"])] = str(call.get("name") or "")
        if kind not in ("tool", "human", "ai"):
            continue
        if kind == "human" and new_prompt and index == last:
            continue
        text = message_text(getattr(message, "content", ""))
        if not text.strip():
            continue
        name = ""
        if kind == "tool":
            name = str(getattr(message, "name", None)
                       or names.get(str(getattr(message, "tool_call_id", "")), "") or "")
        pieces.append(Piece(index, kind, name, text))
    return pieces


def history_check_prompt(batch: list) -> str:
    """The UserPrompt of a history check: plain words, so it never fires a guardrail on its
    own. The content travels in UserContext, where the portal shows it as Tool Output."""
    names = sorted({p.name or "result" for p in batch if p.kind == "tool"})
    if names and all(p.kind == "tool" for p in batch):
        return ("Tool results returned to the agent: " + ", ".join(names))[:200]
    return "Conversation content returned to the agent"


def pack(pieces: list, limit: int) -> list:
    """Pieces in batches of at most `limit` characters; a longer piece is a batch of its own."""
    batches: list = []
    current: list = []
    size = 0
    for piece in pieces:
        length = len(piece.line()) + 1
        if current and size + length > limit:
            batches.append(current)
            current, size = [], 0
        current.append(piece)
        size += length
    if current:
        batches.append(current)
    return batches


def overlapping_parts(text: str, limit: int, overlap: int = 500) -> list:
    """`text` in parts of at most `limit` characters that overlap by `overlap`, so a secret
    on a part boundary is still seen whole in one part."""
    if len(text) <= limit:
        return [text]
    step = max(1, limit - overlap)
    return [text[i:i + limit] for i in range(0, len(text) - overlap, step)]


class ContentVerdicts:
    """Radware's verdict on each piece of a conversation, by the sha256 of its scope and
    text. The scope is the conversation (the LangGraph thread), else the user.

    A blocked piece is withheld from every later model call that carries it, for
    `blocked_ttl` seconds. An allowed piece is not checked again for `allowed_ttl`
    seconds: the shorter time lets a policy change reach the history soon. A piece this
    process does not know (after a restart, or after the time) is checked again when the
    conversation carries it, which is always safe."""

    def __init__(self, allowed_ttl: float = 3600.0, blocked_ttl: float = 24 * 3600.0,
                 max_entries: int = 50000, clock: Callable[[], float] = time.monotonic) -> None:
        self.allowed_ttl, self.blocked_ttl, self.max_entries = allowed_ttl, blocked_ttl, max_entries
        self._clock = clock
        self._items: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def key(scope: str, text: str) -> str:
        return hashlib.sha256((scope + "\x00" + text).encode("utf-8", "replace")).hexdigest()

    def get(self, scope: str, text: str):
        """(blocked, event_id), or None when unknown or expired."""
        key = self.key(scope, text)
        with self._lock:
            item = self._items.get(key)
            if not item:
                return None
            if item[0] < self._clock():
                self._items.pop(key, None)
                return None
            return item[1], item[2]

    def put(self, scope: str, text: str, blocked: bool, event_id: str = "",
            ttl: float | None = None) -> None:
        """Remembers a verdict. `ttl` overrides the default time (a notice this process
        wrote is kept as long as the block it stands for)."""
        key = self.key(scope, text)
        now = self._clock()
        with self._lock:
            current = self._items.get(key)
            if current and current[1] and not blocked and current[0] > now:
                return  # an allow never replaces a block that is still in force
            if ttl is None:
                ttl = self.blocked_ttl if blocked else self.allowed_ttl
            self._items[key] = (now + ttl, bool(blocked), event_id or "")
            self._items.move_to_end(key)
            while len(self._items) > self.max_entries:
                self._items.popitem(last=False)
