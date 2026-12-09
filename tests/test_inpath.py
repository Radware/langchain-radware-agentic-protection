"""In-path helper unit tests - no network, no langchain required."""

import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from langchain_radware_agentic_protection.inpath import (  # noqa: E402
    is_blocked_message, resolve_base_url)


class BaseUrlTests(unittest.TestCase):
    def test_default(self):
        # Radware's EU deployment is the default (0.1.2)
        self.assertEqual(resolve_base_url(),
                         "https://api-agentic-eu.radwarecloud.com/v1/openai")

    def test_provider_segment(self):
        self.assertEqual(resolve_base_url(provider="anthropic"),
                         "https://api-agentic-eu.radwarecloud.com/v1/anthropic")

    def test_trailing_slashes_trimmed(self):
        self.assertEqual(resolve_base_url("https://staging.example.com///"),
                         "https://staging.example.com/v1/openai")

    def test_never_double_v1(self):
        self.assertEqual(resolve_base_url("https://h.example.com/v1/openai"),
                         "https://h.example.com/v1/openai")

    def test_host_ending_in_v1(self):
        # a host copied only up to /v1 must not become /v1/v1/openai
        self.assertEqual(resolve_base_url("https://h.example.com/v1"),
                         "https://h.example.com/v1/openai")
        self.assertEqual(resolve_base_url("https://h.example.com/v1/"),
                         "https://h.example.com/v1/openai")
        self.assertEqual(resolve_base_url("https://h.example.com/v1", provider="anthropic"),
                         "https://h.example.com/v1/anthropic")

    def test_provider_sanitized(self):
        self.assertEqual(resolve_base_url(provider="cus tom/../x"),
                         "https://api-agentic-eu.radwarecloud.com/v1/customx")

    def test_https_required(self):
        with self.assertRaises(ValueError):
            resolve_base_url("http://insecure.example.com")


def msg(content="", mid="chatcmpl-1", meta=None):
    m = types.SimpleNamespace()
    m.content = content
    m.id = mid
    m.response_metadata = meta or {}
    m.additional_kwargs = {}
    return m


class BlockDetectionTests(unittest.TestCase):
    def test_normal_message(self):
        self.assertFalse(is_blocked_message(msg("Hello there")))

    def test_block_by_text(self):
        self.assertTrue(is_blocked_message(
            msg("Security block: prompt blocked by guard injection")))

    def test_block_by_id(self):
        self.assertTrue(is_blocked_message(msg("anything", mid="chatcmpl-block")))

    def test_block_by_metadata_id(self):
        self.assertTrue(is_blocked_message(
            msg("x", meta={"id": "chatcmpl-block"})))

    def test_content_blocks_list(self):
        self.assertTrue(is_blocked_message(
            msg([{"type": "text", "text": "Security block: nope"}])))


if __name__ == "__main__":
    unittest.main()
