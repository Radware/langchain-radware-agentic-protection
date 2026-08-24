# Changelog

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
