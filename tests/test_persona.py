"""Guardrail tests for BRONE's ~8-10yo childlike mascot persona across prompts, messages, and KB."""

import json
import re
import unittest
from pathlib import Path

import yaml

from brone_talk import expressions as expr
from brone_talk import messages
from brone_talk.engine.grounding import grounding_problems
from brone_talk.engine.llm import CHAT_PROMPT, SYSTEM_PROMPT

ROOT = Path(__file__).resolve().parents[1]
_FORBIDDEN_PRONOUN_RE = re.compile(r"\b(saya|anda)\b", re.I)


class ChildPersonaGuardrails(unittest.TestCase):
    def test_prompts_define_childlike_mascot_archetype(self):
        for name, prompt in (
            ("SYSTEM_PROMPT", SYSTEM_PROMPT),
            ("CHAT_PROMPT", CHAT_PROMPT),
            ("PROMPT_GUIDE", expr.PROMPT_GUIDE),
        ):
            self.assertIn("anak kecil", prompt.lower(), f"{name} missing childlike archetype")
            self.assertIn("kak", prompt.lower(), f"{name} missing Kakak/Kak visitor address")

    def test_messages_avoid_formal_saya_or_anda(self):
        for attr in dir(messages):
            if attr.startswith(("MSG_", "SAY_")):
                val = getattr(messages, attr)
                self.assertIsNone(
                    _FORBIDDEN_PRONOUN_RE.search(val),
                    f"messages.{attr} still contains formal pronoun: {val!r}",
                )

    def test_faq_answers_avoid_saya_or_anda(self):
        faq_path = ROOT / "kb" / "faq.jsonl"
        for line in faq_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            self.assertIsNone(
                _FORBIDDEN_PRONOUN_RE.search(row["a"]),
                f"FAQ {row['id']} still contains formal pronoun: {row['a']!r}",
            )

    def test_smalltalk_answers_avoid_saya_or_anda(self):
        st = yaml.safe_load((ROOT / "kb" / "smalltalk.yaml").read_text(encoding="utf-8"))
        for row in st.get("obrolan", []):
            for ans in row.get("jawaban", []):
                self.assertIsNone(
                    _FORBIDDEN_PRONOUN_RE.search(ans),
                    f"smalltalk {row['id']} still contains formal pronoun: {ans!r}",
                )

    def test_grounding_allows_kak_and_kakak_address(self):
        ctx = "[Profil UB] Kampus utama UB berada di Jalan Veteran, Kota Malang."
        self.assertEqual(
            grounding_problems("Kampus utama UB ada di Jalan Veteran, Kota Malang, Kak!", ctx, "Di mana UB?"),
            [],
        )
        self.assertEqual(
            grounding_problems("Halo Kakak! Bron siap bantu cerita soal UB.", "", "hai bron"),
            [],
        )


if __name__ == "__main__":
    unittest.main()
