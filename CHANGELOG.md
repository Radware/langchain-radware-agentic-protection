# Changelog

## [0.1.0] - 2026-08-03

First public release.

### Added
- Platform validation across operating systems: every install path in the
  customer guide executed on a clean machine on both Windows 11 (Python 3.14.3)
  and Ubuntu 22.04.5 LTS (Python 3.10.12) - clone, environment, activation,
  install, import check, and the full test suite (41 passed). Recorded in
  [docs/validation.md](docs/validation.md).
- Linux prerequisite step: `apt-get install python3-venv python3-pip git`, which
  a clean Ubuntu requires before `python3 -m venv`.
- `SECURITY.md` - vulnerability disclosure, key handling, fail-close semantics.
- Radware-branded integration guide as both DOCX and PDF.

### Changed
- Customer guide rewritten for first-time deployment: separate, self-contained
  install sections per operating system (Windows / Linux / macOS) instead of one
  mixed block; each step states which application to open and what the command
  does; the two install options are separate blocks rather than commented
  alternatives.
- Both deploy sections restructured into explicit parts - run the shipped demo to
  prove protection works, then apply a before/after change to your own agent, with
  the full listing kept at the end for reference only.
- Corrected the in-path provider description throughout: in-path is **not**
  OpenAI-only. The Radware base URL ends in a provider segment
  (`/v1/<provider>`) supporting OpenAI, Anthropic, Google, or a custom provider.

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
