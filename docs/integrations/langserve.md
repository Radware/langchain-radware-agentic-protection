# LangServe / API deployment

**What it is.** Serving a chain or agent as an HTTP API (LangServe, FastAPI, or
any web framework wrapping your LangChain app).

**When to use it.** Exposing a protected agent to other services or a frontend.

## Prerequisites

- `pip install langchain-radware-agentic-protection` (`[inpath]` for in-path).
- The Radware key available in the server environment (env var, secret manager).

## Pattern

Protection lives inside the chain/agent you serve - the serving layer is
unchanged. Build the protected object once and add the route:

```python
from fastapi import FastAPI
from langserve import add_routes
from langchain.agents import create_agent
from langchain_openai import ChatOpenAI
from langchain_radware_agentic_protection import RadwareAgenticProtection

agent = create_agent(
    ChatOpenAI(model="gpt-4o"),
    tools=[...],
    middleware=[RadwareAgenticProtection(
        # per-request identity: set user_identifier from your auth context in a
        # custom route if you need per-user portal attribution; otherwise this
        # identifies the deployment.
        user_identifier="langserve-support-agent",
    )],
)

app = FastAPI()
add_routes(app, agent, path="/agent")
```

In-path is identical but uses `protected_chat_openai(...)` as the model and
needs no middleware.

## Per-user identity (optional)

To attribute portal events to end users, construct the middleware (or the
digester client) per request with `user_identifier` derived from your
authenticated principal, and invoke the agent inside that request scope rather
than sharing one global agent.

## Validation

Deploy locally, POST a benign request and an injection request to `/agent`.

**Expected:** benign returns an answer; the injection returns the Radware
security message (and unsafe tool calls never execute); Events appear in the
portal, attributed to the configured `user_identifier`.
