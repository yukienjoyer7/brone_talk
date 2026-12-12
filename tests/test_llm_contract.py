"""Unit tests for LLM API envelope safety, JSON contracts, and length trimming."""

import unittest
from unittest.mock import patch

from brone_talk.engine import llm as llm_mod
from brone_talk.engine.llm import LLMBackend


class EnvelopeSafetyTest(unittest.TestCase):
    def test_malformed_api_envelope_raises_value_error(self):
        be = LLMBackend("cloud", "https://example.invalid", "deepseek-flash", "k", 5.0, 160)
        with patch.object(llm_mod, "_http_json", return_value={"choices": []}):
            content, _ = be.chat([{"role": "user", "content": "hi"}])
            self.assertEqual(content, "")
        for payload in ({"choices": [None]}, {"choices": "bad"}, {"choices": [{"message": None}]}):
            with self.subTest(payload=payload):
                with patch.object(llm_mod, "_http_json", return_value=payload):
                    with self.assertRaises(ValueError):
                        be.chat([{"role": "user", "content": "hi"}])


if __name__ == "__main__":
    unittest.main()
