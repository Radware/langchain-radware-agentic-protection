# Fail-open vs fail-close

## In-path: always fail-close, by construction

The model call travels through Radware, so if Radware is unreachable the call
itself fails - there is no unprotected path and no fail-open option. Do not wrap
the protected model in retry/fallback logic that substitutes a direct,
uninspected call.

## Out-of-path: fail-close by default, explicit opt-out

`RadwareAgenticProtection` and `DigesterClient` take `fail_mode`:

- **`"close"` (default)** - an inspection failure (timeout, network, non-200,
  malformed/missing verdict) raises `RadwareInspectionError`; the agent run
  fails rather than proceeding uninspected. Recommended for production.
- **`"open"`** - inspection failure returns a non-blocking verdict with
  `inspection_failed=True` and the run continues. Use only where availability
  outweighs coverage. Whenever fail-open is exercised, the connector logs a
  `WARNING` on the `langchain_radware_agentic_protection` logger - route that to
  your SOC:

```python
import logging
mw = RadwareAgenticProtection(fail_mode="open")
# every fail-open allow emits:
#   WARNING langchain_radware_agentic_protection: Radware inspection failed;
#           fail-open allowed the interaction ...
logging.getLogger("langchain_radware_agentic_protection").setLevel(logging.WARNING)
# add a handler that pages your SOC on this logger.
```

If you call `DigesterClient` directly (LCEL wrapping), the returned `Verdict`
also carries `inspection_failed=True` and `failure` so you can branch on it.

Rules that hold in both modes:

1. **A policy block is final** - never retry a blocked request; retry only
   transport failures (and only under fail-open).
2. **A missing or non-boolean verdict is a failure**, routed through
   `fail_mode` - never silently treated as allowed.
3. **Timeouts are explicit** - `timeout_s` (default 30s) on every inspection
   call.

## Drill it

`scripts/validate_live.py --group failmode` points the client at an
unreachable endpoint and asserts fail-close raises while fail-open returns a
flagged allow.
