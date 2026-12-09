# Troubleshooting

## `ValueError: No Radware ... key`

Set the environment variable (`RADWARE_IN_PATH_API_KEY` or
`RADWARE_OUT_OF_PATH_API_KEY`) or pass `api_key=` explicitly. Keys are shown
once at agent creation in the Radware portal.

## In-path calls all fail / return errors

- Wrong key or wrong mode (an out-of-path key used in-path, or vice versa).
- In-path fails **closed**: if Radware is unreachable the model call raises -
  nothing runs unprotected. Check network egress to
  `api-agentic-eu.radwarecloud.com:443`, or to the endpoint you set with `host=`.
- `langchain-openai` not installed - `pip install "langchain-radware-agentic-protection[inpath]"`.

## `HTTP Error 401: Unauthorized` (out-of-path) or `403 - invalid Radware API key` (in-path)

The Radware deployment the connector calls does not know the key. Check that the
variable holds the whole `sk-rdwr-...` key of this agent. If it does, your account may
be served by another Radware deployment: ask Radware for its endpoint and pass it with
`host=` (in-path) or `endpoint=` (out-of-path), as section 8 of the
[customer guide](customer-guide.md) shows.

## A prompt I expected to be blocked was allowed

Usually portal policy, not the connector:

1. The guardrail must be **enabled** and set to **Block and Report** for that
   agent (Report-Only detects but does not block).
2. **Behavioral (tool) blocks:** the agent's Behavioral / Agentic Protection
   policy must be **Block and Report**. If `wrap_tool_call` lets a malicious
   call through and the verdict has `is_blocked=false` with an **empty Event
   ID**, the policy did not fire (Disabled/Report-Only) - a portal setting, not
   the middleware.
3. **Behavioral is context-sensitive.** Put the malice in a tool result /
   context, not directly in the user message; a user literally typing a
   dangerous command is a weaker (and legitimately different) signal. The
   middleware includes prior tool results in context automatically.
4. **Token Limit** and some guardrails must be explicitly enabled per agent;
   another agent blocking the same input does not mean this agent will.

## The out-of-path middleware raised `RadwareInspectionError`

That is fail-close working: an inspection call failed (timeout, network,
malformed verdict) and `fail_mode="close"`. To trade safety for availability,
set `fail_mode="open"` - the run continues and the result carries
`inspection_failed=True` (log and alert on it). Never retry a *policy block*;
retry only transport failures.

## Where do I find the Event for a block?

Radware portal > Security Events / Logs. In-path: the block message text and
completion id `chatcmpl-block`; the Event ID also arrives in the
`Llmp-Blocked-Event-Id` response header. Out-of-path: the middleware puts
`Event: <id>` in the security message, and the verdict object carries
`event_id`. Out-of-path events show your `user_identifier` as the User Name;
in-path currently shows the client source IP.

## The agent says a tool result was withheld (out-of-path)

Radware blocked the content of that tool result, for example a file that holds a
password with Credential & API Keys on Block and Report. Before the next model
call the middleware replaced it in the agent state with a notice that carries the
Event ID, so the model never received the content and the conversation went on.
Search for that Event ID in Security Events to see which guardrail fired. In Logs,
the block shows on the **Tool Output** step.

## Every message of a conversation is blocked after the agent read a file

Version 0.1.1 and earlier sent the whole conversation as context with every check
and kept a blocked tool result in it, so every later prompt and tool call of that
conversation was blocked, a plain "hi" included. Upgrade to 0.1.2 or later. A
conversation saved by a checkpointer recovers on its next message: the stored tool
result is checked once and replaced by the notice.

## `after_model` didn't catch a tool-planning turn

By design - a turn that only plans tool calls (no assistant text) is inspected
at the **tool stage** (`wrap_tool_call`), not the response stage. The response
stage inspects assistant text meant for the user.

## Streaming shows text before a response-stage block

Response-stage inspection runs on the completed message. For a hard guarantee
that unsafe text never reaches the user, run non-streaming or buffer the stream
until `after_model` passes. See [integrations/streaming.md](integrations/streaming.md).
