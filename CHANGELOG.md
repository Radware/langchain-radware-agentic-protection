# Changelog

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
