"""DigesterClient unit tests - no network, no langchain required."""

import json
import sys
import unittest
from pathlib import Path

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

    def test_caller_key_overridden_and_body_shape(self):
        cap = {}
        make_client(body={"IsBlocked": False, "EventId": ""}, capture=cap).inspect(
            UserPrompt="hi", ApiKey="sk-rdwr-EVIL", ToolName=None)
        self.assertEqual(cap["payload"]["ApiKey"], "sk-rdwr-TEST")
        self.assertNotIn("ToolName", cap["payload"])  # None fields dropped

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
