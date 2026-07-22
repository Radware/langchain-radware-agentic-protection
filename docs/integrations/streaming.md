# Streaming

**What it is.** Token streaming via `model.stream(...)` / `agent.stream(...)`
(and the async `astream`).

**When to use it.** Chat UIs that render tokens as they arrive.

## In-path

Keep streaming **off** for the Radware-protected model so each response is
fully evaluated by response-stage guardrails before your application receives
it. `protected_chat_openai(...)` is non-streaming by default; do not set
`streaming=True` on it. Stream other, non-LLM parts of your app as usual.

If you need a streaming UX, stream the *final* answer from your app layer after
the protected call returns, rather than streaming the model through Radware.

## Out-of-path

The middleware's response-stage inspection (`after_model`) runs on the
**completed** assistant message, so it composes cleanly with streaming: tokens
may render, and the response stage still evaluates the finished text and can
end the run with the security message. The prompt stage (`before_model`) runs
before any tokens are produced, so a blocked prompt never streams model output.
The tool stage (`wrap_tool_call`) runs before tool execution regardless of
streaming.

For the strongest guarantee that unsafe response text never reaches the user,
inspect before rendering: run non-streaming, or buffer the stream and release
it only after `after_model` has passed.

## Validation

Stream a benign prompt (renders normally) and an injection prompt.

**Expected:** in-path (non-streaming) - the injection returns the security
message; out-of-path - the prompt-stage block prevents any model output for the
injection, and a response-stage block ends the run with the security message.
