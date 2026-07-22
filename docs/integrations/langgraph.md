# LangGraph graphs

**What it is.** Custom LangGraph `StateGraph` workflows where you wire nodes
yourself (rather than the packaged `create_agent`).

**When to use it.** Multi-step orchestration, branching, human-in-the-loop.

## Prerequisites

- `pip install langchain-radware-agentic-protection` (`[inpath]` for in-path).
- A Radware key in the environment.

## In-path (protect the model used in a node)

Any node that calls a model uses the protected model - protection travels with
it:

```python
from langgraph.graph import StateGraph, MessagesState
from langchain_radware_agentic_protection import protected_chat_openai, is_blocked_message

model = protected_chat_openai(model="gpt-4o")

def call_model(state: MessagesState):
    reply = model.invoke(state["messages"])
    return {"messages": [reply]}

graph = StateGraph(MessagesState)
graph.add_node("model", call_model)
# ... edges ...
```

Check `is_blocked_message(reply)` where you need to branch on a block.

## Out-of-path (middleware on a create_agent node)

The cleanest pattern is to embed a middleware-protected `create_agent` as a
node in your graph:

```python
from langchain.agents import create_agent
from langchain_radware_agentic_protection import RadwareAgenticProtection

protected_agent = create_agent(
    model, tools=[...],
    middleware=[RadwareAgenticProtection(user_identifier="graph-agent")])

def agent_node(state):
    return protected_agent.invoke({"messages": state["messages"]})

graph.add_node("agent", agent_node)
```

For fully hand-wired graphs where you also want tool-stage protection outside an
agent node, call the digester client directly around your tool nodes (see
[tool-calling.md](tool-calling.md)).

## Validation

Build a two-node graph (model + tools), send a benign then an injection prompt.

**Expected:** benign flows through; the injection is blocked (in-path: the node
reply is a Radware security message; out-of-path: the agent node returns the
security message and unsafe tool calls do not execute), Event visible in the
portal.
