# Changelog

## [0.1.3] - 2026-12-17

### Changed
- **Out-of-path: the Radware key goes only in the `Authorization: Bearer` header.**
  0.1.2 sent it in the request body (`ApiKey`) with no Authorization header. Radware's
  API for homegrown agents takes the key in the header, and a key in the body is its old
  API. Nothing changes in your code or configuration: the key
  still comes from `RADWARE_OUT_OF_PATH_API_KEY` or `api_key=`.
  - A caller-supplied `ApiKey` or `apiKey` in the inspection fields is still dropped,
    now in any casing, so no key ever travels in a request body.
  - Error messages stay redacted (Bearer values, `sk-` keys, `"apikey"` fields).
  - In-path is unchanged. It always sent the key as a Bearer header (the OpenAI SDK's
    `api_key`).
- The package version is 0.1.3 in `pyproject.toml` and `__version__`.
- The deployment guide's install steps expect 0.1.3 and 75 passed tests (Markdown,
  DOCX, and the PDF attached to the release).

### Validated
- 75 unit tests (was 71). New: the request that goes on the wire carries the key in the
  Authorization header and none in the body, also when the caller supplies one, and an
  HTTP 401 fails closed without the key in the message.
- Live on the EU deployment on 2026-12-17, a new install on Python 3.13 with LangChain
  1.7.0 and LangGraph 1.3.4, no endpoint set: the middleware in a `create_agent` loop
  answered a benign prompt and a benign tool call, and blocked a prompt injection with an
  Event ID. A made-up key got HTTP 401 and failed closed (fail-open answered and logged
  the failure). Key rotation through `RADWARE_OUT_OF_PATH_API_KEY` moved the Event IDs to
  the new agent, and a middleware built before the change kept its key until it was
  re-created. Every request carried the key in the header only.

## [0.1.2] - 2026-12-09

### Fixed
- **Out-of-path: content Radware blocks no longer blocks the rest of the
  conversation.** With Credential & API Keys on Block and Report, an agent that read
  a file holding a password had every later prompt and tool call of that
  conversation blocked, a plain "hi" included. The tool result stayed in the agent
  state and every check carried it as context. The same happened after a user
  pasted a credential: the blocked prompt stayed in the conversation. Now each new
  piece of the conversation (a tool result, an earlier message) is checked once,
  before the next model call. A piece Radware blocks is replaced in the agent state
  by a notice with the Event ID. The model never receives the blocked content, later
  checks carry the notice, and the conversation goes on. A blocked prompt is
  stopped as before and withheld from the later turns of the conversation.

### Added
- `withhold_history` option of `RadwareAgenticProtection` (default `True`).
  `False` keeps the 0.1.1 behaviour.
- Verdicts are kept per LangGraph thread (else per `user_identifier`) in the
  process, as hashes only: a block for 24 hours, an allow for 1 hour. Content the
  process has not seen is checked again, so a conversation saved by a checkpointer
  before the upgrade recovers on its next message.
- Only a notice the middleware wrote itself is trusted, in that conversation. Content
  that merely looks like a notice is checked like any other content, and a notice
  restored by a checkpointer after a restart is checked once.
- Async versions of the prompt and response hooks: under `ainvoke` and `astream`
  the checks run in a worker thread, as the tool hook already did.
- `scripts/validate_history.py` - the live before and after check.

### Changed
- **The default Radware endpoint is now the EU deployment,
  `https://api-agentic-eu.radwarecloud.com`, in both modes.** The 0.1.1 default,
  `api.agentic.radwarecto.com`, answers HTTP 504 (measured 2026-12-02), so with the
  defaults 0.1.1 cannot reach Radware: in-path model calls fail, and out-of-path checks
  fail closed. `protected_chat_openai(host=...)` and `RadwareAgenticProtection(endpoint=...)`
  still set another endpoint, for an account that Radware serves from another
  deployment.
- Within an agent run, the prompt stage checks the new tool results before the next
  model call, instead of checking the same user prompt again with the whole
  conversation. An agent step still costs one check.
- An earlier message or tool result the process has not seen yet (a new process, or
  a conversation passed in by the caller) is checked once before the prompt check.
- The package version is 0.1.2 in `pyproject.toml` and `__version__` (the 0.1.1 tag
  still carried 0.1.0).

### Validated
- 71 unit tests on LangChain 1.0 to 1.5, Python 3.11 to 3.14.
- Live with Radware, before and after the change: an agent read a file that holds a
  password, then the user wrote "hi". On 0.1.1 "hi" was blocked. On 0.1.2 it was
  answered and the model never received the password. A pasted connection string was
  blocked, then withheld, and the next message answered. A tool result shaped like the
  notice, carrying a connection string or a prompt injection, was checked and withheld.
  Prompt injection is still blocked, the tool stage is unchanged, and the in-path mode
  is unchanged. A conversation saved by a checkpointer on 0.1.1 recovered in a new
  process. Every Event ID was found in the Radware portal.
- With the EU default and no endpoint set, from a new install: in both modes a benign
  request was answered and a prompt injection was blocked. Both Event IDs were found in
  the Radware portal.
- Release round on 2026-12-09, a new install on LangChain 1.5.3 and LangGraph 1.3.0 with
  no endpoint set: 71 unit tests pass (also on LangChain 1.3), in-path and out-of-path
  guardrail and tool-stage blocks, the conversation history case, the fail-close and
  fail-open drills, and key rotation in both modes (the Event IDs move to the new agent,
  a built object keeps its key until it is re-created, an unknown key fails closed).
  All 20 Event IDs were found in the Radware portal, Block and Report.

### Fixed (tests)
- A unit test built a message without an id. langchain-core 1.9 gives every new
  message an id, so the test now clears it to keep covering that case.

## [0.1.1] - 2026-08-19

### Added
- **Key rotation** - a "Rotate your key" section in the customer guide and README:
  create the replacement, change the one environment variable, restart (the key is
  read when the model or middleware object is created), confirm the new key is in
  force by Event ID attribution moving to the new agent, then retire the old one.
- `scripts/validate_rotation.py` and `scripts/validate_out_of_path.py` - harnesses
  for the rotation and out-of-path checks.

### Changed
- **Mode guidance corrected.** Out-of-path is now recommended for chat and
  multi-turn agents: its prompt guardrails inspect the latest user message at any
  conversation length (validated to 26 turns). In-path remains recommended for
  single-turn or batch work and for the smallest possible change. In-path prompt
  guardrail inspection currently applies to the opening message of a conversation;
  Behavioral Protection is unaffected in both modes.
- Re-validated from a fresh clone of the published repo: 41 unit tests; in-path
  benign and block; out-of-path blocking with 1 and 26 turns of context; behavioral
  block through the live `create_agent` loop; fail-close and fail-open behaviour;
  rotation attribution proven in both modes.

## [Unreleased]

### Added
- Initial connector (2026-07-12): pip package `langchain-radware-agentic-protection`,
  CODE connector, BOTH modes (exactly one per deployment), live-validated.
- In-path: `protected_chat_openai()` (ChatOpenAI pointed at the Radware proxy;
  base-URL resolution with the shared trailing-slash / no-double-/v1 rule) and
  `is_blocked_message()` block detection (id `chatcmpl-block`, `Security block`
  text, metadata). Fail-closed by construction.
- Out-of-path: `RadwareAgenticProtection` middleware for `create_agent` -
  `before_model` (prompt stage, short-circuits to end on block), `after_model`
  (response stage, removes+replaces an unsafe answer), `wrap_tool_call`
  (behavioral stage, returns a security ToolMessage without executing a blocked
  tool). Context gathering pulls prior tool results into `UserContext` so
  indirect-injection attacks trigger. `DigesterClient` (stdlib-only) with
  verdict normalization, fail-mode switch (default close), caller-supplied-key
  rejection, redaction.
- `scripts/validate_live.py`: full v7-mirror matrix - in-path guardrails,
  in-path behavioral (transcript+tool_choice), out-of-path middleware in a real
  create_agent loop, direct digester probes, fail-close/fail-open drills.
- Docs: platform analysis (mode decision, blocking-hook rationale), customer
  guide, 6 per-surface integration guides (Phase 5c: create_agent, LangGraph,
  LCEL, tool-calling, streaming, LangServe), troubleshooting, fail-open/close,
  validation evidence. Examples: in-path and out-of-path agents.
- 34 unit tests (verdict normalization, block detection, base-URL rules,
  middleware wiring: prompt short-circuit, response remove+replace, tool block
  without execution, stage selection, context split).

### Validated
- Live 2026-07-12 vs Radware staging: 22 PASS, 2 RADWARE_PORTAL_REVIEW
  (agent-policy: Token Limit not enabled on the dev agent; sbd-private-key-header
  reproduces direct-to-Radware), 0 connector failures. Both modes, guardrails +
  behavioral, real Event IDs on out-of-path.
