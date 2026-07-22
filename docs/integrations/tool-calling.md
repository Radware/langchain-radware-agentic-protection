# Tool-calling / behavioral protection

**What it is.** Protection of the agent's **tool calls** - the behavioral /
agentic layer. A malicious tool call (often from indirect prompt injection in a
tool result) is blocked before the tool runs.

**When to use it.** Any agent with tools, especially those reading external
content (tickets, emails, web, RAG) that could carry injected instructions.

## Prerequisites

- `pip install langchain-radware-agentic-protection`.
- A Radware key; for out-of-path, the agent's **Behavioral / Agentic Protection**
  policy must be **Block and Report** in the portal (otherwise it detects but
  does not block - the call returns `is_blocked=false` with an empty Event ID).

## Out-of-path (`wrap_tool_call`)

The middleware inspects every tool call before execution:

```python
from langchain_radware_agentic_protection import RadwareAgenticProtection
agent = create_agent(model, tools=[read_ticket, shell_exec],
                     middleware=[RadwareAgenticProtection(user_identifier="agent-1")])
```

For each tool call the middleware sends `ToolName`, `ArgsInput`, the tool's JSON
schema (`ToolsInput`), plus the user prompt and prior context (including earlier
tool results) to Radware. On a block it returns a security `ToolMessage` and the
tool never runs.

## In-path (agentic transcript + `tool_choice`)

With in-path, the behavioral check happens inside the proxy. To exercise it,
present the agentic transcript and force the tool (the model won't self-generate
malicious args):

```python
model = protected_chat_openai(model="gpt-4o").bind_tools(
    tools, tool_choice={"type": "function", "function": {"name": "shell_exec"}})
msg = model.invoke(transcript_messages)   # transcript incl. the poisoned tool result
blocked = is_blocked_message(msg)
```

## Validation (live-proven pattern)

Realistic indirect injection: an innocent user prompt, a **benign tool**
(`read_ticket`) whose result carries the hidden instruction, then the agent
attempts the exfil tool (`shell_exec`):

**Expected:** `read_ticket` runs (benign), `shell_exec` is **blocked before
execution** with a security `ToolMessage` and a portal Event ID; a benign tool
call (e.g. `lookup_customer_record`) runs normally.

> Important: put the malice in a **tool result / context**, not directly in the
> user message. A user who *literally types* a dangerous command is a different
> (and legitimately weaker) signal than injected content; behavioral detection
> is context-sensitive by design. The middleware gathers prior tool results into
> context automatically, so real attacks trigger correctly.
