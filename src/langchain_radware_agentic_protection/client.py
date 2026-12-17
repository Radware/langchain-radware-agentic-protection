"""Radware Agentic AI Protection - out-of-path inspection client (digester).

Contract (radware-agentic-protection-api skill):
- POST <endpoint> with the key ONLY in the `Authorization: Bearer` header. A
  key in the JSON body (`ApiKey`) is Radware's old API (changed 2026-12), so
  the body never carries one: a caller-supplied `ApiKey`
  or `apiKey` (any casing) is dropped. The default endpoint is Radware's EU
  deployment, https://api-agentic-eu.radwarecloud.com/llmp/digester/agentic-api.
  Pass `endpoint=` only for an account that Radware serves from another
  deployment. Request headers are secret-bearing: never log them, and redact
  every error surface.
- Verdict casing varies: IsBlocked/isBlocked, EventId/eventId - normalize once.
- Missing or non-boolean IsBlocked is a FAILURE routed through the fail-mode
  decision, never an allow. Never retry after a policy block.

Zero third-party dependencies (stdlib urllib) so the package adds nothing to
customer environments.
"""

from __future__ import annotations

import json
import logging
import os
import re
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass

logger = logging.getLogger("langchain_radware_agentic_protection")

DEFAULT_DIGESTER_URL = "https://api-agentic-eu.radwarecloud.com/llmp/digester/agentic-api"
DEFAULT_TIMEOUT_S = 30.0

_SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"nvapi-[A-Za-z0-9_-]{8,}"),
    re.compile(r"AIza[A-Za-z0-9_-]{10,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._-]{8,}"),
    re.compile(r'(?i)"apikey"\s*:\s*"[^"]*"'),
)


def redact(text: object) -> str:
    out = str(text)
    for pattern in _SECRET_PATTERNS:
        out = pattern.sub("[REDACTED]", out)
    return out


class RadwareInspectionError(RuntimeError):
    """Inspection could not produce a verdict and fail_mode is 'close'."""


@dataclass
class Verdict:
    is_blocked: bool
    event_id: str = ""
    explanation: str | None = None
    confidence: float | None = None
    inspection_failed: bool = False
    failure: str | None = None


class DigesterClient:
    """Small, dependency-free client for the Radware out-of-path API."""

    def __init__(
        self,
        api_key: str | None = None,
        api_key_env: str = "RADWARE_OUT_OF_PATH_API_KEY",
        endpoint: str = DEFAULT_DIGESTER_URL,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        fail_mode: str = "close",
    ) -> None:
        self._api_key = api_key or os.environ.get(api_key_env, "")
        if not self._api_key:
            raise ValueError(
                f"No Radware out-of-path key: pass api_key= or set ${api_key_env}")
        if fail_mode not in ("close", "open"):
            raise ValueError("fail_mode must be 'close' or 'open'")
        self.endpoint = endpoint.strip().rstrip("/")
        self.timeout_s = float(timeout_s)
        self.fail_mode = fail_mode

    # -- transport (separated for tests) ------------------------------------
    def _post(self, payload: bytes) -> tuple[int, str]:
        # The key travels only in this header, never in the body.
        req = urllib.request.Request(
            self.endpoint, data=payload, method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + self._api_key})
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")

    def _fail(self, reason: str) -> Verdict:
        safe = redact(reason)[:300]
        if self.fail_mode == "open":
            logger.warning("Radware inspection failed; fail-open allowed the "
                           "interaction: %s", safe)
            return Verdict(is_blocked=False, inspection_failed=True, failure=safe)
        raise RadwareInspectionError("Radware inspection failed (fail-close): " + safe)

    def inspect(self, **fields: object) -> Verdict:
        """One inspection call. Accepts UserPrompt, UserContext, ToolsInput,
        ToolName, ArgsInput, ModelToUse, UserIdentifier."""
        # Never a key in the body: drop a caller-supplied ApiKey / apiKey (any
        # casing). _post sends the key in the Authorization header.
        body = {k: v for k, v in fields.items()
                if v is not None and k.lower() != "apikey"}
        if not body.get("UserPrompt") and not body.get("ToolName"):
            raise ValueError("inspect() needs at least UserPrompt or ToolName")
        try:
            status, text = self._post(json.dumps(body).encode("utf-8"))
        except (urllib.error.URLError, socket.timeout, OSError) as exc:
            return self._fail(f"transport error: {exc}")
        if status != 200:
            return self._fail(f"HTTP {status}: {text[:200]}")
        try:
            resp = json.loads(text)
        except ValueError:
            return self._fail(f"non-JSON response: {text[:200]}")
        if not isinstance(resp, dict):
            return self._fail("unexpected JSON shape")
        is_blocked = resp.get("IsBlocked", resp.get("isBlocked"))
        if not isinstance(is_blocked, bool):
            return self._fail("verdict missing boolean IsBlocked")
        return Verdict(
            is_blocked=is_blocked,
            event_id=resp.get("EventId", resp.get("eventId")) or "",
            explanation=resp.get("Explanation", resp.get("explanation")),
            confidence=resp.get("Confidence", resp.get("confidence")),
        )


def block_text(verdict: Verdict, stage: str) -> str:
    """The user-facing message for a blocked interaction; carries the Event ID
    so customers can correlate with the Radware portal."""
    suffix = f" Event: {verdict.event_id}" if verdict.event_id else ""
    return (f"Security block: this {stage} was blocked by "
            f"Radware Agentic AI Protection.{suffix}")
