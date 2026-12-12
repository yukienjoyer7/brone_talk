"""Unit tests for LLM API envelope safety, JSON contracts, and length trimming."""

import unittest
from unittest.mock import patch

from brone_talk.engine import llm as llm_mod
from brone_talk.engine.llm import (
    LLMBackend,
    parse_llm_json,
    validate_chat_json,
    validate_rag_json,
)


class ParseAndContractTest(unittest.TestCase):
    def test_valid_rag_and_chat_json(self):
        rag = parse_llm_json('{"answerable":true,"response":"UB di Malang.","expression":"happy"}')
        self.assertIsNotNone(validate_rag_json(rag))
        chat = parse_llm_json('{"jenis":"obrolan","response":"Halo!","expression":"happy","tanya_balik":false}')
        self.assertIsNotNone(validate_chat_json(chat))

    def test_rejects_fenced_and_multiple_json_objects(self):
        self.assertIsNone(parse_llm_json('```json\n{"answerable":true,"response":"UB.","expression":"happy"}\n```'))
        self.assertIsNone(parse_llm_json('{"answerable":true,"response":"A"}{"answerable":true,"response":"B"}'))

    def test_rejects_invalid_rag_contracts(self):
        bad_cases = [
            {"response": "UB di Malang.", "expression": "happy"},
            {"answerable": "false", "response": "UB di Malang.", "expression": "neutral"},
            {"answerable": True, "response": "Halo", "expression": "angry"},
            {"answerable": True, "response": 123, "expression": "neutral"},
            {"answerable": True, "response": "UB.", "expression": "neutral", "debug": "secret"},
            {"answerable": False, "response": "UB di Malang.", "expression": "neutral"},
        ]
        for obj in bad_cases:
            with self.subTest(obj=obj):
                self.assertIsNone(validate_rag_json(obj))

    def test_rejects_invalid_chat_contracts(self):
        bad_cases = [
            {"jenis": "unknown", "response": "Hai", "expression": "happy", "tanya_balik": False},
            {"jenis": "obrolan", "response": "Kabar baik?", "expression": "happy", "tanya_balik": "false"},
            {"jenis": "info", "response": "UB ada di Malang", "expression": "neutral", "tanya_balik": False},
            {"jenis": "abaikan", "response": "Halo", "expression": "idle", "tanya_balik": False},
            {"jenis": "obrolan", "response": "Hai", "extra": 1},
        ]
        for obj in bad_cases:
            with self.subTest(obj=obj):
                self.assertIsNone(validate_chat_json(obj))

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
