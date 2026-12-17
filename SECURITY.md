# Security Policy

## Reporting a vulnerability

If you believe you have found a security issue in this connector (the client, the
middleware, the in-path helpers, or the documentation), please report it
privately. **Do not open a public GitHub issue for security reports.**

- Report it through Radware's official support channel
  ([support.radware.com](https://support.radware.com)) or your Radware account
  team, and ask that it reach Radware Product Security.
- Please include the affected file or function, a description, and steps to
  reproduce.

We will acknowledge your report, investigate, and keep you informed of the fix.

## Scope

This repository is the *integration* between LangChain and Radware Agentic AI
Protection. The detection engine and every enforcement decision live in the
Radware service; this repository contains the client, the agent middleware, and
the documentation. Findings in those are in scope.

## Handling the Radware API key

- The key is a **Radware** key (`sk-rdwr-...`), not your LLM provider key.
- Provide it through an environment variable (`RADWARE_IN_PATH_API_KEY` or
  `RADWARE_OUT_OF_PATH_API_KEY`) or your secret manager. `protected_chat_openai()`
  and `RadwareAgenticProtection()` both read from the environment by default, so
  the key never needs to appear in source.
- **Never commit a real key** to source, notebooks, screenshots, or issues.
- Both modes send the key **only in the `Authorization: Bearer` header**, never in
  a request body (out-of-path since 0.1.3). Request headers are therefore
  secret-bearing: never log raw request headers. The connector's diagnostics redact
  secrets - keep it that way if you extend them.

## Enforcement behaviour worth knowing

- **In-path is fail-closed by construction:** if Radware is unreachable, the LLM
  call itself fails. Nothing runs unprotected.
- **Out-of-path defaults to fail-close** (`fail_mode="close"`). `fail_mode="open"`
  is an explicit, logged opt-in - use it only with a deliberate risk decision.
- **A blocked verdict is final.** Never retry a request that was blocked by
  policy; retry only genuine transport failures.
- Keep response streaming **off** (the default) so a response is fully inspected
  before your application receives it.

## Supported versions

The latest state of the default branch is the supported version.
