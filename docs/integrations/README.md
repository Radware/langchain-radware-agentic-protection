# Integration options - full guides, one per surface

`langchain-radware-agentic-protection` protects every LangChain surface. Each
guide is self-contained: what it is, when to use it, prerequisites, exact code,
a runnable validation snippet, and the expected allow + block behavior.

| # | Option | In-path | Out-of-path | Guide |
|---|---|---|---|---|
| 1 | `create_agent` agents | yes | yes (middleware) | [create-agent.md](create-agent.md) |
| 2 | LangGraph graphs | yes (model in a node) | yes (middleware on the agent node) | [langgraph.md](langgraph.md) |
| 3 | LCEL chains / direct model calls | yes | via wrapping the model | [lcel-chains.md](lcel-chains.md) |
| 4 | Tool-calling / behavioral | yes (transcript+tool_choice) | yes (`wrap_tool_call`) | [tool-calling.md](tool-calling.md) |
| 5 | Streaming | yes (keep off for the Radware model) | yes (response stage on completion) | [streaming.md](streaming.md) |
| 6 | LangServe / API deployment | yes | yes | [langserve.md](langserve.md) |

Live-validated 2026-07-12 (see [../validation.md](../validation.md)): 22 PASS,
2 RADWARE_PORTAL_REVIEW (agent policy), 0 connector failures across the
guardrail + behavioral matrix in both modes.

**In-path vs out-of-path in one line:** in-path routes the model through Radware
(one-line model swap; the base URL's provider segment selects openai, anthropic,
google or a custom provider); out-of-path keeps your model and adds
`RadwareAgenticProtection` middleware (any provider, blocks at prompt/response/tool
stages).
