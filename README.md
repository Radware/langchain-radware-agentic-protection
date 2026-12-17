# LangChain x Radware Agentic AI Protection

> **0.1.3 (2026-12-17):** out-of-path sends the Radware key only in the
> `Authorization: Bearer` header, never in the request body (a key in the body is
> Radware's old API). Nothing changes in your code or configuration. Live-validated
> on 2026-12-17 against the EU deployment (`docs/validation.md`).
>
> **0.1.2 (2026-12-09):** the default Radware endpoint is now the EU deployment,
> `https://api-agentic-eu.radwarecloud.com`, in both modes. Content Radware blocks
> in the conversation is withheld instead of blocking every later turn. Live-validated
> on 2026-12-09 against the EU deployment in both modes, key rotation included, every
> Event ID found in the Radware portal, and on LangChain 1.0 to 1.5
> (`docs/validation.md`).

Protect agents built with **LangChain 1.x** (`create_agent`, LangGraph, LCEL)
using **Radware Agentic AI Protection** - AI Guardrails on prompts and
responses plus Behavioral Protection on tool calls, with enforcement events in
the Radware portal. Pick the mode that fits your stack; use exactly one per
deployment.

## Two modes

| | **In-path** | **Out-of-path** |
|---|---|---|
| How | Point your chat model at the Radware proxy base URL with an `sk-rdwr` key | Add `RadwareAgenticProtection` middleware to `create_agent`; your model path is untouched |
| Providers | **OpenAI, Anthropic, Google, or a custom provider** - chosen by the provider segment of the base URL (`/v1/<provider>`); Radware forwards to the provider configured for that agent in the portal | **Any** provider your code already uses (Anthropic, OpenAI, Bedrock, Ollama, ...) |
| Blocks | Prompt, response, and tool decisions handled transparently; a block arrives as a normal message | Middleware inspects prompt (`before_model`), response (`after_model`), and every tool call (`wrap_tool_call`) and can stop the run |
| Failure | Fail-closed by construction (the LLM call itself fails) | Fail-close by default; `fail_mode="open"` is an explicit, flagged opt-in |
| Setup | `protected_chat_openai(...)` | `middleware=[RadwareAgenticProtection(...)]` |

**Which to choose.** For **chat or multi-turn agents** - anything that sends
conversation history - use **out-of-path**: prompt guardrails inspect the latest
user message at any conversation length (validated to 26 turns), and your model
path stays exactly as it is. For **single-turn or batch** work, or when you want
the smallest change and no provider key of your own, use **in-path**: a one-line
model swap, fail-closed by construction. In in-path mode, prompt guardrail
inspection currently applies to the opening message of a conversation - confirm the
current behaviour for your account with your Radware representative. Behavioral
Protection on tool calls is unaffected in both modes.

## Rotate your Radware key

The connector reads the key from an environment variable and never stores it, so
rotation is a one-place change:

1. Create the replacement agent or key in the portal and copy the `sk-rdwr-...` value.
2. Update `RADWARE_IN_PATH_API_KEY` (or `RADWARE_OUT_OF_PATH_API_KEY`) wherever the
   secret lives - env var, secret manager, container secret, CI variable.
3. **Restart the application.** The key is read when the model or middleware object
   is created; a running process keeps the old key until it is rebuilt.
4. Confirm the new key is live: trigger a block and check that the **Event ID in
   Security Events now carries the new agent's name**. Attribution moving is the
   proof - "nothing broke" is not.
5. Retire the previous agent or key in the portal and confirm traffic using it no
   longer succeeds.

Full walkthrough in [docs/customer-guide.md](docs/customer-guide.md) section 7.

## Install

Not on public PyPI yet - install from the repository. Python 3.10 or newer.
Validated on **Windows 11** and **Ubuntu 22.04 LTS**.

**Windows** - in PowerShell:

```powershell
git clone https://github.com/Radware/langchain-radware-agentic-protection.git
cd langchain-radware-agentic-protection
python -m venv .venv
.venv\Scripts\Activate.ps1
```

**Linux / macOS** - in your terminal. On a clean Ubuntu, install the
prerequisites first (`venv` and `pip` are not preinstalled):

```bash
sudo apt-get update && sudo apt-get install -y python3-venv python3-pip git
git clone https://github.com/Radware/langchain-radware-agentic-protection.git
cd langchain-radware-agentic-protection
python3 -m venv .venv
source .venv/bin/activate
```

Then, on any OS, install **one** of these - whichever mode you chose:

```bash
pip install ".[inpath]"    # in-path (adds langchain-openai)
```

```bash
pip install .              # out-of-path (no extra dependencies)
```

Verify (prints `0.1.3`):

```bash
python -c "import langchain_radware_agentic_protection as m; print(m.__version__)"
```

**Full walkthrough:** [docs/customer-guide.md](docs/customer-guide.md), also available
as the Radware-branded guide
[LangChain-Radware-Integration-Guide.docx](docs/LangChain-Radware-Integration-Guide.docx).

## In-path (one line changes)

```python
from langchain.agents import create_agent
from langchain_radware_agentic_protection import protected_chat_openai, is_blocked_message

model = protected_chat_openai(model="gpt-4o")     # key from $RADWARE_IN_PATH_API_KEY
agent = create_agent(model, tools=[...])
result = agent.invoke({"messages": [("user", "hello")]})

# a blocked interaction returns a normal message carrying the Radware decision
if is_blocked_message(result["messages"][-1]):
    ...
```

## Out-of-path (any provider; middleware enforces)

```python
from langchain.agents import create_agent
from langchain_openai import ChatOpenAI
from langchain_radware_agentic_protection import RadwareAgenticProtection

agent = create_agent(
    ChatOpenAI(model="gpt-4o"),                    # your normal model, untouched
    tools=[read_ticket, shell_exec],
    middleware=[RadwareAgenticProtection(          # key from $RADWARE_OUT_OF_PATH_API_KEY
        user_identifier="support-agent-prod-1",
        fail_mode="close",
    )],
)
# a poisoned tool call is blocked BEFORE it executes; the agent gets a
# security ToolMessage instead. Prompt- and response-stage blocks end the run
# with the Radware security message.
```

## How out-of-path maps to LangChain middleware

- `before_model` - first checks the conversation content that is new since the last check (a tool result, an earlier message), once, before the model gets it. Then it inspects a new user prompt + prior context (prompt stage). A blocked prompt short-circuits to `end` with the security message.
- `after_model` - inspects the model's final text (response stage). A block removes the unsafe message and replaces it. Tool-planning turns are skipped here (the tool stage owns them).
- `wrap_tool_call` - inspects `ToolName` + `ArgsInput` against the tool's schema **before** the tool runs; a block returns a security `ToolMessage` and the tool never executes.

`UserIdentifier` (default `langchain-agent-<host>`) identifies the agent
instance in the Radware portal so events correlate. The out-of-path portal
User Name is populated from this field.

### Blocked content in the conversation

An agent keeps its conversation, tool results included, and sends it to the model
on every call. When Radware blocks a piece of that conversation (for example a file
the agent read that holds a password, with Credential & API Keys on Block and
Report), the middleware replaces it in the agent state with a notice:

```
[Radware Agentic AI Protection withheld this tool result: the security policy blocked its content (Event ID <id>). The content was not sent to the model.]
```

The model never receives the blocked content, later checks carry the notice, and
the conversation goes on. Each piece is checked once, when it first arrives, so a
running conversation costs one check per new tool result. Verdicts are kept per
LangGraph thread (else per `user_identifier`) for this process: a block for 24
hours, an allow for 1 hour. A piece the process does not know is checked again,
so a conversation saved by a checkpointer before an upgrade recovers on its next
message. Only a notice the middleware wrote itself is trusted: content that merely
looks like a notice is checked like anything else. A prompt that Radware blocks is
stopped as before, and withheld from the later turns of that conversation. History
checks run with the prompt stage.
`withhold_history=False` restores the 0.1.1 behaviour.

## Get a key

At [console.radwarecloud.com](https://console.radwarecloud.com) create a
**Homegrown Agent** - In-Path Enforcement (choose your provider) for in-path,
or Out-of-Path for out-of-path - and copy the `sk-rdwr-...` key (**shown once**).

## Radware endpoint

Both modes call Radware's EU deployment, `https://api-agentic-eu.radwarecloud.com`,
over HTTPS on port 443. Allow that from the machine that runs your agent, directly or
through your proxy. Set another endpoint only when Radware tells you that your account
is served by another Radware deployment, and use the address Radware gives you:

```python
model = protected_chat_openai(model="gpt-4o", host="https://<endpoint from Radware>")
```

```python
RadwareAgenticProtection(user_identifier="support-agent-prod-1",
                         endpoint="https://<endpoint from Radware>/llmp/digester/agentic-api")
```

## Repo layout

- `src/langchain_radware_agentic_protection/` - the package (`client.py` digester,
  `middleware.py` out-of-path, `history.py` blocked content in the conversation,
  `inpath.py` in-path helpers).
- `docs/` - platform analysis, customer guide, per-surface integration guides
  (`docs/integrations/`), troubleshooting, fail-open/fail-close, validation.
- `examples/` - runnable in-path and out-of-path agents.
- `scripts/validate_live.py` - the live matrix (internal SE tooling).
- `scripts/validate_history.py` - the live before and after check of blocked content
  in the conversation (internal SE tooling).
- `tests/` - unit tests (verdict normalization, block detection, middleware wiring).

## Test

```bash
pip install -e ".[inpath,test]"
pytest -q
```

## License

MIT (pending Radware legal confirmation).
