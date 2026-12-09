# `create_agent` agents

**What it is.** The standard LangChain 1.x agent (`langchain.agents.create_agent`)
- a model + tools looping until done. The primary surface.

**When to use it.** Most agentic apps. Both modes fully supported here.

## Prerequisites

- `pip install langchain-radware-agentic-protection` (add `[inpath]` for in-path).
- A Radware key in the environment.

## In-path

```python
from langchain.agents import create_agent
from langchain_radware_agentic_protection import protected_chat_openai, is_blocked_message

agent = create_agent(protected_chat_openai(model="gpt-4o"), tools=[...])
result = agent.invoke({"messages": [("user", "hello")]})
blocked = is_blocked_message(result["messages"][-1])
```

## Out-of-path

```python
from langchain.agents import create_agent
from langchain_openai import ChatOpenAI
from langchain_radware_agentic_protection import RadwareAgenticProtection

agent = create_agent(
    ChatOpenAI(model="gpt-4o"),
    tools=[...],
    middleware=[RadwareAgenticProtection(user_identifier="my-agent")],
)
```

The middleware inspects: the user prompt (`before_model`, blocks short-circuit
to end), the model's answer (`after_model`, unsafe answers are removed and
replaced), and each tool call (`wrap_tool_call`, blocked calls never execute).
Before each model call it also checks what is new in the conversation, such as a
tool result: content Radware blocks is replaced in the agent state by a notice
with the Event ID, so the model never receives it and the conversation goes on.
With a checkpointer (`thread_id`), verdicts are kept per thread.

## Validation

Run `examples/in_path_agent.py` or `examples/out_of_path_agent.py`.

**Expected:** benign prompt answered; the injection prompt blocked with the
Radware security message; the out-of-path example's exfil `shell_exec` blocked
before execution, with an Event ID visible in the Radware portal.
