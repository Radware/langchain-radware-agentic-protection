"""DigesterClient unit tests - no network, no langchain required."""

import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from langchain_radware_agentic_protection.client import (  # noqa: E402
    DigesterClient, RadwareInspectionError, block_text, redact)


def make_client(status=200, body=None, raise_exc=None, capture=None, **kw):
    kw.setdefault("api_key", "sk-rdwr-TEST")
    client = DigesterClient(**kw)

    def fake_post(payload):
        if capture is not None:
            capture["payload"] = json.loads(payload.decode())
        if raise_exc:
            raise raise_exc
        return status, body if isinstance(body, str) else json.dumps(body or {})

    client._post = fake_post
    return client


class _FakeResponse:
    def __init__(self, status, text):
        self.status = status
        self._text = text

    def read(self):
        return self._text.encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def on_the_wire(seen, raise_exc=None, body=None):
    """Patch urlopen so inspect() runs through the real _post. The Request
    object that would go on the wire lands in seen["req"]."""
    def fake_urlopen(req, timeout=None):
        seen["req"] = req
        if raise_exc:
            raise raise_exc
        return _FakeResponse(200, json.dumps(
            body if body is not None else {"IsBlocked": False, "EventId": ""}))
    return mock.patch("urllib.request.urlopen", fake_urlopen)


class VerdictTests(unittest.TestCase):
    def test_pascal_case(self):
        v = make_client(body={"IsBlocked": True, "EventId": "ev-1"}).inspect(UserPrompt="x")
        self.assertTrue(v.is_blocked)
        self.assertEqual(v.event_id, "ev-1")

    def test_camel_case(self):
        v = make_client(body={"isBlocked": False, "eventId": ""}).inspect(UserPrompt="x")
        self.assertFalse(v.is_blocked)
        self.assertFalse(v.inspection_failed)

    def test_missing_verdict_fails_closed(self):
        with self.assertRaises(RadwareInspectionError):
            make_client(body={"nope": 1}).inspect(UserPrompt="x")

    def test_non_boolean_verdict_fails_closed(self):
        with self.assertRaises(RadwareInspectionError):
            make_client(body={"IsBlocked": "yes"}).inspect(UserPrompt="x")

    def test_http_error_fail_close(self):
        with self.assertRaises(RadwareInspectionError):
            make_client(status=503, body="down").inspect(UserPrompt="x")

    def test_transport_error_fail_open_flags(self):
        v = make_client(raise_exc=OSError("no route"), fail_mode="open").inspect(UserPrompt="x")
        self.assertFalse(v.is_blocked)
        self.assertTrue(v.inspection_failed)

    def test_invalid_fail_mode(self):
        with self.assertRaises(ValueError):
            DigesterClient(api_key="sk-rdwr-TEST", fail_mode="yolo")

    def test_default_endpoint_is_eu(self):
        # Radware's EU deployment is the default (0.1.2)
        self.assertEqual(DigesterClient(api_key="sk-rdwr-TEST").endpoint,
                         "https://api-agentic-eu.radwarecloud.com/llmp/digester/agentic-api")

    def test_endpoint_override_kept(self):
        client = DigesterClient(api_key="sk-rdwr-TEST",
                                endpoint=" https://other.example.com/llmp/digester/agentic-api/ ")
        self.assertEqual(client.endpoint, "https://other.example.com/llmp/digester/agentic-api")

    def test_key_required(self):
        import os
        old = os.environ.pop("RADWARE_OUT_OF_PATH_API_KEY", None)
        try:
            with self.assertRaises(ValueError):
                DigesterClient()
        finally:
            if old:
                os.environ["RADWARE_OUT_OF_PATH_API_KEY"] = old

    def test_caller_key_dropped_and_body_shape(self):
        # The body never carries a key, the caller's included (0.1.3).
        cap = {}
        make_client(body={"IsBlocked": False, "EventId": ""}, capture=cap).inspect(
            UserPrompt="hi", ApiKey="sk-rdwr-EVIL", apiKey="x", ToolName=None)
        self.assertNotIn("ApiKey", cap["payload"])
        self.assertNotIn("apiKey", cap["payload"])
        self.assertEqual(cap["payload"]["UserPrompt"], "hi")
        self.assertNotIn("ToolName", cap["payload"])  # None fields dropped

    def test_caller_key_any_casing_dropped(self):
        cap = {}
        make_client(body={"IsBlocked": False, "EventId": ""}, capture=cap).inspect(
            UserPrompt="hi", APIKEY="sk-rdwr-EVIL", apikey="y")
        self.assertEqual([k for k in cap["payload"] if k.lower() == "apikey"], [])

    def test_key_only_in_authorization_header(self):
        # Radware's API since 2026-12: the key goes ONLY in
        # Authorization: Bearer. A body ApiKey is the old API.
        seen = {}
        client = DigesterClient(api_key="sk-rdwr-TEST")
        with on_the_wire(seen):
            v = client.inspect(UserPrompt="hi", UserIdentifier="u-1")
        self.assertFalse(v.is_blocked)
        req = seen["req"]
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(req.full_url, client.endpoint)
        self.assertEqual(req.get_header("Authorization"), "Bearer sk-rdwr-TEST")
        self.assertEqual(req.get_header("Content-type"), "application/json")
        sent = json.loads(req.data.decode())
        self.assertEqual(sent, {"UserPrompt": "hi", "UserIdentifier": "u-1"})
        self.assertNotIn(b"sk-rdwr", req.data)

    def test_caller_key_never_reaches_the_wire(self):
        seen = {}
        client = DigesterClient(api_key="sk-rdwr-TEST")
        with on_the_wire(seen):
            client.inspect(UserPrompt="hi", ToolName="lookup", ArgsInput={"id": 1},
                           ApiKey="sk-rdwr-EVIL", apiKey="sk-rdwr-EVIL2")
        req = seen["req"]
        self.assertEqual(req.get_header("Authorization"), "Bearer sk-rdwr-TEST")
        self.assertNotIn(b"sk-rdwr", req.data)
        self.assertNotIn("ApiKey", json.loads(req.data.decode()))

    def test_unknown_key_401_fails_without_leaking_the_key(self):
        # EU answers HTTP 401 for a key it does not know: never an allow.
        def http_401():
            return urllib.error.HTTPError(
                "https://api-agentic-eu.radwarecloud.com/llmp/digester/agentic-api",
                401, "Unauthorized", {}, io.BytesIO(b'{"message":"radware key not found"}'))
        seen = {}
        client = DigesterClient(api_key="sk-rdwr-TEST")
        with on_the_wire(seen, raise_exc=http_401()):
            with self.assertRaises(RadwareInspectionError) as ctx:
                client.inspect(UserPrompt="x")
        self.assertIn("401", str(ctx.exception))
        self.assertNotIn("sk-rdwr-TEST", str(ctx.exception))
        client = DigesterClient(api_key="sk-rdwr-TEST", fail_mode="open")
        with on_the_wire(seen, raise_exc=http_401()):
            v = client.inspect(UserPrompt="x")
        self.assertFalse(v.is_blocked)
        self.assertTrue(v.inspection_failed)

    def test_empty_payload_rejected(self):
        with self.assertRaises(ValueError):
            make_client(body={"IsBlocked": False}).inspect(UserContext="only context")

    def test_error_text_redacted(self):
        try:
            make_client(status=500, body='{"ApiKey": "sk-rdwr-LEAK-000000"}').inspect(UserPrompt="x")
            self.fail("should have raised")
        except RadwareInspectionError as exc:
            self.assertNotIn("sk-rdwr-LEAK-000000", str(exc))

    def test_block_text_carries_event(self):
        from langchain_radware_agentic_protection.client import Verdict
        text = block_text(Verdict(is_blocked=True, event_id="ev-9"), "tool call")
        self.assertIn("ev-9", text)
        self.assertIn("Security block", text)

    def test_redact_patterns(self):
        s = redact("sk-rdwr-aaaaaaaaaa sk-proj-bbbbbbbbbb nvapi-cccccccc "
                   "AIzaSyDDDDDDDDDD Bearer eee.fff-ggg111")
        for bad in ("sk-rdwr-aaaaaaaaaa", "sk-proj-bbbbbbbbbb",
                    "nvapi-cccccccc", "AIzaSyDDDDDDDDDD"):
            self.assertNotIn(bad, s)


if __name__ == "__main__":
    unittest.main()
